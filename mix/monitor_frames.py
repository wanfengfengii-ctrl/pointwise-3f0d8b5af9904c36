from dataclasses import dataclass

from sources.frames import SourceFrame


@dataclass(frozen=True)
class MonitorFrame:
    room: str
    beat: int
    background: int
    background_origin: dict
    microphones: dict[str, dict]


def build_monitor_frame(frame: SourceFrame):
    microphones = {seat: {'value': part.value, 'origin': part.origin()}
                   for seat, part in frame.microphones.items()}
    return MonitorFrame(frame.room, frame.beat, frame.background.value, frame.background.origin(), microphones)
