from copy import deepcopy

from tests.support import LectureCase


class TestMonitor(LectureCase):
    def setUp(self):
        super().setUp()
        self.start_live()
        self.start_monitor()
        self.opened()

    def receive_four(self):
        for beat, (a, b) in enumerate(((30, 0), (0, 20), (0, 0), (0, 0)), start=1):
            self.receive(self.send(beat, a=a, b=b))

    def stop_live(self):
        self.assertIsNotNone(self.live.stop())
        self.assertIsNotNone(self.live.process.poll())

    def test_speaker_origins(self):
        heard = []
        public = []
        for room, (a, b) in ((self.room, (30, 0)), ('reversed', (0, 30))):
            if room != self.room:
                self.create_room(room)
                self.opened()
            sent = self.send(1, a=a, b=b)
            self.receive(sent)
            public.append(self.get(self.live, '/public', room=room, beat=1)['sound'])
            for seat, other in (('A', 'B'), ('B', 'A')):
                result = self.action(seat, 1)
                self.assertEqual(result['origins']['microphone'],
                                 {'room': room, 'beat': 1, 'seat': other, 'source': self.bindings[other]})
                heard.append([result['background'], result['microphone'], result['sound']])
        self.scenario('v4', {'background': 100, 'mic_pairs': [[30, 0], [0, 30]]}, [80, 80], public,
                      [[100, 0, 100], [50, 30, 80], [50, 30, 80], [100, 0, 100]], heard,
                      ['mix/public_feed.py', 'mix/monitor_frames.py', 'monitor/inbox.py', 'monitor/play.py'],
                      'Each seat adds the opposite mic only and halves 100 when that opposite mic speaks.')

    def test_skip_and_silence(self):
        skipped_room = self.room
        self.receive_four()
        self.create_room('played')
        self.opened()
        self.receive_four()
        self.stop_live()
        backgrounds, sequences = [], []
        for room, action in ((skipped_room, 'skip'), ('played', 'play')):
            self.room = room
            self.assert_audio(self.action('A', 1), [100, 0, 100])
            second = self.action('A', 2, action)
            if action == 'skip':
                self.assertEqual(second['status'], 'skipped')
                self.assertNotIn('play_seq', second)
            else:
                self.assert_audio(second, [50, 20, 70])
            ending = [self.action('A', 3), self.action('A', 4)]
            backgrounds.append([item['background'] for item in ending])
            sequences.append([item['play_seq'] for item in ending])
            self.assertEqual([item['microphone'] for item in ending], [0, 0])
        self.scenario('v5', {'mic_pairs': [[30, 0], [0, 20], [0, 0], [0, 0]], 'branch': ['skip', 'play']},
                      [[100, 100], [50, 100]], backgrounds, [[2, 3], [3, 4]], sequences,
                      ['mix/monitor_frames.py', 'monitor/play.py', 'monitor/skip.py', 'monitor/sequence.py'],
                      'Skipping preserves the previous actual play, while playing silence clears continuation.')

    def test_future_wait(self):
        sent2 = self.send(2, b=20)
        self.receive(sent2)
        waiting = self.action('A', 1, http_status=202)
        self.assertEqual(waiting['status'], 'waiting')
        self.assertEqual(self.receipt('A', 'A-1', 404)['status'], 'unknown_receipt')
        future = self.action('A', 2, http_status=409)
        self.assertEqual((future['status'], future['expected_beat']), ('out_of_order', 1))
        self.receive(self.send(1))
        self.assertEqual(self.action('A', 1)['play_seq'], 1)
        self.assertEqual(self.action('A', 2)['play_seq'], 2)
        b_future = self.action('B', 2, http_status=409)
        self.assertEqual(b_future['expected_beat'], 1)
        self.assertEqual(self.action('B', 1)['play_seq'], 1)

    def test_play_with_mixer_offline(self):
        sent = self.send(1, b=20)
        self.receive(sent)
        self.receive(self.send(2))
        self.stop_live()
        self.assertIsNotNone(self.monitor.stop())
        self.start_monitor()
        self.assertIsNone(self.monitor.process.poll())
        first = self.action('A', 1)
        second = self.action('A', 2)
        self.assertEqual(first['origins']['microphone'], sent['frame']['microphones']['B']['origin'])
        self.assertEqual([first['play_seq'], second['play_seq']], [1, 2])
        self.scenario('v6', {'first': [100, 0, 20], 'next': [100, 0, 0], 'source_stopped': True},
                      [50, 20, 70], self.assert_audio(first, [50, 20, 70]),
                      [50, 0, 50], self.assert_audio(second, [50, 0, 50]),
                      ['mix/monitor_frames.py', 'monitor/inbox.py', 'monitor/play.py', 'monitor/sequence.py'],
                      'The retained other mic contributes 20 and causes a half-background on one actual silent playback.')

    def test_same_beat_conflict(self):
        sent = self.send(1, b=20)
        self.assertEqual(self.receive(sent), self.receive(sent))
        wrong_room = self.post(self.monitor, '/receive', 409, room='elsewhere', frame=sent['frame'])
        self.assertEqual(wrong_room['status'], 'frame_room_mismatch')
        wrong_beat = self.post(self.monitor, '/receive', 409, beat=2, frame=sent['frame'])
        self.assertEqual(wrong_beat['status'], 'frame_beat_mismatch')
        altered = deepcopy(sent['frame'])
        altered['microphones']['B']['value'] = 40
        conflict = self.post(self.monitor, '/receive', 409, beat=1, frame=altered)
        self.assertEqual(conflict['status'], 'frame_conflict')
        self.stop_live()
        self.assert_audio(self.action('A', 1), [50, 20, 70])

    def test_reopen_lost_reply(self):
        self.receive_four()
        self.action('A', 1)
        self.stop_live()
        self.monitor.discard_reply('/play', {'room': self.room, **self.action_fields('A', 2)})
        original = self.wait_for_receipt('A', 'A-2')
        self.assert_audio(original, [50, 20, 70])
        self.assertIsNotNone(self.monitor.stop())
        self.start_monitor()
        reclaimed = self.action('A', 2)
        self.assertEqual(reclaimed, original)
        self.assertEqual(self.receipt('A', 'A-2'), original)
        self.assertEqual(self.action('A', 2, 'skip', http_status=409)['status'], 'request_conflict')
        self.assertEqual(self.action('A', 3, request_id='A-2', http_status=409)['status'], 'request_conflict')
        third = self.action('A', 3)
        self.assertEqual(self.action('A', 2), original)
        fourth = self.action('A', 4)
        self.assertEqual([third['play_seq'], fourth['play_seq']], [3, 4])
        self.assertEqual(original['origins']['microphone']['beat'], 2)
        self.start_archive()
        for beat in range(1, 5):
            self.action('B', beat, 'skip')
        self.seal()
        reviewed = self.review('A')['items']
        self.assertEqual(reviewed[1:4], [original, third, fourth])
        self.scenario('v7', {'lost_reply_beat': 2, 'retry_after': [2, 3]}, [2, 2, 70],
                      [reclaimed['beat'], reclaimed['play_seq'], reclaimed['sound']], [1, 2, 3, 4, 50, 100],
                      [*(item['beat'] for item in reviewed), third['background'], fourth['background']],
                      ['monitor/receipts.py', 'monitor/play.py', 'monitor/sequence.py', 'archive/manifest.py'],
                      'An original request has one play. A subsequent silent play clears the preceding voice exactly once.')

    def test_skip_receipt(self):
        self.receive(self.send(1, b=20))
        self.receive(self.send(2))
        skipped = self.action('A', 1, 'skip')
        self.assertNotIn('play_seq', skipped)
        self.assertEqual(skipped, self.receipt('A', 'A-1'))
        self.assertEqual(skipped, self.action('A', 1, 'skip'))
        self.assertEqual(self.action('A', 1, 'play', http_status=409)['status'], 'request_conflict')
        first_play = self.action('A', 2)
        self.assertEqual(first_play['play_seq'], 1)
        self.assert_audio(first_play, [100, 0, 100])
