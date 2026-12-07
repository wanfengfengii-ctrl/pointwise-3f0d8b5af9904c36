from dataclasses import asdict, dataclass

from monitor.receipts import RequestReceipt, match_original_request, store_receipt
from monitor.sequence import open_turn, record_skip
from service_support import atomic, beat_number, identifier, seat_id


@dataclass(frozen=True)
class SkipResult:
    room: str
    seat: str
    beat: int
    request_id: str

    def payload(self):
        return {'status': 'skipped', 'action': 'skip', **asdict(self)}


def skip_frame(db, room, seat, beat, request_id):
    seat = seat_id(seat)
    beat = beat_number(beat)
    request_id = identifier(request_id, 'request_id')
    with atomic(db):
        original = match_original_request(db, room, seat, request_id, beat, 'skip')
        if original is not None:
            return original.result
        progress, _received = open_turn(db, room, seat, beat)
        result = SkipResult(room, seat, beat, request_id).payload()
        record_skip(db, progress, result)
        store_receipt(db, RequestReceipt(room, seat, request_id, beat, 'skip', result))
        return result
