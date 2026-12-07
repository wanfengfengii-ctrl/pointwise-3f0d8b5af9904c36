import json
from dataclasses import dataclass

from service_support import ServiceError, encode


SCHEMA = '''
CREATE TABLE IF NOT EXISTS request_receipts (
    room TEXT NOT NULL,
    seat TEXT NOT NULL,
    request_id TEXT NOT NULL,
    beat INTEGER NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('play', 'skip')),
    result TEXT NOT NULL,
    PRIMARY KEY (room, seat, request_id),
    UNIQUE (room, seat, beat),
    FOREIGN KEY (room, seat, beat) REFERENCES seat_dispositions(room, seat, beat)
);
'''


@dataclass(frozen=True)
class RequestReceipt:
    room: str
    seat: str
    request_id: str
    beat: int
    action: str
    result: dict


def read_receipt(db, room, seat, request_id):
    row = db.execute('''SELECT beat, action, result FROM request_receipts
                        WHERE room = ? AND seat = ? AND request_id = ?''', (room, seat, request_id)).fetchone()
    if row is None:
        return None
    return RequestReceipt(room, seat, request_id, row['beat'], row['action'], json.loads(row['result']))


def match_original_request(db, room, seat, request_id, beat, action):
    receipt = read_receipt(db, room, seat, request_id)
    if receipt is not None and (receipt.beat, receipt.action) != (beat, action):
        raise ServiceError(409, 'request_conflict', room=room, seat=seat, request_id=request_id)
    return receipt


def store_receipt(db, receipt):
    db.execute('''INSERT INTO request_receipts (room, seat, request_id, beat, action, result)
                  VALUES (?, ?, ?, ?, ?, ?)''',
               (receipt.room, receipt.seat, receipt.request_id, receipt.beat, receipt.action,
                encode(receipt.result)))
