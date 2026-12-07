from dataclasses import asdict, dataclass

from mix.history import DispatchRecord, read_dispatch, read_public_frame, save_dispatch
from mix.monitor_frames import build_monitor_frame
from mix.public_feed import compute_public_mix
from service_support import atomic, beat_number
from show.rooms import read_room
from sources.frames import read_source_frame


@dataclass(frozen=True)
class DispatchResult:
    room: str
    beat: int
    record: DispatchRecord | None

    def payload(self):
        if self.record is None:
            return {'status': 'waiting_sources', 'room': self.room, 'beat': self.beat}
        return {'status': 'dispatched', 'room': self.room, 'beat': self.beat,
                'public': self.record.public, 'frame': self.record.frame}


def dispatch_frame(db, room, beat):
    beat = beat_number(beat)
    with atomic(db):
        read_room(db, room)
        record = read_dispatch(db, room, beat)
        if record is not None:
            return DispatchResult(room, beat, record)
        frame = read_source_frame(db, room, beat)
        if frame is None:
            return DispatchResult(room, beat, None)
        preceding = read_public_frame(db, room, beat - 1)
        public = compute_public_mix(frame, preceding is not None and preceding['has_voice'])
        material = build_monitor_frame(frame)
        record = DispatchRecord(room, beat, asdict(public), asdict(material))
        save_dispatch(db, record)
        return DispatchResult(room, beat, record)
