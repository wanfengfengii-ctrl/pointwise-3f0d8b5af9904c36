import argparse
import json
import unittest
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit

from archive.api import serve_archive
from monitor.api import serve_monitor
from service_support import run_server, running_server
from show.live_api import LiveRequestHandler, serve_live
from show.seed import seed_demo
from tests.support import LectureCase


class RuntimeLiveHandler(LiveRequestHandler):
    def do_GET(self):
        if urlsplit(self.path).path == "/health":
            self.handle_json("GET", {"/health": self.health})
        else:
            super().do_GET()

    def health(self, paths, data):
        return 200, {"status": "ready", **self.server.lecture_ports}


def serve(directory, port):
    directory.mkdir(parents=True, exist_ok=True)
    live_db = directory / "live.sqlite3"
    monitor_db = directory / "monitor.sqlite3"
    archive_db = directory / "archive.sqlite3"
    seed_demo(live_db)
    with ExitStack() as stack:
        monitor = stack.enter_context(running_server(serve_monitor(monitor_db)))
        archive = stack.enter_context(running_server(serve_archive(archive_db, live_db, monitor_db)))
        live = serve_live(live_db, port)
        live.RequestHandlerClass = RuntimeLiveHandler
        live.lecture_ports = {"live": live.server_port, "monitor": monitor, "archive": archive}
        run_server(live)


def show(case, **records):
    print(json.dumps({"case": case, **records}, ensure_ascii=False, sort_keys=True), flush=True)


class Scenario(LectureCase):
    def setUp(self):
        super().setUp()
        self.start_live()
        self.start_monitor()
        self.start_archive()
        self.opened()

    def partial(self):
        background = self.post(self.live, "/submit", beat=1, source="background", value=100)
        microphone = self.post(self.live, "/submit", beat=1, source=self.bindings["B"], value=20)
        self.assertFalse(microphone["ready"])
        return {"background": background["origin"], "microphone": microphone["origin"]}


class BaselineWorkflow(Scenario):
    def test_partial_input_without_issue(self):
        self.partial()
        waiting = self.post(self.live, "/dispatch", 202, beat=1)
        self.assertEqual(waiting["status"], "waiting_sources")
        self.action("A", 1, http_status=202)
        self.get(self.live, "/public", 404, room=self.room, beat=1)
        self.post(self.live, "/submit", beat=1, source=self.bindings["A"], value=30)
        full = self.post(self.live, "/dispatch", beat=1)
        self.assertEqual(full["public"]["sound"], 100)
        self.receive(full)
        first = self.action("A", 1)
        self.assert_audio(first, [50, 20, 70])
        self.action("B", 1, "skip")
        sealed = self.seal()["record"]
        self.assertEqual(sealed["public"], [full["public"]])
        self.assertEqual(sealed["seats"], {"A": [first], "B": []})
        show("ordinary_after_late_input", before=waiting, archive=sealed)


class PreviewWorkflow(Scenario):
    def issue(self, expected=200, **changes):
        fields = {"issue_id": "early", "beat": 1, "seat": "A", **changes}
        return self.post(self.live, "/preview-issue", expected, **fields)

    def test_offline_play_and_seat_only_archive(self):
        self.post(self.live, "/submit", beat=1, source="background", value=100)
        self.issue(202)
        origins = self.partial()
        issued = self.issue()
        self.issue(409, issue_id="second")
        self.assertEqual(issued["status"], "issued")
        self.assertEqual(issued["frame"]["microphones"], {"B": {"value": 20, "origin": origins["microphone"]}})
        self.post(self.monitor, "/receive", 409, room="foreign", beat=1, frame=issued["frame"])
        self.post(self.monitor, "/receive", 409, beat=2, frame=issued["frame"])
        self.receive(issued)
        self.action("B", 1, http_status=202)
        self.get(self.live, "/public", 404, room=self.room, beat=1)
        self.post(self.live, "/dispatch", 202, beat=1)
        self.receipt("A", "A-1", 404)
        self.live.stop()
        fields = {"room": self.room, **self.action_fields("A", 1)}
        self.monitor.discard_reply("/play", fields)
        first = self.wait_for_receipt("A", "A-1")
        self.assert_audio(first, [50, 20, 70])
        self.assertEqual(first["issue_id"], issued["issue_id"])
        self.assertEqual(first["origins"], origins)
        self.monitor.stop()
        self.start_monitor()
        self.assertEqual(self.action("A", 1), first)
        self.action("A", 1, "skip", http_status=409)
        sealed = self.seal()
        self.assertEqual(sealed["record"]["public"], [])
        self.assertEqual(sealed["record"]["seats"], {"A": [first], "B": []})
        self.archive.stop()
        self.start_archive()
        self.assertEqual(self.review("A")["items"], [first])
        self.assertEqual(self.seal(), sealed)
        self.start_live()
        self.assertEqual(self.issue(), issued)
        self.issue(409, beat=2)
        show("offline_partial_play", receipt=first, archive=sealed["record"])

    def test_complete_material_and_listening_history(self):
        self.partial()
        issued = self.issue()
        self.receive(issued)
        first = self.action("A", 1)
        self.receive(self.send(1, a=30, b=20))
        self.assertEqual(self.issue(), issued)
        self.assertEqual(self.action("A", 1), first)
        self.action("A", 1, request_id="repeat", http_status=409)
        self.assert_audio(self.action("B", 1), [50, 30, 80])
        self.receive(self.send(2))
        next_play = self.action("A", 2)
        self.assert_audio(next_play, [50, 0, 50])
        self.assertEqual(next_play["play_seq"], 2)
        self.action("B", 2, "skip")
        record = self.seal()["record"]
        self.assertEqual([item["sound"] for item in record["public"]], [100, 50])
        self.assertEqual(record["seats"]["A"], [first, next_play])
        show("full_after_preview", archive=record)

    def test_issued_but_unsettled_at_close(self):
        first_codes = []
        for action, installed in (("play", False), ("skip", True)):
            with self.subTest(action=action):
                self.create_room(f"pending-{action}")
                self.opened()
                self.partial()
                issued = self.issue()
                if installed:
                    self.receive(issued)
                seal_id = f"close-{action}"
                code, start = self.archive.call("POST", "/seal", {"room": self.room, "seal_id": seal_id})
                self.assertIn(code, (200, 202), start)
                first_codes.append(code)
                if code == 200:
                    status, reply = self.monitor.call("POST", "/receive", {"room": self.room, "frame": issued["frame"]})
                    self.assertIn(status, (200, 409), reply)
                    self.action("A", 1, action, http_status=409)
                    expected = []
                else:
                    self.assertEqual(start["status"], "pending")
                    self.assertTrue(start["missing"])
                    self.assertTrue(all(item.get("seat") == "A" and item.get("beat") == 1
                                        for item in start["missing"]))
                    self.review("A", seal_id, 404)
                    if not installed:
                        self.receive(issued)
                    result = self.action("A", 1, action)
                    self.assertEqual(self.action("A", 1, action), result)
                    if action == "play":
                        self.assert_audio(result, [50, 20, 70])
                    expected = [result] if action == "play" else []
                final = self.seal(seal_id)
                record = final["record"]
                self.assertEqual(record["public"], [])
                self.assertEqual(record["seats"], {"A": expected, "B": []})
                self.action("A", 1, request_id="fresh", http_status=409)
                if code == 200:
                    self.assertEqual(final, start)
                show("unfinished_at_seal", action=action, installed=installed, first=start, archive=record)
        self.assertEqual(len(set(first_codes)), 1)


def main():
    parser = argparse.ArgumentParser(description="Run or exercise the lecture services")
    parser.add_argument("mode", choices=("start", "baseline", "feature"))
    parser.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--directory", type=Path, default=Path(".lecture-runtime"))
    args = parser.parse_args()
    if args.mode == "start":
        serve(args.directory, args.port)
        return 0
    case = BaselineWorkflow if args.mode == "baseline" else PreviewWorkflow
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(case)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
