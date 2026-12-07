from archive.manifest import read_closing_record
from service_support import ServiceError


def review_public(db, seal_id):
    record = read_closing_record(db, seal_id)
    if record is None:
        raise ServiceError(404, 'unknown_seal', seal_id=seal_id)
    return {'seal_id': seal_id, 'room': record.room, 'track': 'public', 'items': record.public}
