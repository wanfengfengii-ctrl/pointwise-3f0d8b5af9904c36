from dataclasses import dataclass

from service_support import half_level
from sources.frames import SourceFrame


@dataclass(frozen=True)
class PublicMix:
    room: str
    beat: int
    background: int
    microphone: int
    sound: int
    has_voice: bool
    origins: dict


def compute_public_mix(frame: SourceFrame, preceding_has_voice: bool):
    microphones = frame.microphones
    has_voice = any(part.value != 0 for part in microphones.values())
    contribution = sum(part.value for part in microphones.values())
    original_background = frame.background.value
    background = half_level(original_background) if has_voice or preceding_has_voice else original_background
    origins = {'background': frame.background.origin(),
               'microphones': {seat: part.origin() for seat, part in microphones.items()}}
    return PublicMix(frame.room, frame.beat, background, contribution,
                     background + contribution, has_voice, origins)
