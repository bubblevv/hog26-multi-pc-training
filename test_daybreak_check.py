"""Offline fixtures for the v1 wire format of the f92ccbe prebuilt probe."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

import daybreak_check as check


TEMPLATE = {"battle": {"location": 15000199, "arena": 54000001}, "rndSeed": 1, "endTick": 7200}


def frame(tick, generation, cursor, plays, final=False):
    return {
        "ok": True, "schema": "cr-minimal.v1", "generation": generation, "tick": tick,
        "players": [{"owner": i, "elixir": 50000, "hand": [[0, card, 3, 12]], "cycle": []}
                    for i, card in enumerate([26000001, 28000001])],
        "entities": [[5000001, 0, -1, 3500, 6500, 1512, 1512]],
        "next": cursor, "plays": plays, "finalized": final,
        "result": 1 if final else None, "crowns": [0, 3] if final else [0, 0],
    }


class Probe:
    """A short game with events numbered continuously across resets."""
    def __init__(self, generation=1, start=1):
        self.config = None
        self.responses = {
            "configure": dict(ok=True, generation=generation, configured=True, tick=0),
            "step 90": dict(ok=True, generation=generation, tick=90, advanced=90),
            "minimal": frame(90, generation, start, []),
            f"minimal-transition {generation} {start} 20 1 0 0 3500 13000":
                frame(110, generation, start + 1, [[start, 91, 0, 26000001, 3]]),
            f"minimal-transition {generation} {start+1} 20 2 0 0 3500 13000 1 0 14500 6500":
                frame(117, generation, start + 3, [[start + 1, 111, 0, 26000001, 3],
                                                  [start + 2, 111, 1, 28000001, 3]], True),
            "status": dict(ok=True, ended=True, finalized=True, terminalReadable=True,
                           tick=117, winner=1, crownsRaw=[0, 3]),
        }

    def request(self, command):
        if command.startswith("configure "):
            self.config = json.loads(command.split(" ", 1)[1])
            command = "configure"
        if command.startswith("minimal "):
            command = "minimal"
        return self.responses.pop(command)


class MatchTests(unittest.TestCase):
    def test_check_reports_verified_plays_and_detects_intermediate_divergence(self):
        for change in (False, True):
            first, second = Probe(), Probe(2, 4)
            if change:
                second.responses["minimal"]["players"][1]["elixir"] = 40000
            engine = Mock()
            engine.request.side_effect = lambda command: (first if first.responses else second).request(command)
            with TemporaryDirectory() as tmp:
                path = Path(tmp) / "trace.json"
                if change:
                    with self.assertRaisesRegex(RuntimeError, "diverged"):
                        check.verify(engine, TEMPLATE, path)
                    self.assertFalse(path.exists())
                    continue
                report = check.verify(engine, TEMPLATE, path)
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), report["trace_sha256"])
                self.assertEqual(json.loads(path.read_bytes())[-1]["tick"], 117)
                self.assertEqual(report["plays_per_seat"], [2, 1])
                self.assertEqual(report["frames"], 3)
                self.assertEqual(report["first_play_tick"], 91)
                self.assertEqual(report["final_tick"], 117)

    def test_v1_full_match_preserves_entities_and_only_changes_local_config(self):
        probe = Probe()
        trace = check.play(probe, TEMPLATE)
        self.assertEqual(probe.config["battle"], {"location": 15000002, "arena": 54000001})
        self.assertEqual(probe.config["rndSeed"], 41)
        self.assertEqual(TEMPLATE["battle"]["location"], 15000199)
        self.assertEqual([s["tick"] for s in trace], [90, 110, 117])
        self.assertEqual(trace[0]["entities"][0], [5000001, 0, -1, 3500, 6500, 1512, 1512])
        self.assertEqual(trace[-1]["crowns"], [0, 3])

    def test_replay_ignores_only_generation_and_event_origin(self):
        first = check.play(Probe(), TEMPLATE)
        self.assertEqual(first, check.play(Probe(2, 29), TEMPLATE))
        different = Probe(3, 57)
        different.responses["minimal"]["entities"][0][5] -= 1
        self.assertNotEqual(first, check.play(different, TEMPLATE))

    def test_no_steps_after_configuration_rejected(self):
        probe = Probe()
        probe.responses["configure"] = {"ok": False, "error": "rejected"}
        with self.assertRaisesRegex(RuntimeError, "rejected"):
            check.play(probe, TEMPLATE)
        self.assertIn("step 90", probe.responses)

    def test_refuses_bad_frame_or_unverified_result(self):
        for command, changes in [
            ("minimal", {"schema": "cr-minimal.v3"}),
            ("minimal", {"entities": [[5000001, 0]]}),
            ("minimal", {"generation": 2}),
            ("minimal-transition 1 1 20 1 0 0 3500 13000", {"tick": 90}),
            ("minimal-transition 1 1 20 1 0 0 3500 13000", {"plays": []}),
            ("minimal-transition 1 1 20 1 0 0 3500 13000", {"plays": [[1, 92, 0, 26000001, 3]]}),
            ("status", {"winner": 0}), ("status", {"crownsRaw": [1, 3]}),
        ]:
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                probe = Probe()
                probe.responses[command].update(changes)
                check.play(probe, TEMPLATE)


class Device:
    """Model just the ADB resources acquired and released by the checker."""
    def __init__(self):
        self.rules = set()
        self.port = None
        self.running = False
        self.starts = 0
        self.fail_ipv6 = False
        self.shared = False
        self.probe = check.PROBE

    def __call__(self, *args):
        if args == ("forward", "tcp:0", "tcp:26789"):
            self.port = "tcp:5777"
            return "5777"
        if args == ("forward", "--remove", self.port):
            self.port = None
            return ""
        op, command = args
        assert op == "shell"
        if command.startswith("pm list packages"):
            if self.shared and "--uid 10049" in command:
                return "package:nullsroyale.rel.free uid:10049\npackage:other.app uid:10049"
            return "package:nullsroyale.rel.free uid:10049"
        if command.startswith("pm path"):
            return "package:/data/app/test/base.apk"
        if command.startswith("sha256sum "):
            return f"{check.LIBG}  libg.so\n{self.probe}  libcrprobe.so"
        if command.startswith("pidof "):
            return "4567" if self.running else ""
        if command.startswith("am start "):
            assert self.rules == {"-4", "-6"} and self.port
            self.starts += 1
            self.running = True
            return "Starting: Intent"
        if command.startswith("am force-stop "):
            assert self.rules == {"-4", "-6"}
            self.running = False
            return ""
        if command.startswith("su -c 'ip "):
            family = command.split()[3]
            rule = "uidrange 10049-10049 unreachable"
            if "rule show" in command:
                return "9827: from all " + rule if family in self.rules else ""
            if "rule add" in command and rule in command:
                self.rules.add(family)
                return ""
            if "rule del" in command and rule in command:
                self.rules.remove(family)
                return ""
            if "route get" in command and "uid 10049" in command:
                if self.fail_ipv6 and family == "-6":
                    return "dev wlan0"
                return "RTNETLINK answers: Network is unreachable"
        raise AssertionError(args)


class DeviceTests(unittest.TestCase):
    def test_cleanup_on_protocol_failure(self):
        device = Device()
        with self.assertRaisesRegex(RuntimeError, "stream closed"):
            with check.offline_port(device) as port:
                self.assertEqual(port, 5777)
                raise RuntimeError("stream closed")
        self.assertEqual(device.starts, 1)
        self.assertFalse(device.running or device.rules or device.port)

    def test_fail_closed_does_not_touch_existing_sessions_or_rules(self):
        for condition in ["running", "rules", "probe", "fail_ipv6", "shared"]:
            device = Device()
            setattr(device, condition, {"rules": {"-6"}, "probe": "bad"}.get(condition, True))
            with self.subTest(condition=condition):
                with self.assertRaises(RuntimeError):
                    with check.offline_port(device):
                        self.fail("should not have started the game")
                self.assertEqual(device.starts, 0)
                self.assertEqual(device.running, condition == "running")
                self.assertEqual(device.rules, {"-6"} if condition == "rules" else set())
                self.assertIsNone(device.port)

    def test_wait_retries_only_status_and_rejects_a_busy_lane(self):
        engine = Mock()
        engine.request.side_effect = [ConnectionError("booting"),
                                      dict(ok=True, contentReady=True, mode="headless", matchReady=True)]
        with self.assertRaisesRegex(RuntimeError, "busy"):
            check.wait_ready(engine)
        self.assertEqual([c.args for c in engine.request.call_args_list], [("status",), ("status",)])
