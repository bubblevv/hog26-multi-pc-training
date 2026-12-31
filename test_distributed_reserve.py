"""Protocol tests with tiny synthetic receipts. No game client or model required."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest

import distributed_reserve as d


class ReserveTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.enterContext(redirect_stdout(io.StringIO()))

    def populate(self, shards, smoke=True):
        folder = self.root / str(shards)
        d.init(folder, shards, smoke)
        manifest = d.load(folder)
        token = d.digest(manifest)
        for shard, group in enumerate(manifest['groups']):
            for n in group:
                task = d.reserve.TASKS[n]
                rows = [[n, 0] * 4 for _ in d.reserve.pool(*task[2:])]
                d.data.write(d.part(folder, shard, n),
                             dict(id=token, task=task, rows=rows,
                                  checksum=d.digest([token, task, rows])))
        return folder

    def test_schedule_exactly_once(self):
        for shards in (1, 2, 7, 96):
            groups = d.plan(shards, False, '0'*32)['groups']
            self.assertEqual(len(groups), shards)
            self.assertTrue(all(groups))
            self.assertEqual(sorted(sum(groups, [])), list(range(96)))
        for count in (0, -1, 97):
            with self.assertRaises(ValueError):
                d.plan(count, False, '0'*32)

    def test_resume_and_smoke_never_publish_full_policy(self):
        models = []
        for count in (1, 3):
            folder = self.populate(count)
            d.worker(folder, 0, 1)
            self.assertEqual(d.collect(folder, True), [])
            d.collect(folder, True)
            self.assertFalse((folder / 'policy.json').exists())
            models.append(d.data.read(folder / 'smoke.json')['model'])
        self.assertEqual(models[0], models[1])
        self.assertEqual(len(models[0]), 4)

    def test_full_policy_is_complete_and_cost_limited(self):
        folder = self.populate(5, False)
        d.collect(folder, True)
        model = d.data.read(folder / 'policy.json', d.policy_id())['model']
        self.assertEqual(set(model), {d.reserve.key(*t) for t in d.reserve.TASKS})
        for candidates in model.values():
            self.assertTrue(candidates)
            self.assertEqual(candidates, sorted(candidates))
            costs = [s[3] for s, p in candidates]
            self.assertLessEqual(max(map(costs.count, set(costs))), 12)

    def test_missing_corrupt_and_foreign_parts_fail_closed(self):
        folder = self.populate(2)
        n = d.load(folder)['groups'][0][0]
        path = d.part(folder, 0, n)
        doc = d.data.read(path)
        path.unlink()
        self.assertEqual(d.collect(folder), [n])
        with self.assertRaises(ValueError):
            d.collect(folder, True)
        for change in (dict(id='other-run'), dict(task=[9]*4), dict(checksum='wrong')):
            d.data.write(path, {**doc, **change})
            with self.assertRaises(ValueError):
                d.collect(folder, True)
            with self.assertRaises(ValueError):
                d.worker(folder, 0, 1)
        self.assertFalse((folder / 'smoke.json').exists())

    def test_refuse_overwrite_wrong_worker_and_changed_manifest(self):
        folder = self.populate(2)
        with self.assertRaises(ValueError):
            d.init(folder, 2)
        with self.assertRaises(ValueError):
            d.worker(folder, 2, 1)
        plan = d.load(folder)
        plan['groups'][0].append(plan['groups'][1][0])
        d.data.write(folder / 'manifest.json', plan)
        with self.assertRaises(ValueError):
            d.load(folder)


if __name__ == '__main__':
    unittest.main()
