from dataclasses import dataclass

from service_support import ServiceError, amplitude, atomic, identifier
from show.rooms import require_preparing
from show.seats import find_binding_by_microphone


SCHEMA = '''
CREATE TABLE IF NOT EXISTS soundchecks (
    room TEXT NOT NULL,
    seat TEXT NOT NULL,
    microphone TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (room, seat),
    FOREIGN KEY (room, seat) REFERENCES seat_bindings(room, seat)
);
'''


@dataclass(frozen=True)
class SoundcheckResult:
    room: str
    seat: str
    microphone: str
    value: int
    passed: bool


def _as_result(row):
    value = int(row['value'])
    return SoundcheckResult(row['room'], row['seat'], row['microphone'], value, value != 0)


def read_soundcheck(db, room, seat):
    row = db.execute('SELECT * FROM soundchecks WHERE room = ? AND seat = ?', (room, seat)).fetchone()
    return None if row is None else _as_result(row)


def list_passed_checks(db, room):
    rows = db.execute('''SELECT c.* FROM soundchecks AS c JOIN seat_bindings AS b
                         ON c.room = b.room AND c.seat = b.seat AND c.microphone = b.microphone
                         WHERE c.room = ? AND c.value <> '0' ORDER BY c.seat''', (room,))
    return [_as_result(row) for row in rows]


def record_soundcheck(db, room, microphone, value):
    microphone = identifier(microphone, 'microphone')
    value = amplitude(value)
    with atomic(db):
        require_preparing(db, room, 'calibration_closed')
        binding = find_binding_by_microphone(db, room, microphone)
        if binding is None:
            raise ServiceError(404, 'unknown_microphone', room=room, microphone=microphone)
        db.execute('''INSERT INTO soundchecks VALUES (?, ?, ?, ?)
                      ON CONFLICT(room, seat) DO UPDATE SET
                      microphone = excluded.microphone, value = excluded.value''',
                   (room, binding.seat, microphone, str(value)))
        return SoundcheckResult(room, binding.seat, microphone, value, value != 0)
