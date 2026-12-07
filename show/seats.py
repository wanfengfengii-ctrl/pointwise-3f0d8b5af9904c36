from dataclasses import dataclass

from service_support import ServiceError, atomic, identifier, seat_id
from show.rooms import require_preparing


SCHEMA = '''
CREATE TABLE IF NOT EXISTS seat_bindings (
    room TEXT NOT NULL REFERENCES rooms(room),
    seat TEXT NOT NULL CHECK (seat IN ('A', 'B')),
    microphone TEXT NOT NULL CHECK (microphone <> 'background'),
    PRIMARY KEY (room, seat),
    UNIQUE (room, microphone)
);
'''


@dataclass(frozen=True)
class SeatBinding:
    room: str
    seat: str
    microphone: str


def microphone_id(value):
    microphone = identifier(value, 'microphone')
    if microphone == 'background':
        raise ServiceError(400, 'reserved_source', source=microphone)
    return microphone


def list_bindings(db, room):
    rows = db.execute('''SELECT room, seat, microphone FROM seat_bindings
                         WHERE room = ? ORDER BY seat''', (room,))
    return [SeatBinding(**dict(row)) for row in rows]


def find_binding_by_microphone(db, room, microphone):
    row = db.execute('''SELECT room, seat, microphone FROM seat_bindings
                        WHERE room = ? AND microphone = ?''', (room, microphone)).fetchone()
    return None if row is None else SeatBinding(**dict(row))


def configure_seat(db, room, seat, microphone):
    seat = seat_id(seat)
    microphone = microphone_id(microphone)
    with atomic(db):
        require_preparing(db, room, 'binding_frozen')
        bindings = {binding.seat: binding for binding in list_bindings(db, room)}
        existing = bindings.get(seat)
        if existing is not None and existing.microphone == microphone:
            return existing
        if existing is not None or any(item.microphone == microphone for item in bindings.values()):
            raise ServiceError(409, 'binding_conflict', room=room, seat=seat, microphone=microphone)
        db.execute('INSERT INTO seat_bindings VALUES (?, ?, ?)', (room, seat, microphone))
        return SeatBinding(room, seat, microphone)
