from dataclasses import dataclass

from mix.history import list_public_frames
from monitor.sequence import SeatDisposition, list_seat_dispositions
from service_support import atomic
from show.closing import CloseBoundary
from show.seats import list_bindings
from sources.previews import list_preview_issues


@dataclass(frozen=True)
class Settlement:
    public: list[dict]
    by_seat: dict[str, list[SeatDisposition]]
    missing: list[dict]


def reconcile_room(live_db, monitor_db, boundary: CloseBoundary):
    room = boundary.room
    # The membership is frozen. Public records and seat dispositions are append-only.
    with atomic(live_db, write=False):
        seats = [binding.seat for binding in list_bindings(live_db, room)]
        public_by_beat = {item['beat']: item for item in list_public_frames(live_db, room)}
        preview_issues = list_preview_issues(live_db, room)
    with atomic(monitor_db, write=False):
        by_key = {(item.seat, item.beat): item for item in list_seat_dispositions(monitor_db, room)}
    public = []
    by_seat = {seat: [] for seat in seats}
    missing = []
    boundary_beats = set(boundary.beats)
    # Preview beats that never became complete source frames sit outside the stop
    # boundary: they have no public track and no other-seat obligation.
    for beat in boundary.beats:
        published = public_by_beat.get(beat)
        if published is None:
            missing.append({'beat': beat, 'track': 'public'})
        else:
            public.append(published)
        for seat in seats:
            disposition = by_key.get((seat, beat))
            if disposition is None:
                missing.append({'beat': beat, 'track': 'seat', 'seat': seat})
            else:
                by_seat[seat].append(disposition)
    for issue in preview_issues:
        key = (issue.seat, issue.beat)
        if issue.beat in boundary_beats:
            continue
        disposition = by_key.get(key)
        if disposition is None:
            missing.append({'beat': issue.beat, 'track': 'seat', 'seat': issue.seat})
        else:
            by_seat[issue.seat].append(disposition)
    return Settlement(public, by_seat, missing)
