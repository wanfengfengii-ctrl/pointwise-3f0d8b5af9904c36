from archive.manifest import read_closing_record
from service_support import ServiceError, seat_id


def review_seat(db, seal_id, seat):
    seat = seat_id(seat)
    record = read_closing_record(db, seal_id)
    if record is None:
        raise ServiceError(404, 'unknown_seal', seal_id=seal_id)
    return {'seal_id': seal_id, 'room': record.room, 'track': seat, 'items': record.seats[seat]}
