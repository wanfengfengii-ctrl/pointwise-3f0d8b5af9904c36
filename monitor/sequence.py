import json
from dataclasses import dataclass

from monitor.inbox import TurnMaterial, read_preview_frame, read_received_frame
from service_support import ServiceError, encode


SCHEMA = '''
CREATE TABLE IF NOT EXISTS seat_progress (
    room TEXT NOT NULL,
    seat TEXT NOT NULL CHECK (seat IN ('A', 'B')),
    next_beat INTEGER NOT NULL,
    next_play INTEGER NOT NULL,
    PRIMARY KEY (room, seat)
);
CREATE TABLE IF NOT EXISTS seat_dispositions (
    room TEXT NOT NULL,
    seat TEXT NOT NULL CHECK (seat IN ('A', 'B')),
    beat INTEGER NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('play', 'skip')),
    play_seq INTEGER,
    result TEXT NOT NULL,
    PRIMARY KEY (room, seat, beat),
    UNIQUE (room, seat, play_seq),
    CHECK ((action = 'play') = (play_seq IS NOT NULL))
);
'''


@dataclass(frozen=True)
class SeatProgress:
    room: str
    seat: str
    next_beat: int = 1
    next_play: int = 1


@dataclass(frozen=True)
class SeatDisposition:
    room: str
    seat: str
    beat: int
    action: str
    play_seq: int | None
    result: dict


def read_progress(db, room, seat):
    row = db.execute('SELECT next_beat, next_play FROM seat_progress WHERE room = ? AND seat = ?',
                     (room, seat)).fetchone()
    return SeatProgress(room, seat) if row is None else SeatProgress(room, seat, **dict(row))


def _disposition(row):
    data = dict(row)
    data['result'] = json.loads(data['result'])
    return SeatDisposition(**data)


def read_last_play(db, room, seat):
    row = db.execute('''SELECT * FROM seat_dispositions
                        WHERE room = ? AND seat = ? AND play_seq IS NOT NULL
                        ORDER BY play_seq DESC LIMIT 1''', (room, seat)).fetchone()
    return None if row is None else _disposition(row)


def list_seat_dispositions(db, room):
    rows = db.execute('SELECT * FROM seat_dispositions WHERE room = ? ORDER BY seat, beat', (room,))
    return [_disposition(row) for row in rows]


def open_turn(db, room, seat, beat):
    progress = read_progress(db, room, seat)
    if beat != progress.next_beat:
        raise ServiceError(409, 'out_of_order', room=room, seat=seat, beat=beat,
                           expected_beat=progress.next_beat)
    preview = read_preview_frame(db, room, beat, seat)
    if preview is not None:
        return progress, TurnMaterial(preview.room, preview.beat, preview.material,
                                      preview.material['issue_id'])
    received = read_received_frame(db, room, beat)
    if received is None:
        raise ServiceError(202, 'waiting', room=room, seat=seat, beat=beat)
    return progress, TurnMaterial(received.room, received.beat, received.material)


def _record(db, progress, action, play_seq, next_play, result):
    db.execute('''INSERT INTO seat_dispositions (room, seat, beat, action, play_seq, result)
                  VALUES (?, ?, ?, ?, ?, ?)''',
               (progress.room, progress.seat, progress.next_beat, action, play_seq, encode(result)))
    db.execute('''INSERT INTO seat_progress (room, seat, next_beat, next_play) VALUES (?, ?, ?, ?)
                  ON CONFLICT(room, seat) DO UPDATE SET
                  next_beat = excluded.next_beat, next_play = excluded.next_play''',
               (progress.room, progress.seat, progress.next_beat + 1, next_play))


def record_play(db, progress, result):
    _record(db, progress, 'play', progress.next_play, progress.next_play + 1, result)


def record_skip(db, progress, result):
    _record(db, progress, 'skip', None, progress.next_play, result)
