from dataclasses import dataclass

from service_support import ServiceError, amplitude, atomic, beat_number, identifier
from show.rooms import read_room
from sources.background import store_background_input
from sources.frames import freeze_ready_frame
from sources.microphones import store_microphone_input


@dataclass(frozen=True)
class SubmissionResult:
    room: str
    beat: int
    source: str
    value: int
    ready: bool
    origin: dict


def submit_input(db, room, beat, source, value):
    beat = beat_number(beat)
    source = identifier(source, 'source')
    value = amplitude(value)
    with atomic(db):
        current = read_room(db, room)
        if current.state == 'stopped':
            raise ServiceError(409, 'intake_stopped', room=room)
        if current.state != 'open':
            raise ServiceError(409, 'not_open', room=room)
        if source == 'background':
            part = store_background_input(db, room, beat, value)
        else:
            part = store_microphone_input(db, room, beat, source, value)
        ready = freeze_ready_frame(db, room, beat) is not None
        return SubmissionResult(room, beat, source, part.value, ready, part.origin())
