import argparse
from dataclasses import asdict
from pathlib import Path

from mix import history
from mix.dispatch import dispatch_frame
from service_support import JsonHandler, LocalServer, ServiceError, identifier, initialize, ledger, query_beat, run_server
from show import closing, rooms, seats
from show.opening import open_room
from sources import background, checks, frames, microphones, previews
from sources.submissions import submit_input


def initialize_live(path):
    initialize(path, rooms.SCHEMA, seats.SCHEMA, checks.SCHEMA, microphones.SCHEMA,
               background.SCHEMA, frames.SCHEMA, closing.SCHEMA, history.SCHEMA, previews.SCHEMA)


def _room(data):
    return identifier(data.get('room'), 'room')


def _configure(paths, data):
    with ledger(paths['db'], 'rw') as db:
        binding = seats.configure_seat(db, _room(data), data.get('seat'), data.get('microphone'))
    return 200, {'status': 'configured', **asdict(binding)}


def _soundcheck(paths, data):
    with ledger(paths['db'], 'rw') as db:
        result = checks.record_soundcheck(db, _room(data), data.get('microphone'), data.get('value'))
    return 200, {'status': 'checked', **asdict(result)}


def _open(paths, data):
    with ledger(paths['db'], 'rw') as db:
        return 200, open_room(db, _room(data), data.get('opening_id'))


def _submit(paths, data):
    with ledger(paths['db'], 'rw') as db:
        result = submit_input(db, _room(data), data.get('beat'), data.get('source'), data.get('value'))
    return 200, {'status': 'accepted', **asdict(result)}


def _dispatch(paths, data):
    with ledger(paths['db'], 'rw') as db:
        result = dispatch_frame(db, _room(data), data.get('beat'))
    return (200 if result.record is not None else 202), result.payload()


def _preview_issue(paths, data):
    with ledger(paths['db'], 'rw') as db:
        issue = previews.issue_preview(db, _room(data), data.get('beat'), data.get('seat'),
                                       data.get('issue_id'))
    return 200, issue.payload()


def _public(paths, data):
    room, beat = _room(data), query_beat(data.get('beat'))
    with ledger(paths['db'], 'ro') as db:
        public = history.read_public_frame(db, room, beat)
    if public is None:
        raise ServiceError(404, 'missing_public', room=room, beat=beat)
    return 200, public


class LiveRequestHandler(JsonHandler):
    def do_POST(self):
        self.handle_json('POST', {'/configure': _configure, '/soundcheck': _soundcheck,
                                  '/open': _open, '/submit': _submit, '/dispatch': _dispatch,
                                  '/preview-issue': _preview_issue})

    def do_GET(self):
        self.handle_json('GET', {'/public': _public})


def serve_live(db_path, port=0):
    initialize_live(db_path)
    return LocalServer(LiveRequestHandler, port, db=db_path)


def main():
    parser = argparse.ArgumentParser(description='Run the lecture room and public feed service')
    parser.add_argument('--db', required=True, type=Path)
    parser.add_argument('--port', required=True, type=int)
    args = parser.parse_args()
    run_server(serve_live(args.db, args.port))


if __name__ == '__main__':
    main()
