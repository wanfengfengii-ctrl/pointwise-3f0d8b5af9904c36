from dataclasses import dataclass

from service_support import ServiceError


SCHEMA = '''
CREATE TABLE IF NOT EXISTS background_inputs (
    room TEXT NOT NULL REFERENCES rooms(room),
    beat INTEGER NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (room, beat)
);
'''


@dataclass(frozen=True)
class BackgroundInput:
    room: str
    beat: int
    value: int

    def origin(self):
        return {'room': self.room, 'beat': self.beat, 'source': 'background'}


def read_background_input(db, room, beat):
    row = db.execute('SELECT value FROM background_inputs WHERE room = ? AND beat = ?', (room, beat)).fetchone()
    return None if row is None else BackgroundInput(room, beat, int(row['value']))


def store_background_input(db, room, beat, value):
    existing = read_background_input(db, room, beat)
    if existing is not None:
        if existing.value != value:
            raise ServiceError(409, 'input_conflict', room=room, beat=beat, source='background')
        return existing
    db.execute('INSERT INTO background_inputs VALUES (?, ?, ?)', (room, beat, str(value)))
    return BackgroundInput(room, beat, value)
