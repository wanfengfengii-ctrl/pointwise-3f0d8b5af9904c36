from dataclasses import asdict, dataclass

from monitor.receipts import RequestReceipt, match_original_request, store_receipt
from monitor.sequence import open_turn, read_last_play, record_play
from service_support import atomic, beat_number, half_level, identifier, seat_id


@dataclass(frozen=True)
class Playback:
    room: str
    seat: str
    beat: int
    request_id: str
    play_seq: int
    background: int
    microphone: int
    sound: int
    origins: dict
    issue_id: str | None = None

    def payload(self):
        result = {'status': 'played', 'action': 'play', **asdict(self)}
        if self.issue_id is None:
            result.pop('issue_id')
        return result


def _render(received, progress, previous, request_id):
    material = received.material
    other = 'B' if progress.seat == 'A' else 'A'
    microphone = material['microphones'][other]
    previous_voice = previous is not None and previous.result['microphone'] != 0
    raw_background = material['background']
    background = half_level(raw_background) if microphone['value'] != 0 or previous_voice else raw_background
    origins = {'background': material['background_origin'], 'microphone': microphone['origin']}
    return Playback(received.room, progress.seat, received.beat, request_id, progress.next_play,
                    background, microphone['value'], background + microphone['value'], origins,
                    received.issue_id)


def play_frame(db, room, seat, beat, request_id):
    seat = seat_id(seat)
    beat = beat_number(beat)
    request_id = identifier(request_id, 'request_id')
    with atomic(db):
        original = match_original_request(db, room, seat, request_id, beat, 'play')
        if original is not None:
            return original.result
        progress, received = open_turn(db, room, seat, beat)
        previous = read_last_play(db, room, seat)
        result = _render(received, progress, previous, request_id).payload()
        record_play(db, progress, result)
        store_receipt(db, RequestReceipt(room, seat, request_id, beat, 'play', result))
        return result
