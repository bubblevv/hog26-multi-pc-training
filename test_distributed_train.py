"""Protocol-level tests for deterministic multi-machine training."""

import io
import math
import statistics
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import distributed_train as d


class DistributedProtocolTests(unittest.TestCase):
    def state(self, shards=3):
        return d._new_state("unit", d.config(491, 4, False), 2, shards)

    def test_manifest_recreates_the_single_machine_schedule(self):
        state = self.state()
        manifest = d.make_manifest(state, 1, 3, 2)
        d._check_manifest(manifest)
        self.assertEqual(manifest["total_games"], 32)
        self.assertEqual(len(manifest["candidates"]), 4)
        self.assertEqual(sum(
            sum(len(games) for _, games in d._shard_tasks(manifest, shard))
            for shard in range(3)), 32)
        self.assertEqual([len(d._shard_tasks(manifest, shard)) for shard in range(3)], [5, 5, 4])

    def test_tampered_manifest_is_rejected(self):
        manifest = d.make_manifest(self.state(), 1, 2, 2)
        manifest["candidates"][0][0] += .01
        with self.assertRaises(ValueError):
            d._check_manifest(manifest)

    def test_foreign_engine_or_out_of_range_task_is_rejected_before_play(self):
        for field in ("engine", "seat", "deck", "seed"):
            m = d.make_manifest(self.state(), 1, 3, 2)
            if field == "engine":
                m["config"]["engine"] = "foreign"
            else:
                task = list(m["schedule"][0][1][0])
                task[{"seed": 0, "seat": 1, "deck": 2}[field]] = -1
                m["schedule"][0][1][0] = task
            m["manifest_sha256"] = d._manifest_digest(m)
            with self.subTest(field=field), self.assertRaises(ValueError):
                d._check_manifest(m)

    def test_invalid_shard_count_does_not_reserve_run(self):
        with TemporaryDirectory() as directory, patch.object(d, "OUT", Path(directory)):
            for count in (0, 33):
                with self.subTest(shards=count), self.assertRaises((ValueError, SystemExit)):
                    args = d.parser().parse_args(["init", "--run", "invalid", "--shards", str(count)])
                    with redirect_stdout(io.StringIO()):
                        d.init_run(args)
                self.assertFalse((Path(directory) / "invalid").exists())

    def test_results_must_identify_the_same_run_generation_and_protocol(self):
        manifest = d.make_manifest(self.state(1), 1, 1, 2)
        result = dict(run="unit", generation=1, version=d.VERSION, shard=0, shards=1,
                      manifest_sha256=manifest["manifest_sha256"], candidates=4,
                      games_per_candidate=32, metrics=[d._metric([[0] * 22] * 32)] * 4)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "shard-000.json"
            d.atomic_write(path, result)
            self.assertEqual(d._read_shards(manifest, path.parent), [result])
            for key, value in (("generation", 2), ("run", "other"), ("version", -1)):
                d.atomic_write(path, {**result, key: value})
                with self.subTest(key=key), self.assertRaises(ValueError):
                    d._read_shards(manifest, path.parent)

    def test_two_copies_of_one_shard_do_not_make_a_generation(self):
        manifest = d.make_manifest(self.state(2), 1, 2, 2)
        one = dict(shard=0, games_per_candidate=16, metrics=[d._metric([[0] * 22] * 16)] * 4)
        with self.assertRaises(ValueError):
            d._reduce(manifest, [one, one])

    def test_negative_or_fractional_card_counts_rejected(self):
        manifest = d.make_manifest(self.state(1), 1, 1, 2)
        for invalid in (-1, 0.25, True):
            metric = d._metric([[0] * 22] * 32)
            metric["card_counts"][0] = invalid
            with self.subTest(count=invalid), self.assertRaises(ValueError):
                d._reduce(manifest, [dict(shard=0, games_per_candidate=32, metrics=[metric] * 4)])

    def test_reduction_requires_every_shard_and_candidate(self):
        manifest = d.make_manifest(self.state(), 1, 2, 2)
        shards = []
        for shard in range(2):
            games = sum(len(items) for _, items in d._shard_tasks(manifest, shard))
            shards.append({"shard": shard, "metrics": [
                {"games": games, "fitness": [(shard + index) / games] * games,
                 "card_counts": [games] * 8}
                for index in range(4)
            ], "games_per_candidate": games})
        totals = d._reduce(manifest, shards)
        self.assertEqual([item["games"] for item in totals], [32] * 4)
        self.assertEqual([item["fitness_sum"] for item in totals], [1., 3., 5., 7.])
        self.assertEqual(totals[0]["card_counts"], [32] * 8)

    def test_reduction_rejects_incomplete_shards(self):
        manifest = d.make_manifest(self.state(), 1, 2, 2)
        with self.assertRaises(ValueError):
            d._reduce(manifest, [{"shard": 0, "metrics": [], "games_per_candidate": 16}])

    def test_shard_boundaries_do_not_round_away_small_fitness_differences(self):
        rows = [[0] * 22 for _ in range(32)]
        rows[0][0], rows[1][0], rows[2][5] = 1, -1, 1
        expected = statistics.mean(map(d.arena.fitness, rows))
        for count in (1, 2, 3, 32):
            m = d.make_manifest(self.state(count), 1, count, 2)
            parts = [dict(shard=i, games_per_candidate=len(rows[i::count]),
                          metrics=[d._metric(rows[i::count])] * 4) for i in reversed(range(count))]
            with self.subTest(shards=count):
                total = d._reduce(m, parts)[0]
                self.assertEqual(total["fitness_sum"] / total["games"], expected)

    def test_non_finite_fitness_is_rejected(self):
        m = d.make_manifest(self.state(1), 1, 1, 2)
        metric = d._metric([[0] * 22] * 32)
        metric["fitness"] = [math.nan] * 32
        with self.assertRaises(ValueError):
            d._reduce(m, [dict(shard=0, games_per_candidate=32, metrics=[metric] * 4)])

    @unittest.skipUnless(d.arena.EXE.is_file(), "Build the native runner using setup_arena.py")
    def test_uneven_shards_match_single_machine_training(self):
        with TemporaryDirectory() as tmp, patch.object(d, "OUT", Path(tmp)), redirect_stdout(io.StringIO()):
            with d.arena.Arena(2) as engine:
                direct = d.arena.train(engine, Path(tmp) / "single", 2, 4, 491, False, True)
            parser = d.parser()
            d.init_run(parser.parse_args("init --run unit --population 4 --generations 2 --shards 3 --balanced".split()))
            folder = Path(tmp) / "unit"
            for g in (1, 2):
                manifest = folder / f"g{g:04d}" / "manifest.json"
                for i in (2, 0, 1):
                    d.worker(parser.parse_args(["worker", "--manifest", str(manifest),
                                                "--shard", str(i), "--workers", "2"]))
                d.merge(parser.parse_args(["merge", "--run", "unit", "--generation", str(g), "--workers", "2"]))
            latest = d.arena.load_policy(folder, "latest")
            for field in ("weights", "momentum", "train_games", "validation_games", "best", "best_generation"):
                self.assertEqual(latest[field], direct[field], field)
            self.assertEqual(d.arena.load_policy(folder)["weights"],
                             d.arena.load_policy(Path(tmp) / "single")["weights"])

    def test_atomic_json_round_trip(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "result.json"
            d.atomic_write(path, {"ok": True, "value": [1, 2, 3]})
            self.assertEqual(d.read_json(path), {"ok": True, "value": [1, 2, 3]})
            self.assertEqual(list(path.parent.glob("*.partial")), [])


class SharedDirectoryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "shared training"
        self.run_path = self.root / "demo"
        self.g1 = self.run_path / "g0001"

    def cli(self, *argv, success=True):
        result = subprocess.run([sys.executable, "-X", "utf8", d.__file__, *argv],
                                text=True, encoding="utf8", capture_output=True, timeout=60)
        if success:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
        return result.stdout + result.stderr

    def start_run(self):
        self.shared = ["--run", "demo", "--root", str(self.root)]
        self.cli("init", *self.shared, "--population", "4", "--generations", "2", "--shards", "2")

    def test_init_will_not_replace_files_in_a_partial_run(self):
        self.run_path.mkdir(parents=True)
        saved = self.run_path / "latest.json"
        saved.write_bytes(b"previous model")
        self.cli("init", "--root", str(self.root), "--run", "demo", success=False)
        self.assertEqual(saved.read_bytes(), b"previous model")

    def test_worker_will_not_replace_its_input_manifest(self):
        self.start_run()
        path = self.g1 / "manifest.json"
        original = path.read_bytes()
        error = self.cli("worker", "--manifest", str(path), "--output", str(path),
                         "--shard", "0", success=False)
        self.assertIn("--output", error)
        self.assertEqual(path.read_bytes(), original)

    def test_coordinator_checks_the_plan_before_waiting(self):
        self.start_run()
        path = self.g1 / "manifest.json"
        manifest = d.read_json(path)
        manifest["candidates"][0][0] += 1
        d.atomic_write(path, manifest)
        message = self.cli("merge", *self.shared, "--follow", "--timeout", "1", success=False)
        self.assertIn("manifest_sha256", message)

    def test_coordinator_timeout_does_not_advance_and_reports_missing_files(self):
        self.start_run()
        self.g1.joinpath("shard-999.json").write_text("{}", "utf8")
        status = self.cli("status", *self.shared)
        self.assertIn("0/2", status)
        message = self.cli("merge", *self.shared, "--follow", "--timeout", "1", success=False)
        self.assertIn("shard-000.json", message)
        self.assertIn("shard-001.json", message)
        self.assertEqual(d.read_json(self.run_path / "state.json")["generation"], 0)

    def test_plan_refuses_a_manifest_from_another_optimizer_state(self):
        self.start_run()
        path = self.run_path / "state.json"
        state = d.read_json(path)
        state["weights"][0] = 1.0
        d.atomic_write(path, state)
        self.cli("plan", *self.shared, success=False)
        self.assertEqual(d.read_json(self.g1 / "manifest.json")["center"][0], 0.0)

    @unittest.skipUnless(d.arena.EXE.is_file(), "Build the native runner using setup_arena.py")
    def test_incompatible_native_results_do_not_advance_coordinator(self):
        self.start_run()
        for shard in ("0", "1"):
            self.cli("worker", "--manifest", str(self.g1 / "manifest.json"), "--shard", shard, "--workers", "1")
        path = self.g1 / "shard-001.json"
        result = d.read_json(path)
        result["engine_sample"] = "different"
        d.atomic_write(path, result)
        self.cli("merge", *self.shared, "--generation", "1", "--workers", "2", success=False)
        self.assertEqual(d.read_json(self.run_path / "state.json")["generation"], 0)
        self.assertFalse((self.run_path / "best.json").exists())

    @unittest.skipUnless(d.arena.EXE.is_file(), "Build the native runner using setup_arena.py")
    def test_follow_resumes_missing_plan_and_preserves_completed_shards(self):
        self.start_run()
        manifest = self.g1 / "manifest.json"
        self.cli("worker", "--manifest", str(manifest), "--shard", "1", "--workers", "1")
        done = self.g1 / "shard-001.json"
        timestamp = done.stat().st_mtime_ns
        manifest.unlink()
        common = [*self.shared, "--workers", "2", "--timeout", "30"]
        with ThreadPoolExecutor(3) as pool:
            runs = [pool.submit(self.cli, "worker", *common, "--shard", str(i)) for i in range(2)]
            runs.append(pool.submit(self.cli, "merge", *common, "--follow"))
            for job in runs:
                job.result()
        self.assertEqual(timestamp, done.stat().st_mtime_ns)
        state = d.read_json(self.run_path / "state.json")
        self.assertEqual(state, d.arena.load_policy(self.run_path, "latest"))
        self.assertEqual((state["generation"], state["train_games"], state["validation_games"]),
                         (2, 256, 768))
        self.assertEqual(d.arena.load_policy(self.run_path)["generation"], state["best_generation"])
        self.assertFalse((self.run_path / "g0003").exists())
        self.cli("merge", *common, "--follow")
        self.assertEqual(state, d.read_json(self.run_path / "state.json"))
        self.cli("eval", *self.shared, "--workers", "2", "--deals", "2")
        summary = d.read_json(self.run_path / "evaluation.json")
        self.assertEqual(summary["generation"], state["best_generation"])
        self.assertEqual(summary["total"]["trained"]["games"], 24)


if __name__ == "__main__":
    unittest.main()
