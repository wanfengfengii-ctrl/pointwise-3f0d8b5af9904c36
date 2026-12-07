import argparse
import json
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from service_support import SEATS, ServiceError, amplitude, atomic, identifier, ledger, request_json, running_server
from show.live_api import initialize_live, serve_live
from show.rooms import create_room
from show.seats import configure_seat, list_bindings, microphone_id
from sources.checks import read_soundcheck, record_soundcheck


DEFAULT_SAMPLE = Path(__file__).resolve().parents[1] / 'samples' / 'lecture.json'


def _require_keys(data, keys):
    if not isinstance(data, dict) or data.keys() != set(keys):
        raise ValueError(f'expected sample fields {sorted(keys)}')


def _read_sample(path):
    with Path(path).open(encoding='utf-8') as source:
        sample = json.load(source)
    _require_keys(sample, ('room', 'bindings', 'soundchecks', 'beats'))
    identifier(sample['room'], 'room')
    _require_keys(sample['bindings'], SEATS)
    _require_keys(sample['soundchecks'], SEATS)
    microphones = [microphone_id(sample['bindings'][seat]) for seat in SEATS]
    if len(set(microphones)) != len(SEATS):
        raise ValueError('sample microphone names must be distinct')
    for value in sample['soundchecks'].values():
        amplitude(value)
    if not isinstance(sample['beats'], list) or not sample['beats']:
        raise ValueError('sample beats must be a nonempty list')
    for frame in sample['beats']:
        _require_keys(frame, ('background', *SEATS))
        for value in frame.values():
            amplitude(value)
    return sample


def _seed(db_path, sample):
    initialize_live(db_path)
    room = sample['room']
    with ledger(db_path) as db, atomic(db):
        current = create_room(db, room)
        bindings = {item.seat: item.microphone for item in list_bindings(db, room)}
        if current.state == 'preparing':
            for seat in SEATS:
                if seat not in bindings:
                    preferred = sample['bindings'][seat]
                    candidates = [preferred, *sample['bindings'].values()]
                    microphone = next(candidate for candidate in candidates if candidate not in bindings.values())
                    bindings[seat] = configure_seat(db, room, seat, microphone).microphone
                if read_soundcheck(db, room, seat) is None:
                    record_soundcheck(db, room, bindings[seat], sample['soundchecks'][seat])
        checks = [read_soundcheck(db, room, seat) for seat in SEATS]
        return {'room': room, 'state': current.state, 'bindings': bindings,
                'soundchecks': [asdict(item) for item in checks if item is not None]}


def seed_demo(db_path, sample_path=DEFAULT_SAMPLE):
    return _seed(db_path, _read_sample(sample_path))


def _ok(port, method, route, **params):
    status, result = request_json(port, method, route, params)
    if status != 200:
        raise RuntimeError(f'{method} {route} returned {status}: {result}')
    return result


def _run_demo(sample):
    from archive.api import serve_archive
    from monitor.api import serve_monitor

    with TemporaryDirectory(prefix='lecture-demo-') as directory, ExitStack() as stack:
        root = Path(directory)
        live_db = root / 'live.sqlite3'
        monitor_db = root / 'monitor.sqlite3'
        archive_db = root / 'archive.sqlite3'
        seeded = _seed(live_db, sample)
        room = seeded['room']
        live = stack.enter_context(running_server(serve_live(live_db)))
        monitor = stack.enter_context(running_server(serve_monitor(monitor_db)))
        archive = stack.enter_context(running_server(serve_archive(archive_db, live_db, monitor_db)))
        opened = _ok(live, 'POST', '/open', room=room, opening_id='demo-open')
        public = []
        for beat, values in enumerate(sample['beats'], start=1):
            sources = {'background': values['background']}
            sources.update({opened['bindings'][seat]: values[seat] for seat in SEATS})
            for source, value in sources.items():
                _ok(live, 'POST', '/submit', room=room, beat=beat, source=source, value=value)
            sent = _ok(live, 'POST', '/dispatch', room=room, beat=beat)
            public.append(_ok(live, 'GET', '/public', room=room, beat=beat))
            _ok(monitor, 'POST', '/receive', room=room, beat=beat, frame=sent['frame'])
        receipts = {seat: [] for seat in SEATS}
        for beat in range(1, len(public) + 1):
            for seat in SEATS:
                request_id = f'demo-{seat}-{beat}'
                action = 'skip' if seat == 'A' and beat == 2 else 'play'
                result = _ok(monitor, 'POST', '/play', room=room, seat=seat, beat=beat,
                             request_id=request_id, action=action)
                recovered = _ok(monitor, 'GET', '/receipt', room=room, seat=seat, request_id=request_id)
                if recovered != result:
                    raise RuntimeError(f'request {request_id} did not return its original result')
                receipts[seat].append(recovered)
        sealed = _ok(archive, 'POST', '/seal', room=room, seal_id='demo-close')['record']
        review = _ok(archive, 'GET', '/review', seal_id='demo-close', track='A')
        print(json.dumps({'setup': seeded, 'opened': opened, 'public': public,
                          'receipts': receipts, 'sealed': sealed, 'review': review}, ensure_ascii=False))


def main(argv=None):
    parser = argparse.ArgumentParser(description='Initialize or demonstrate a lecture room')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--db', type=Path)
    mode.add_argument('--demo', action='store_true')
    parser.add_argument('--sample', type=Path, default=DEFAULT_SAMPLE)
    args = parser.parse_args(argv)
    try:
        if args.demo:
            _run_demo(_read_sample(args.sample))
        else:
            print(json.dumps(seed_demo(args.db, args.sample), ensure_ascii=False))
    except (ValueError, OSError, ServiceError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
