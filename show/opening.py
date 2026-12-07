from service_support import SEATS, ServiceError, atomic, identifier
from show.rooms import read_room
from show.seats import list_bindings
from sources.checks import list_passed_checks


def open_room(db, room, opening_id):
    opening_id = identifier(opening_id, 'opening_id')
    with atomic(db):
        current = read_room(db, room)
        bindings = {item.seat: item.microphone for item in list_bindings(db, room)}
        if current.state == 'open' and current.opening_id == opening_id:
            return _opened(room, opening_id, bindings)
        if current.state != 'preparing':
            raise ServiceError(409, 'opening_conflict', room=room, state=current.state)
        passed = {item.seat: item.microphone for item in list_passed_checks(db, room)}
        missing = [seat for seat in SEATS if seat not in bindings or passed.get(seat) != bindings[seat]]
        if missing:
            raise ServiceError(409, 'not_calibrated', room=room, seats=missing)
        db.execute("UPDATE rooms SET state = 'open', opening_id = ? WHERE room = ?",
                   (opening_id, room))
        return _opened(room, opening_id, bindings)


def _opened(room, opening_id, bindings):
    return {'status': 'open', 'room': room, 'opening_id': opening_id, 'bindings': bindings}
