import argparse
from pathlib import Path

from archive import manifest
from archive.public_review import review_public
from archive.seal import seal_room
from archive.seat_review import review_seat
from service_support import JsonHandler, LocalServer, identifier, initialize, ledger, run_server


def _seal(paths, data):
    room = identifier(data.get('room'), 'room')
    with ledger(paths['db'], 'rw') as db:
        result = seal_room(db, paths['live'], paths['monitor'], room, data.get('seal_id'))
    return (200 if result.record is not None else 202), result.payload()


def _review(paths, data):
    seal_id = identifier(data.get('seal_id'), 'seal_id')
    track = data.get('track')
    with ledger(paths['db'], 'ro') as db:
        if track == 'public':
            return 200, review_public(db, seal_id)
        return 200, review_seat(db, seal_id, track)


class ArchiveRequestHandler(JsonHandler):
    def do_POST(self):
        self.handle_json('POST', {'/seal': _seal})

    def do_GET(self):
        self.handle_json('GET', {'/review': _review})


def serve_archive(db_path, live_db_path, monitor_db_path, port=0):
    paths = [Path(path).resolve() for path in (db_path, live_db_path, monitor_db_path)]
    if len(set(paths)) != len(paths):
        raise ValueError('archive, live and monitor require distinct ledger files')
    initialize(paths[0], manifest.SCHEMA)
    return LocalServer(ArchiveRequestHandler, port, db=paths[0], live=paths[1], monitor=paths[2])


def main():
    parser = argparse.ArgumentParser(description='Run the lecture settlement and review service')
    parser.add_argument('--db', required=True, type=Path)
    parser.add_argument('--live-db', required=True, type=Path)
    parser.add_argument('--monitor-db', required=True, type=Path)
    parser.add_argument('--port', required=True, type=int)
    args = parser.parse_args()
    run_server(serve_archive(args.db, args.live_db, args.monitor_db, args.port))


if __name__ == '__main__':
    main()
