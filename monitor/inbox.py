import json
from dataclasses import dataclass

from service_support import SEATS, ServiceError, amplitude, atomic, beat_number, encode, identifier


SCHEMA = '''
CREATE TABLE IF NOT EXISTS inbox (
    room TEXT NOT NULL,
    beat INTEGER NOT NULL,
    material TEXT NOT NULL,
    PRIMARY KEY (room, beat)
);
CREATE TABLE IF NOT EXISTS preview_inbox (
    room TEXT NOT NULL,
    beat INTEGER NOT NULL,
    seat TEXT NOT NULL CHECK (seat IN ('A', 'B')),
    issue_id TEXT NOT NULL,
    material TEXT NOT NULL,
    PRIMARY KEY (room, beat, seat)
);
'''


@dataclass(frozen=True)
class ReceivedFrame:
    room: str
    beat: int
    material: dict


@dataclass(frozen=True)
class TurnMaterial:
    room: str
    beat: int
    material: dict
    issue_id: str | None = None


def _validate_origin(origin, room, beat, seat=None):
    if not isinstance(origin, dict):
        raise ServiceError(400, 'invalid_frame', field='origin')
    if origin.get('room') != room or beat_number(origin.get('beat')) != beat:
        raise ServiceError(400, 'invalid_frame', field='origin')
    source = identifier(origin.get('source'), 'source')
    if seat is None:
        if source != 'background' or 'seat' in origin:
            raise ServiceError(400, 'invalid_frame', field='background_origin')
    elif origin.get('seat') != seat or source == 'background':
        raise ServiceError(400, 'invalid_frame', field='microphone_origin')
    return source


def _validate_material(room, material, requested_beat):
    if not isinstance(material, dict):
        raise ServiceError(400, 'invalid_frame', field='frame')
    material_room = identifier(material.get('room'), 'room')
    beat = beat_number(material.get('beat'))
    if material_room != room:
        raise ServiceError(409, 'frame_room_mismatch', room=room, material_room=material_room)
    if requested_beat is not None and beat_number(requested_beat) != beat:
        raise ServiceError(409, 'frame_beat_mismatch', beat=requested_beat, material_beat=beat)
    amplitude(material.get('background'))
    _validate_origin(material.get('background_origin'), room, beat)
    microphones = material.get('microphones')
    if not isinstance(microphones, dict) or microphones.keys() != set(SEATS):
        raise ServiceError(400, 'invalid_frame', field='microphones')
    names = set()
    for seat, item in microphones.items():
        if not isinstance(item, dict):
            raise ServiceError(400, 'invalid_frame', field='microphones')
        amplitude(item.get('value'))
        names.add(_validate_origin(item.get('origin'), room, beat, seat))
    if len(names) != len(SEATS):
        raise ServiceError(400, 'invalid_frame', field='microphone_origin')
    return beat


def _validate_preview(room, material, requested_beat):
    if not isinstance(material, dict):
        raise ServiceError(400, 'invalid_frame', field='frame')
    material_room = identifier(material.get('room'), 'room')
    beat = beat_number(material.get('beat'))
    if material_room != room:
        raise ServiceError(409, 'frame_room_mismatch', room=room, material_room=material_room)
    if requested_beat is not None and beat_number(requested_beat) != beat:
        raise ServiceError(409, 'frame_beat_mismatch', beat=requested_beat, material_beat=beat)
    seat = material.get('seat')
    if seat not in SEATS:
        raise ServiceError(400, 'invalid_frame', field='seat')
    issue_id = identifier(material.get('issue_id'), 'issue_id')
    amplitude(material.get('background'))
    _validate_origin(material.get('background_origin'), room, beat)
    other = 'B' if seat == 'A' else 'A'
    microphones = material.get('microphones')
    if not isinstance(microphones, dict) or set(microphones) != {other}:
        raise ServiceError(400, 'invalid_frame', field='microphones')
    item = microphones[other]
    if not isinstance(item, dict):
        raise ServiceError(400, 'invalid_frame', field='microphones')
    amplitude(item.get('value'))
    _validate_origin(item.get('origin'), room, beat, other)
    return beat, seat, issue_id


def _shared_material(material, seat):
    other = 'B' if seat == 'A' else 'A'
    return {
        'room': material['room'],
        'beat': material['beat'],
        'background': material['background'],
        'background_origin': material['background_origin'],
        'microphone': material['microphones'][other],
    }


def _raise_conflict(room, beat):
    raise ServiceError(409, 'frame_conflict', room=room, beat=beat)


def read_received_frame(db, room, beat):
    row = db.execute('SELECT material FROM inbox WHERE room = ? AND beat = ?', (room, beat)).fetchone()
    return None if row is None else ReceivedFrame(room, beat, json.loads(row['material']))


def read_preview_frame(db, room, beat, seat):
    row = db.execute('''SELECT material FROM preview_inbox
                        WHERE room = ? AND beat = ? AND seat = ?''', (room, beat, seat)).fetchone()
    return None if row is None else ReceivedFrame(room, beat, json.loads(row['material']))


def list_preview_frames(db, room):
    rows = db.execute('SELECT material FROM preview_inbox WHERE room = ? ORDER BY beat, seat', (room,))
    frames = []
    for row in rows:
        material = json.loads(row['material'])
        frames.append(ReceivedFrame(room, material['beat'], material))
    return frames


def receive_frame(db, room, material, requested_beat=None):
    if isinstance(material, dict) and material.get('kind') == 'preview':
        return _receive_preview(db, room, material, requested_beat)
    beat = _validate_material(room, material, requested_beat)
    payload = encode(material)
    with atomic(db):
        existing = read_received_frame(db, room, beat)
        if existing is not None:
            if encode(existing.material) != payload:
                _raise_conflict(room, beat)
            return existing
        for preview in list_preview_frames(db, room):
            if preview.beat != beat:
                continue
            seat = preview.material['seat']
            if encode(_shared_material(preview.material, seat)) != encode(_shared_material(material, seat)):
                _raise_conflict(room, beat)
        db.execute('INSERT INTO inbox VALUES (?, ?, ?)', (room, beat, payload))
        return ReceivedFrame(room, beat, material)


def _receive_preview(db, room, material, requested_beat):
    beat, seat, issue_id = _validate_preview(room, material, requested_beat)
    payload = encode(material)
    with atomic(db):
        existing = read_preview_frame(db, room, beat, seat)
        if existing is not None:
            if encode(existing.material) != payload:
                _raise_conflict(room, beat)
            return existing
        full = read_received_frame(db, room, beat)
        if full is not None and encode(_shared_material(material, seat)) != \
                encode(_shared_material(full.material, seat)):
            _raise_conflict(room, beat)
        db.execute('INSERT INTO preview_inbox VALUES (?, ?, ?, ?, ?)',
                   (room, beat, seat, issue_id, payload))
        return ReceivedFrame(room, beat, material)
