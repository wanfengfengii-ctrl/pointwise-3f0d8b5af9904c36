from service_support import ledger
from show.seed import seed_demo
from show.seats import configure_seat
from sources.checks import record_soundcheck
from tests.support import LectureCase


class TestOpening(LectureCase):
    def test_soundcheck_then_open(self):
        self.start_live()
        self.start_monitor()
        self.prepared()
        unknown = self.post(self.live, '/soundcheck', 404, microphone='unbound', value=8)
        self.assertEqual(unknown['status'], 'unknown_microphone')
        b = self.post(self.live, '/soundcheck', microphone='A-mic', value=12)
        a = self.post(self.live, '/soundcheck', microphone='Z-mic', value=7)
        actual_checks = [[item['seat'], item['microphone'], item['value'], item['passed']] for item in (b, a)]
        expected_checks = [['B', 'A-mic', 12, True], ['A', 'Z-mic', 7, True]]
        opened = self.post(self.live, '/open', opening_id='lecture-open')
        self.assertEqual(self.post(self.live, '/open', opening_id='lecture-open'), opened)
        frozen = self.post(self.live, '/configure', 409, seat='B', microphone='new')
        self.assertEqual(frozen['status'], 'binding_frozen')
        no_public = self.get(self.live, '/public', 404, room=self.room, beat=1)
        self.assertEqual(no_public['status'], 'missing_public')
        waiting = self.action('A', 1, http_status=202)
        self.assertEqual(waiting['status'], 'waiting')
        self.assertEqual(self.receipt('A', 'A-1', 404)['status'], 'unknown_receipt')
        self.scenario('v1', {'calibrations': [['A-mic', 12], ['Z-mic', 7]]}, expected_checks, actual_checks,
                      {'A': 'Z-mic', 'B': 'A-mic'}, opened['bindings'],
                      ['show/seats.py', 'sources/checks.py', 'show/opening.py'],
                      'Compare named calibration to the manually registered microphone-to-seat mapping.')

    def test_need_both_checks(self):
        self.start_live()
        self.prepared()
        self.post(self.live, '/soundcheck', microphone='Z-mic', value=7)
        denied = self.post(self.live, '/open', 409, opening_id='open')
        self.assertEqual(denied['status'], 'not_calibrated')
        denied_input = self.post(self.live, '/submit', 409, beat=1, source='background', value=100)
        self.assertEqual(denied_input['status'], 'not_open')
        self.post(self.live, '/soundcheck', microphone='A-mic', value=12)
        result = self.post(self.live, '/open', opening_id='open')
        self.scenario('v2', {'first': 'Z-mic', 'later': 'A-mic'}, ['B'], denied['seats'],
                      'open', result['status'], ['sources/checks.py', 'show/opening.py', 'sources/submissions.py'],
                      'Both configured seats need a nonzero current calibration before sources can enter.')

    def test_zero_check(self):
        self.start_live()
        self.prepared()
        self.post(self.live, '/soundcheck', microphone='Z-mic', value=7)
        zero = self.post(self.live, '/soundcheck', microphone='A-mic', value=0)
        self.assertFalse(zero['passed'])
        self.assertEqual(self.post(self.live, '/open', 409, opening_id='open')['seats'], ['B'])
        nonzero = self.post(self.live, '/soundcheck', microphone='A-mic', value=-3)
        self.assertTrue(nonzero['passed'])
        self.assertEqual(self.post(self.live, '/open', opening_id='open')['status'], 'open')

    def test_seed_preserves_binding(self):
        room = 'community-lecture'
        self.create_room(room)
        with ledger(self.live_db, 'rw') as db:
            configure_seat(db, room, 'A', 'A-mic')
        first = seed_demo(self.live_db)
        self.assertEqual(first['bindings'], {'A': 'A-mic', 'B': 'Z-mic'})
        self.assertEqual([(item['seat'], item['microphone'], item['value']) for item in first['soundchecks']],
                         [('A', 'A-mic', 7), ('B', 'Z-mic', 12)])
        with ledger(self.live_db, 'rw') as db:
            counts = [db.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0]
                      for table in ('rooms', 'seat_bindings', 'soundchecks')]
            self.assertEqual(counts, [2, 2, 2])
        second = seed_demo(self.live_db)
        self.assertEqual(second, first)
        with ledger(self.live_db, 'rw') as db:
            self.assertEqual([db.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0]
                              for table in ('rooms', 'seat_bindings', 'soundchecks')], counts)
            record_soundcheck(db, room, 'A-mic', 0)
        self.assertEqual(seed_demo(self.live_db)['soundchecks'][0]['value'], 0)
