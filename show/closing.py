import json
from dataclasses import dataclass

from service_support import ServiceError, atomic, encode
from show.rooms import read_room
from sources.frames import list_ready_beats


SCHEMA = '''
CREATE TABLE IF NOT EXISTS close_boundaries (
    room TEXT PRIMARY KEY REFERENCES rooms(room),
    beats TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class CloseBoundary:
    room: str
    beats: tuple[int, ...]


def read_close_boundary(db, room):
    row = db.execute('SELECT beats FROM close_boundaries WHERE room = ?', (room,)).fetchone()
    return None if row is None else CloseBoundary(room, tuple(json.loads(row['beats'])))


def stop_intake(db, room):
    with atomic(db):
        current = read_room(db, room)
        boundary = read_close_boundary(db, room)
        if boundary is not None:
            return boundary
        if current.state != 'open':
            raise ServiceError(409, 'not_open', room=room)
        boundary = CloseBoundary(room, tuple(list_ready_beats(db, room)))
        db.execute('INSERT INTO close_boundaries VALUES (?, ?)', (room, encode(boundary.beats)))
        db.execute("UPDATE rooms SET state = 'stopped' WHERE room = ?", (room,))
        return boundary
