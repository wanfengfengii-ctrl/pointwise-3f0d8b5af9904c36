import json
from dataclasses import dataclass

from service_support import encode


SCHEMA = '''
CREATE TABLE IF NOT EXISTS dispatch_records (
    room TEXT NOT NULL,
    beat INTEGER NOT NULL,
    public TEXT NOT NULL,
    material TEXT NOT NULL,
    PRIMARY KEY (room, beat),
    FOREIGN KEY (room, beat) REFERENCES source_frames(room, beat)
);
'''


@dataclass(frozen=True)
class DispatchRecord:
    room: str
    beat: int
    public: dict
    frame: dict


def save_dispatch(db, record):
    db.execute('INSERT INTO dispatch_records VALUES (?, ?, ?, ?)',
               (record.room, record.beat, encode(record.public), encode(record.frame)))


def read_dispatch(db, room, beat):
    row = db.execute('SELECT public, material FROM dispatch_records WHERE room = ? AND beat = ?',
                     (room, beat)).fetchone()
    if row is None:
        return None
    return DispatchRecord(room, beat, json.loads(row['public']), json.loads(row['material']))


def read_public_frame(db, room, beat):
    row = db.execute('SELECT public FROM dispatch_records WHERE room = ? AND beat = ?', (room, beat)).fetchone()
    return None if row is None else json.loads(row['public'])


def list_public_frames(db, room):
    rows = db.execute('SELECT public FROM dispatch_records WHERE room = ? ORDER BY beat', (room,))
    return [json.loads(row['public']) for row in rows]
