from tests.support import LectureCase


class TestClosing(LectureCase):
    def setUp(self):
        super().setUp()
        self.start_live()
        self.start_monitor()
        self.start_archive()

    def test_seal_after_settlement(self):
        refused = self.seal(http_status=409)
        self.assertEqual(refused['status'], 'not_open')
        self.opened()
        self.receive(self.send(1, b=20))
        a = self.action('A', 1)
        self.assert_audio(a, [50, 20, 70])
        pending = self.seal(http_status=202)
        self.assertEqual(pending['status'], 'pending')
        self.assertEqual(self.review('public', http_status=404)['status'], 'unknown_seal')
        self.create_room('other-room')
        self.assertEqual(self.seal(http_status=409)['status'], 'seal_conflict')
        self.room = 'lecture'
        self.action('B', 1, 'skip')
        sealed = self.seal()
        self.assertEqual(sealed['status'], 'sealed')
        self.assertEqual(self.seal(), sealed)
        self.assertEqual(self.review('B')['items'], [])
        self.assertIsNotNone(self.archive.stop())
        self.assertIsNotNone(self.monitor.stop())
        self.assertIsNotNone(self.live.stop())
        self.start_archive()
        public = self.review('public')['items']
        personal = self.review('A')['items']
        self.assertEqual(self.seal(), sealed)
        self.assertEqual(personal, [a])
        self.scenario('v8', {'public_beat': 1, 'A': 'play', 'B_later': 'skip'},
                      [{'beat': 1, 'seat': 'B', 'track': 'seat'}], pending['missing'],
                      [[70], [70]], [[item['sound'] for item in public], [item['sound'] for item in personal]],
                      ['show/closing.py', 'archive/reconcile.py', 'archive/seal.py', 'archive/manifest.py'],
                      'Both seats must settle. A hears 100/2 + 20 and B skip contributes no archived playback.')

    def test_intake_fence(self):
        self.opened()
        self.submit_beat(1, a=30)
        self.post(self.live, '/submit', beat=2, source='background', value=100)
        pending = self.seal(http_status=202)
        self.assertEqual(pending['missing'], [{'beat': 1, 'track': 'public'},
                                             {'beat': 1, 'track': 'seat', 'seat': 'A'},
                                             {'beat': 1, 'track': 'seat', 'seat': 'B'}])
        for beat in (1, 2, 3):
            refused = self.post(self.live, '/submit', 409, beat=beat, source='A-mic', value=0)
            self.assertEqual(refused['status'], 'intake_stopped')
        self.assertEqual(self.post(self.live, '/dispatch', 202, beat=2)['status'], 'waiting_sources')
        sent = self.post(self.live, '/dispatch', beat=1)
        self.receive(sent)
        self.action('A', 1, 'skip')
        self.action('B', 1)
        sealed = self.seal()['record']
        self.assertEqual([item['beat'] for item in sealed['public']], [1])
        self.assertEqual([item['beat'] for item in sealed['seats']['B']], [1])
        self.assertEqual(sealed['seats']['A'], [])

    def test_origin_after_skip(self):
        self.opened()
        self.receive(self.send(1, a=30))
        second = self.send(2, b=20)
        self.receive(second)
        self.action('A', 1, 'skip')
        played = self.action('A', 2)
        self.action('B', 1)
        self.action('B', 2, 'skip')
        self.seal()
        self.assertIsNotNone(self.archive.stop())
        self.start_archive()
        reviewed = self.review('A')['items']
        self.assertEqual(reviewed, [self.receipt('A', 'A-2')])
        self.assertEqual(reviewed[0], played)
        self.assertEqual((reviewed[0]['play_seq'], reviewed[0]['beat']), (1, 2))
        self.assertEqual(reviewed[0]['origins']['microphone'], second['frame']['microphones']['B']['origin'])
        self.assertEqual(reviewed[0]['origins']['microphone']['source'], 'A-mic')
        self.assertEqual(reviewed[0]['origins']['background']['beat'], 2)
        self.assert_audio(reviewed[0], [50, 20, 70])
