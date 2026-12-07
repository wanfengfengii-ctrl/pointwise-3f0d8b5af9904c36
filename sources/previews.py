import json
from dataclasses import dataclass

from service_support import ServiceError, atomic, beat_number, encode, identifier, seat_id
from show.rooms import read_room
from sources.background import read_background_input
from sources.microphones import read_microphone_inputs


SCHEMA = '''
CREATE TABLE IF NOT EXISTS preview_issues (
    room TEXT NOT NULL REFERENCES rooms(room),
    issue_id TEXT NOT NULL,
    beat INTEGER NOT NULL,
    seat TEXT NOT NULL CHECK (seat IN ('A', 'B')),
    payload TEXT NOT NULL,
    PRIMARY KEY (room, issue_id)
);
'''


@dataclass(frozen=True)
class PreviewIssue:
    room: str
    issue_id: str
    beat: int
    seat: str
    frame: dict

    def payload(self):
        return {'status': 'issued', 'room': self.room, 'beat': self.beat, 'seat': self.seat,
                'issue_id': self.issue_id, 'frame': self.frame}


def _decode(row):
    raw = json.loads(row['payload'])
    return PreviewIssue(raw['room'], raw['issue_id'], raw['beat'], raw['seat'], raw['frame'])


def read_preview_issue(db, room, issue_id):
    row = db.execute('SELECT payload FROM preview_issues WHERE room = ? AND issue_id = ?',
                     (room, issue_id)).fetchone()
    return None if row is None else _decode(row)


def list_preview_issues(db, room):
    rows = db.execute('SELECT payload FROM preview_issues WHERE room = ? ORDER BY beat, seat', (room,))
    return [_decode(row) for row in rows]


def issue_preview(db, room, beat, seat, issue_id):
    beat = beat_number(beat)
    seat = seat_id(seat)
    issue_id = identifier(issue_id, 'issue_id')
    with atomic(db):
        read_room(db, room)
        existing = read_preview_issue(db, room, issue_id)
        if existing is not None:
            if (existing.beat, existing.seat) != (beat, seat):
                raise ServiceError(409, 'preview_conflict', room=room, issue_id=issue_id)
            return existing
        prior = db.execute('SELECT issue_id FROM preview_issues WHERE room = ? LIMIT 1', (room,)).fetchone()
        if prior is not None:
            raise ServiceError(409, 'preview_conflict', room=room, issue_id=prior['issue_id'])
        current = read_room(db, room)
        if current.state == 'stopped':
            raise ServiceError(409, 'intake_stopped', room=room)
        if current.state != 'open':
            raise ServiceError(409, 'not_open', room=room)
        other = 'B' if seat == 'A' else 'A'
        background = read_background_input(db, room, beat)
        microphones = read_microphone_inputs(db, room, beat)
        if seat in microphones:
            raise ServiceError(409, 'preview_ineligible', room=room, beat=beat, seat=seat)
        if background is None or other not in microphones:
            raise ServiceError(202, 'preview_waiting', room=room, beat=beat, seat=seat)
        other_part = microphones[other]
        frame = {
            'kind': 'preview',
            'room': room,
            'beat': beat,
            'seat': seat,
            'issue_id': issue_id,
            'background': background.value,
            'background_origin': background.origin(),
            'microphones': {other: {'value': other_part.value, 'origin': other_part.origin()}},
        }
        issue = PreviewIssue(room, issue_id, beat, seat, frame)
        stored = {'room': room, 'issue_id': issue_id, 'beat': beat, 'seat': seat, 'frame': frame}
        db.execute('INSERT INTO preview_issues VALUES (?, ?, ?, ?, ?)',
                   (room, issue_id, beat, seat, encode(stored)))
        return issue
