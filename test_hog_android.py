"""Transport, isolation and transfer tests. Device integration is explicitly opt-in."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import socket
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from hog_engine import android, android_train, checkpoint as ck, env, report, train


WORKER = {"abi": "x86_64", "sha256": "a"*64}
SERIAL = os.getenv("HOG_ANDROID_SERIAL")


class TransportTests(unittest.TestCase):
    def test_binary_request_and_partial_reply(self):
        frames = np.zeros((2, 2), env.FRAME)
        frames["hp"][:] = 3584
        frames["mask"][:, :, 0] = 1
        result = np.empty_like(frames)
        client, server = socket.socketpair()
        with client, server:
            client.settimeout(2)
            server.settimeout(2)
            api = android.Stream(client)
            tasks = np.array([[26, 0, 1, 0], [10, 1, 0, 1]], "<u4")
            weights = np.zeros(56, "<f8")
            server.sendall(frames.tobytes())
            handle = api.create_batch(2, 1, tasks, weights, env.TILES, result)
            packet = struct.pack("<cII", b"R", 2, 1) + tasks.tobytes() + weights.tobytes() + env.TILES.tobytes()
            self.assertEqual(android.receive(server, len(packet)), packet)
            np.testing.assert_array_equal(result, frames)
            server.sendall(frames.tobytes()[:-1])
            server.shutdown(socket.SHUT_WR)
            actions = np.array([[0, -1], [0, 0]], "<i4")
            with self.assertRaises(ConnectionError):
                api.step_batch(handle, actions, result)
            self.assertEqual(android.receive(server, 17), b"S" + actions.tobytes())
            self.assertEqual(server.recv(1), b"")  # no automatic retry on a partial step

    def test_adb_rejection_includes_reason(self):
        client, server = socket.socketpair()
        with client, server:
            client.settimeout(2)
            server.sendall(b"FAIL0007offline")
            with self.assertRaisesRegex(ConnectionError, "offline"):
                android.service(client, "host:transport:test")
            self.assertEqual(server.recv(100), b"0013host:transport:test")

    def test_cleanup_on_bad_upload_without_execution(self):
        with patch.object(android, "adb", return_value="different") as adb, \
                patch.object(android.socket, "create_connection") as conn:
            with self.assertRaises(RuntimeError):
                with android.connect("device", Path("worker"), WORKER["sha256"]):
                    self.fail("bad worker launched")
            calls = [c.args for c in adb.call_args_list]
            self.assertEqual(calls[-1], ("device", "shell", "rm", "-f", calls[0][-1]))
            conn.return_value.__enter__.return_value.sendall.assert_not_called()

    def test_no_fallback_to_desktop_or_other_build(self):
        cfg = dict(rules="android", worker=WORKER)
        with self.assertRaisesRegex(ValueError, "serial"):
            report.environment(dict(config=cfg), 1, None)
        with self.assertRaisesRegex(ValueError, "serial"):
            report.environment(dict(config=dict(rules="classic")), 1, "device")
        with patch.object(android, "device_abi", return_value="x86_64"), \
                patch.object(android, "verified_worker", return_value=(Path("worker"), "b"*64)):
            with self.assertRaises(ValueError):
                report.environment(dict(config=cfg), 1, "device")
        self.assertEqual(report.validation_games("android", 6), report.validation_games("classic", 6))


class TransferTests(unittest.TestCase):
    def test_frozen_policy_becomes_start_without_inheriting_optimizer(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            info, models = train.initialize(train.DEFAULTS, None, None)
            train.warm_start(root, info, models)
            models["champion"]["c"][2] += 2
            info["best"] = 7
            ck.export(root, info, models)
            hashes, _ = ck.candidates(root)
            decision = dict(split="validation", rules="classic", best_update=7,
                            selected="best", hashes=hashes)
            (root / "selection.json").write_text(json.dumps(decision), "utf8")
            meta, new = android_train.initialize(train.DEFAULTS, WORKER, root, None)
            self.assertEqual(meta["config"]["transfer"]["sha256"], hashes["best"])
            self.assertEqual(meta["config"]["transfer"]["update"], 7)
            self.assertEqual(meta["step"], 0)
            self.assertTrue(all(not v.any() for v in new["opt_actor"].values()))
            for k, values in models["champion"].items():
                np.testing.assert_array_equal(values, new["actor"][k])
            with self.assertRaises(ValueError):
                android_train.initialize(dict(train.DEFAULTS, il_epochs=1), WORKER, root, None)
            decision.update(selected="guide")
            (root / "selection.json").write_text(json.dumps(decision), "utf8")
            with self.assertRaises(ValueError):
                android_train.initialize(train.DEFAULTS, WORKER, root, None)

    def test_invalid_worker_and_cross_backend_resume_are_rejected(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "latest.npz"
            info, models = train.initialize(train.DEFAULTS, None, None)
            ck.write(path, info, models)
            with self.assertRaises(ValueError):
                android_train.run(root, "device", 1, 1, True)
            meta, new = android_train.initialize(train.DEFAULTS, WORKER, None, None)
            ck.write(path, meta, new)
            with self.assertRaises(ValueError):
                train.train(root, 1, 1, True, None)
            meta["config"].pop("worker")
            ck.write(path, meta, new)
            with self.assertRaises(ValueError):
                ck.read(path)


@unittest.skipUnless(SERIAL, "Set HOG_ANDROID_SERIAL to test an explicitly selected device")
class DeviceTests(unittest.TestCase):
    def test_matches_reference_and_resets(self):
        android.check(SERIAL, 2)

    def test_replay_both_seats_frame_by_frame(self):
        tasks = [(41, seat, 0, 1) for seat in (0, 1)]
        with android.AndroidBatch(SERIAL, 2) as batch:
            initial = frames = batch.reset(tasks)
            log = []
            while not frames["done"].all():
                self.assertLess(len(log), 600)
                actions = frames["guide"].astype("i4")
                after = batch.step(actions)
                np.testing.assert_array_equal(after["plays"] - frames["plays"], actions > 0)
                log.append((actions, after))
                frames = after
            self.assertTrue((frames["plays"] > 0).all())
            np.testing.assert_array_equal(batch.reset(tasks), initial)
            for actions, expected in log:
                np.testing.assert_array_equal(batch.step(actions), expected)

    def test_interrupted_resume_matches_uninterrupted_training(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            a, b = Path(tmp) / "full", Path(tmp) / "split"
            for folder, updates in ((a, 2), (b, 1)):
                android_train.run(folder, SERIAL, 1, updates, False, pairs=2, gate_deals=1)
            with (b / "metrics.jsonl").open("ab") as out:
                out.write(b'{"incomplete"')
            android_train.run(b, SERIAL, 2, 2, True)
            left, first = ck.read(a / "latest.npz")
            right, second = ck.read(b / "latest.npz")
            for meta in left, right:
                del meta["last"]["seconds"]
            self.assertEqual(left, right)
            self.assertEqual(first.keys(), second.keys())
            for name in first:
                for key in first[name]:
                    np.testing.assert_array_equal(first[name][key], second[name][key])
            entries = (b / "metrics.jsonl").read_text("utf8").splitlines()
            self.assertEqual([json.loads(e)["update"] for e in entries], [1, 2])


if __name__ == "__main__":
    unittest.main()
