import http.client
import json
import sqlite3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlencode, urlsplit


SEATS = ('A', 'B')
MAX_BEAT = (1 << 63) - 2
MAX_BODY = 1024 * 1024


class ServiceError(Exception):
    def __init__(self, status_code, code, **details):
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.details = details


def identifier(value, field):
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise ServiceError(400, 'invalid_field', field=field)
    try:
        value.encode('utf-8')
    except UnicodeEncodeError as exc:
        raise ServiceError(400, 'invalid_field', field=field) from exc
    return value


def seat_id(value):
    if value not in SEATS:
        raise ServiceError(400, 'invalid_field', field='seat')
    return value


def beat_number(value):
    if type(value) is not int or not 1 <= value <= MAX_BEAT:
        raise ServiceError(400, 'invalid_field', field='beat')
    return value


def query_beat(value):
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal():
        raise ServiceError(400, 'invalid_field', field='beat')
    if len(value) > 19:
        raise ServiceError(400, 'invalid_field', field='beat')
    return beat_number(int(value))


def amplitude(value):
    if type(value) is not int:
        raise ServiceError(400, 'invalid_field', field='value')
    return value


def half_level(value):
    return value // 2 if value >= 0 else -((-value) // 2)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


@contextmanager
def ledger(path, mode='rwc'):
    uri = Path(path).resolve().as_uri() + '?mode=' + mode
    db = sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA foreign_keys = ON')
        yield db
    finally:
        db.close()


@contextmanager
def atomic(db, *, write=True):
    if db.in_transaction:
        yield
        return
    db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def initialize(path, *schemas):
    with ledger(path) as db:
        script = '\n'.join(schemas)
        db.executescript(f'BEGIN IMMEDIATE;\n{script}\nCOMMIT;')


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON member')
        result[key] = value
    return result


def _reject_constant(token):
    raise ValueError(f'invalid JSON number {token}')


class JsonHandler(BaseHTTPRequestHandler):
    def log_request(self, code='-', size='-'):
        pass

    def _body(self):
        length = self.headers.get('Content-Length', '')
        if not length.isascii() or not length.isdecimal() or len(length) > 8:
            raise ServiceError(400, 'invalid_json')
        size = int(length)
        if size > MAX_BODY:
            raise ServiceError(413, 'body_too_large')
        try:
            data = json.loads(self.rfile.read(size).decode('utf-8'),
                              object_pairs_hook=_unique_object, parse_constant=_reject_constant)
        except (ValueError, RecursionError) as exc:
            raise ServiceError(400, 'invalid_json') from exc
        if not isinstance(data, dict):
            raise ServiceError(400, 'invalid_json')
        return data

    def handle_json(self, method, routes):
        try:
            url = urlsplit(self.path)
            handler = routes.get(url.path)
            if handler is None:
                raise ServiceError(404, 'unknown_route')
            if method == 'POST':
                params = self._body()
            else:
                query = parse_qs(url.query, keep_blank_values=True)
                if any(len(values) != 1 for values in query.values()):
                    raise ServiceError(400, 'ambiguous_query')
                params = {key: values[0] for key, values in query.items()}
            status, result = handler(self.server.paths, params)
        except ServiceError as exc:
            status = exc.status_code
            result = {'status': exc.code, **exc.details}
        except sqlite3.OperationalError as exc:
            self.log_error('ledger operation: %s', exc)
            status, result = 503, {'status': 'ledger_unavailable'}
        except (BrokenPipeError, ConnectionResetError):
            return
        except ValueError:
            status, result = 400, {'status': 'invalid_request'}
        payload = encode(result).encode('ascii')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            # Clients can lose the reply after the ledger has committed.
            return


class LocalServer(ThreadingHTTPServer):
    def __init__(self, handler, port, **paths):
        self.paths = paths
        super().__init__(('127.0.0.1', port), handler)


def run_server(server):
    with server:
        print(encode({'port': server.server_port}), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


@contextmanager
def running_server(server):
    thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05})
    with server:
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


def request_json(port, method, route, params):
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        if method == 'GET':
            connection.request('GET', route + '?' + urlencode(params))
        else:
            connection.request(method, route, encode(params), {'Content-Type': 'application/json'})
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()
