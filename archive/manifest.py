import json
from dataclasses import asdict, dataclass

from archive.reconcile import Settlement
from service_support import encode


SCHEMA = '''
CREATE TABLE IF NOT EXISTS seal_requests (
    seal_id TEXT PRIMARY KEY,
    room TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS closing_records (
    seal_id TEXT PRIMARY KEY REFERENCES seal_requests(seal_id),
    record TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class ClosingRecord:
    seal_id: str
    room: str
    public: list[dict]
    seats: dict[str, list[dict]]

    def payload(self):
        return asdict(self)


def build_closing_record(seal_id, room, settlement: Settlement):
    if settlement.missing:
        raise ValueError('cannot archive unsettled beats')
    seats = {}
    for seat, dispositions in settlement.by_seat.items():
        played = [item for item in dispositions if item.play_seq is not None]
        played.sort(key=lambda item: item.play_seq)
        seats[seat] = [item.result for item in played]
    return ClosingRecord(seal_id, room, settlement.public, seats)


def store_closing_record(db, record):
    db.execute('INSERT INTO closing_records VALUES (?, ?)', (record.seal_id, encode(record.payload())))


def read_closing_record(db, seal_id):
    row = db.execute('SELECT record FROM closing_records WHERE seal_id = ?', (seal_id,)).fetchone()
    return None if row is None else ClosingRecord(**json.loads(row['record']))
