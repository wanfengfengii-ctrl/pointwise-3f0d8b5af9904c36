from dataclasses import dataclass

from service_support import ServiceError, atomic, identifier


SCHEMA = '''
CREATE TABLE IF NOT EXISTS rooms (
    room TEXT PRIMARY KEY,
    state TEXT NOT NULL CHECK (state IN ('preparing', 'open', 'stopped')),
    opening_id TEXT,
    CHECK ((state = 'preparing') = (opening_id IS NULL))
);
'''


@dataclass(frozen=True)
class Room:
    room: str
    state: str
    opening_id: str | None


def read_room(db, room):
    row = db.execute('SELECT room, state, opening_id FROM rooms WHERE room = ?', (room,)).fetchone()
    if row is None:
        raise ServiceError(404, 'unknown_room', room=room)
    return Room(**dict(row))


def create_room(db, room):
    room = identifier(room, 'room')
    with atomic(db):
        db.execute('''INSERT INTO rooms (room, state) VALUES (?, 'preparing')
                      ON CONFLICT(room) DO NOTHING''', (room,))
        return read_room(db, room)


def require_preparing(db, room, conflict):
    current = read_room(db, room)
    if current.state != 'preparing':
        raise ServiceError(409, conflict, room=room, state=current.state)
    return current
