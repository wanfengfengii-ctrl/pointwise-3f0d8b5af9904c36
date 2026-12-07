import json
from dataclasses import asdict, dataclass

from service_support import SEATS, encode
from sources.background import BackgroundInput, read_background_input
from sources.microphones import MicrophoneInput, read_microphone_inputs


SCHEMA = '''
CREATE TABLE IF NOT EXISTS source_frames (
    room TEXT NOT NULL REFERENCES rooms(room),
    beat INTEGER NOT NULL,
    frame TEXT NOT NULL,
    PRIMARY KEY (room, beat)
);
'''


@dataclass(frozen=True)
class SourceFrame:
    room: str
    beat: int
    background: BackgroundInput
    microphones: dict[str, MicrophoneInput]


def read_source_frame(db, room, beat):
    row = db.execute('SELECT frame FROM source_frames WHERE room = ? AND beat = ?', (room, beat)).fetchone()
    if row is None:
        return None
    raw = json.loads(row['frame'])
    background = BackgroundInput(**raw['background'])
    microphones = {seat: MicrophoneInput(**part) for seat, part in raw['microphones'].items()}
    return SourceFrame(raw['room'], raw['beat'], background, microphones)


def freeze_ready_frame(db, room, beat):
    existing = read_source_frame(db, room, beat)
    if existing is not None:
        return existing
    background = read_background_input(db, room, beat)
    microphones = read_microphone_inputs(db, room, beat)
    if background is None or any(seat not in microphones for seat in SEATS):
        return None
    frame = SourceFrame(room, beat, background, microphones)
    db.execute('INSERT INTO source_frames VALUES (?, ?, ?)', (room, beat, encode(asdict(frame))))
    return frame


def list_ready_beats(db, room):
    rows = db.execute('SELECT beat FROM source_frames WHERE room = ? ORDER BY beat', (room,))
    return [row['beat'] for row in rows]
