import argparse
from pathlib import Path

from monitor import inbox, receipts, sequence
from monitor.play import play_frame
from monitor.skip import skip_frame
from service_support import JsonHandler, LocalServer, ServiceError, beat_number, identifier, initialize, ledger, run_server, seat_id


def _receive(paths, data):
    room = identifier(data.get('room'), 'room')
    beat = beat_number(data['beat']) if 'beat' in data else None
    with ledger(paths['db'], 'rw') as db:
        frame = inbox.receive_frame(db, room, data.get('frame'), beat)
    return 200, {'status': 'received', 'room': frame.room, 'beat': frame.beat}


def _play_or_skip(paths, data):
    room = identifier(data.get('room'), 'room')
    action = data.get('action')
    if action == 'play':
        operation = play_frame
    elif action == 'skip':
        operation = skip_frame
    else:
        raise ServiceError(400, 'invalid_field', field='action')
    with ledger(paths['db'], 'rw') as db:
        result = operation(db, room, data.get('seat'), data.get('beat'), data.get('request_id'))
    return 200, result


def _receipt(paths, data):
    room = identifier(data.get('room'), 'room')
    seat = seat_id(data.get('seat'))
    request_id = identifier(data.get('request_id'), 'request_id')
    with ledger(paths['db'], 'ro') as db:
        receipt = receipts.read_receipt(db, room, seat, request_id)
    if receipt is None:
        raise ServiceError(404, 'unknown_receipt', room=room, seat=seat, request_id=request_id)
    return 200, receipt.result


class MonitorRequestHandler(JsonHandler):
    def do_POST(self):
        self.handle_json('POST', {'/receive': _receive, '/play': _play_or_skip})

    def do_GET(self):
        self.handle_json('GET', {'/receipt': _receipt})


def serve_monitor(db_path, port=0):
    initialize(db_path, inbox.SCHEMA, sequence.SCHEMA, receipts.SCHEMA)
    return LocalServer(MonitorRequestHandler, port, db=db_path)


def main():
    parser = argparse.ArgumentParser(description='Run the personal monitoring service')
    parser.add_argument('--db', required=True, type=Path)
    parser.add_argument('--port', required=True, type=int)
    args = parser.parse_args()
    run_server(serve_monitor(args.db, args.port))


if __name__ == '__main__':
    main()
