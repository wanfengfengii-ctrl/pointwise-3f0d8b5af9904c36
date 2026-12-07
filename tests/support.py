import http.client
import json
import queue
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from service_support import encode, ledger, request_json
from show.live_api import initialize_live
from show.rooms import create_room


ROOT = Path(__file__).resolve().parents[1]


class ServiceProcess:
    def __init__(self, module, db, *options):
        argv = [sys.executable, '-B', '-m', module, '--db', str(db), '--port', '0', *options]
        self.process = subprocess.Popen(argv, cwd=ROOT, stdout=subprocess.PIPE, text=True)
        ready = queue.Queue(maxsize=1)
        reader = Thread(target=lambda: ready.put(self.process.stdout.readline()), daemon=True)
        reader.start()
        try:
            line = ready.get(timeout=10)
            if not line:
                raise RuntimeError(f'{module} exited before printing its port')
            self.port = json.loads(line)['port']
        except BaseException:
            self.stop()
            raise

    def stop(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        self.process.stdout.close()
        return self.process.returncode

    def call(self, method, route, params):
        return request_json(self.port, method, route, params)

    def discard_reply(self, route, params):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        try:
            connection.request('POST', route, encode(params), {'Content-Type': 'application/json'})
        finally:
            connection.close()


class LectureCase(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix='lecture-tests-')
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.live_db = root / 'live.sqlite3'
        self.monitor_db = root / 'monitor.sqlite3'
        self.archive_db = root / 'archive.sqlite3'
        self.room = 'lecture'
        self.bindings = {'A': 'Z-mic', 'B': 'A-mic'}
        initialize_live(self.live_db)
        self.create_room(self.room)

    def create_room(self, room):
        with ledger(self.live_db, 'rw') as db:
            create_room(db, room)
        self.room = room

    def start(self, module, path, *options):
        service = ServiceProcess(module, path, *options)
        self.addCleanup(service.stop)
        return service

    def start_live(self):
        self.live = self.start('show.live_api', self.live_db)

    def start_monitor(self):
        self.monitor = self.start('monitor.api', self.monitor_db)

    def start_archive(self):
        self.archive = self.start('archive.api', self.archive_db,
                                  '--live-db', str(self.live_db), '--monitor-db', str(self.monitor_db))

    def prepared(self):
        for seat, microphone in self.bindings.items():
            self.post(self.live, '/configure', seat=seat, microphone=microphone)

    def opened(self):
        self.prepared()
        for microphone in self.bindings.values():
            self.post(self.live, '/soundcheck', microphone=microphone, value=10)
        return self.post(self.live, '/open', opening_id='open')

    def post(self, service, route, http_status=200, **params):
        status, result = service.call('POST', route, {'room': self.room, **params})
        self.assertEqual(status, http_status, result)
        return result

    def get(self, service, route, http_status=200, **params):
        status, result = service.call('GET', route, params)
        self.assertEqual(status, http_status, result)
        return result

    def submit_beat(self, beat, background=100, a=0, b=0):
        sources = {'background': background, self.bindings['A']: a, self.bindings['B']: b}
        for source, value in sources.items():
            result = self.post(self.live, '/submit', beat=beat, source=source, value=value)
        self.assertTrue(result['ready'])

    def send(self, beat, background=100, a=0, b=0):
        self.submit_beat(beat, background, a, b)
        return self.post(self.live, '/dispatch', beat=beat)

    def receive(self, sent):
        confirmation = self.post(self.monitor, '/receive', frame=sent['frame'], beat=sent['beat'])
        self.assertEqual(confirmation, {'status': 'received', 'room': self.room, 'beat': sent['beat']})
        return confirmation

    def action_fields(self, seat, beat, action='play', request_id=None):
        return {'seat': seat, 'beat': beat, 'action': action,
                'request_id': request_id if request_id is not None else f'{seat}-{beat}'}

    def action(self, seat, beat, action='play', request_id=None, http_status=200):
        return self.post(self.monitor, '/play', http_status,
                         **self.action_fields(seat, beat, action, request_id))

    def receipt(self, seat, request_id, http_status=200):
        return self.get(self.monitor, '/receipt', http_status, room=self.room, seat=seat, request_id=request_id)

    def wait_for_receipt(self, seat, request_id):
        deadline = time.monotonic() + 5
        while True:
            status, result = self.monitor.call('GET', '/receipt',
                                               {'room': self.room, 'seat': seat, 'request_id': request_id})
            if status == 200:
                return result
            self.assertEqual((status, result['status']), (404, 'unknown_receipt'))
            if time.monotonic() >= deadline:
                self.fail('the sent request never committed')
            time.sleep(0.02)

    def assert_audio(self, result, expected):
        observed = [result['background'], result['microphone'], result['sound']]
        self.assertEqual(observed, expected)
        return observed

    def seal(self, seal_id='close', http_status=200):
        return self.post(self.archive, '/seal', http_status, seal_id=seal_id)

    def review(self, track, seal_id='close', http_status=200):
        return self.get(self.archive, '/review', http_status, seal_id=seal_id, track=track)

    def scenario(self, case, inputs, expected, actual, downstream_expected, downstream_actual, paths, oracle):
        self.assertEqual(actual, expected)
        self.assertEqual(downstream_actual, downstream_expected)
        record = {'case_id': case, 'input': inputs, 'expected': expected, 'actual': actual,
                  'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
                  'code_paths': paths, 'oracle': oracle}
        print('POINTWISE_SCENARIO ' + json.dumps(record, ensure_ascii=False, sort_keys=True), flush=True)
