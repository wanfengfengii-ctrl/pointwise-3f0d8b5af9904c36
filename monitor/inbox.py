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
'''


@dataclass(frozen=True)
class ReceivedFrame:
    room: str
    beat: int
    material: dict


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


def read_received_frame(db, room, beat):
    row = db.execute('SELECT material FROM inbox WHERE room = ? AND beat = ?', (room, beat)).fetchone()
    return None if row is None else ReceivedFrame(room, beat, json.loads(row['material']))


def receive_frame(db, room, material, requested_beat=None):
    beat = _validate_material(room, material, requested_beat)
    payload = encode(material)
    with atomic(db):
        existing = read_received_frame(db, room, beat)
        if existing is not None:
            if encode(existing.material) != payload:
                raise ServiceError(409, 'frame_conflict', room=room, beat=beat)
            return existing
        db.execute('INSERT INTO inbox VALUES (?, ?, ?)', (room, beat, payload))
        return ReceivedFrame(room, beat, material)
