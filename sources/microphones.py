from dataclasses import dataclass

from service_support import ServiceError
from show.seats import find_binding_by_microphone


SCHEMA = '''
CREATE TABLE IF NOT EXISTS microphone_inputs (
    room TEXT NOT NULL,
    beat INTEGER NOT NULL,
    seat TEXT NOT NULL,
    microphone TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (room, beat, seat),
    FOREIGN KEY (room, seat) REFERENCES seat_bindings(room, seat)
);
'''


@dataclass(frozen=True)
class MicrophoneInput:
    room: str
    beat: int
    seat: str
    microphone: str
    value: int

    def origin(self):
        return {'room': self.room, 'beat': self.beat, 'seat': self.seat, 'source': self.microphone}


def read_microphone_inputs(db, room, beat):
    rows = db.execute('''SELECT seat, microphone, value FROM microphone_inputs
                         WHERE room = ? AND beat = ? ORDER BY seat''', (room, beat))
    return {row['seat']: MicrophoneInput(room, beat, row['seat'], row['microphone'], int(row['value']))
            for row in rows}


def store_microphone_input(db, room, beat, microphone, value):
    binding = find_binding_by_microphone(db, room, microphone)
    if binding is None:
        raise ServiceError(404, 'unknown_microphone', room=room, microphone=microphone)
    existing = read_microphone_inputs(db, room, beat).get(binding.seat)
    if existing is not None:
        if existing.value != value:
            raise ServiceError(409, 'input_conflict', room=room, beat=beat, source=microphone)
        return existing
    db.execute('INSERT INTO microphone_inputs VALUES (?, ?, ?, ?, ?)',
               (room, beat, binding.seat, microphone, str(value)))
    return MicrophoneInput(room, beat, binding.seat, microphone, value)
