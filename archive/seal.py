from dataclasses import dataclass

from archive.manifest import ClosingRecord, build_closing_record, read_closing_record, store_closing_record
from archive.reconcile import reconcile_room
from service_support import ServiceError, atomic, identifier, ledger
from show.closing import stop_intake


@dataclass(frozen=True)
class SealResult:
    room: str
    seal_id: str
    record: ClosingRecord | None
    missing: list[dict]

    def payload(self):
        if self.record is None:
            return {'status': 'pending', 'room': self.room, 'seal_id': self.seal_id, 'missing': self.missing}
        return {'status': 'sealed', 'record': self.record.payload()}


def seal_room(db, live_path, monitor_path, room, seal_id):
    seal_id = identifier(seal_id, 'seal_id')
    with atomic(db):
        original = db.execute('SELECT room FROM seal_requests WHERE seal_id = ?', (seal_id,)).fetchone()
        if original is not None and original['room'] != room:
            raise ServiceError(409, 'seal_conflict', seal_id=seal_id)
        record = read_closing_record(db, seal_id)
        if record is not None:
            return SealResult(room, seal_id, record, [])
        # Open both ledgers before creating the independently committed source boundary.
        with ledger(live_path, 'rw') as live_db, ledger(monitor_path, 'ro') as monitor_db:
            boundary = stop_intake(live_db, room)
            db.execute('''INSERT INTO seal_requests VALUES (?, ?)
                          ON CONFLICT(seal_id) DO NOTHING''', (seal_id, room))
            settlement = reconcile_room(live_db, monitor_db, boundary)
        if settlement.missing:
            return SealResult(room, seal_id, None, settlement.missing)
        record = build_closing_record(seal_id, room, settlement)
        store_closing_record(db, record)
        return SealResult(room, seal_id, record, [])
