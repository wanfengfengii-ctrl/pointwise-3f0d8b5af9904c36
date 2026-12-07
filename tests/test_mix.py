from tests.support import LectureCase


class TestMix(LectureCase):
    def setUp(self):
        super().setUp()
        self.start_live()
        self.opened()

    def test_missing_and_silent_input(self):
        self.post(self.live, '/submit', beat=1, source='background', value=100)
        partial = self.post(self.live, '/submit', beat=1, source='Z-mic', value=30)
        self.assertFalse(partial['ready'])
        self.assertEqual(self.post(self.live, '/submit', 400, beat=1, source='A-mic', value=None)['status'],
                         'invalid_field')
        self.assertEqual(self.post(self.live, '/submit', 400, beat=1, source='A-mic', value=False)['status'],
                         'invalid_field')
        self.assertEqual(self.post(self.live, '/submit', 404, beat=1, source='unknown', value=0)['status'],
                         'unknown_microphone')
        waiting = self.post(self.live, '/dispatch', 202, beat=1)
        self.assertEqual(self.get(self.live, '/public', 404, room=self.room, beat=1)['status'], 'missing_public')
        zero = self.post(self.live, '/submit', beat=1, source='A-mic', value=0)
        sent = self.post(self.live, '/dispatch', beat=1)
        self.assertEqual(self.post(self.live, '/dispatch', beat=1), sent)
        public = self.get(self.live, '/public', room=self.room, beat=1)
        self.assertEqual(sent['public'], public)
        self.scenario('v3', {'background': 100, 'A': 30, 'late_B': 0}, ['waiting_sources', True],
                      [waiting['status'], zero['ready']], [50, 30, 80],
                      [public['background'], public['microphone'], public['sound']],
                      ['sources/submissions.py', 'sources/frames.py', 'mix/dispatch.py', 'mix/public_feed.py'],
                      'Existence of all three inputs makes the beat ready. One active mic gives 100/2 + 30 = 80.')

    def test_fixed_dispatch_and_source_conflict(self):
        sent = self.send(1, a=30)
        again = self.post(self.live, '/submit', beat=1, source='Z-mic', value=30)
        self.assertEqual(again['origin'], {'room': self.room, 'beat': 1, 'source': 'Z-mic', 'seat': 'A'})
        conflict = self.post(self.live, '/submit', 409, beat=1, source='Z-mic', value=31)
        self.assertEqual(conflict['status'], 'input_conflict')
        self.assertEqual(self.post(self.live, '/dispatch', beat=1), sent)
        self.assertEqual(self.get(self.live, '/public', room=self.room, beat=1), sent['public'])

    def test_adjacent_public_history_and_signed_levels(self):
        late = self.send(3, background=-101)['public']
        self.assertEqual(late['background'], -101)
        first = self.send(1, background=-101, a=10, b=-10)['public']
        self.assertTrue(first['has_voice'])
        self.assert_audio(first, [-50, 0, -50])
        second = self.send(2, background=-101)['public']
        self.assertFalse(second['has_voice'])
        self.assert_audio(second, [-50, 0, -50])
        self.assertEqual(self.post(self.live, '/dispatch', beat=3)['public'], late)
        self.send(5, a=7)
        sixth = self.send(6)['public']
        self.assert_audio(sixth, [50, 0, 50])
        self.send(7)
        self.assert_audio(self.send(8)['public'], [100, 0, 100])
