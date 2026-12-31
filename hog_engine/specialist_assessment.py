"""Restartable, ordered seat pairs for independent evaluations only."""
import hashlib
import json

from . import specialist_league as league


def _line(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def _plan(path):
    with path.open("rb") as src:
        line = src.readline()
    if not line.endswith(b"\n"):
        raise ValueError(f"评测进度头不完整，请检查 {path.name}")
    return json.loads(line)


class Journal:
    """Journal complete pairs in map order. Only the parent writes under the run lock."""

    def __init__(self, folder, plan, executor):
        first = plan["first_seed"]
        self.path = folder/f"assessment-{first}.progress"
        self.executor = executor
        self.index = 0
        for path in folder.glob("assessment-*.progress"):
            previous = _plan(path)
            if path == self.path:
                if previous != plan:
                    raise ValueError("未完成评测的参数、代码或存档已变化，请核对原命令和存档")
            elif previous["first_seed"] <= plan["last_seed"] and first <= previous["last_seed"]:
                raise ValueError("与未完成的评测种子重叠，请先完成原评测或更换起始种子")
        if not self.path.exists():
            tmp = self.path.with_suffix(".starting")
            tmp.write_bytes(_line(plan))
            tmp.replace(self.path)

    def __enter__(self):
        self.fp = self.path.open("r+b")
        self.fp.readline()
        return self

    def __exit__(self, *exc):
        self.fp.close()

    def map(self, fn, tasks):
        if fn is not league.play_pair:
            raise ValueError("仅支持成对独立评测")
        jobs = list(tasks)
        start = self.index
        for spec, cfg, *_ in jobs:
            offset = self.fp.tell()
            line = self.fp.readline()
            if not line.endswith(b"\n"):
                # An interrupted final write never commits half a pair.
                self.fp.seek(offset)
                self.fp.truncate()
                break
            digest, _, payload = line.partition(b" ")
            if digest != hashlib.sha256(payload).hexdigest().encode():
                raise ValueError("评测进度校验失败")
            index, pair = json.loads(payload)
            if (index != self.index or len(pair) != 2 or any(
                    g["seat"] != seat or g["sparring"] != cfg["sparring"]
                    or any(g[k] != v for k, v in spec.items()) for seat, g in enumerate(pair))):
                raise ValueError("评测进度的对手、种子或席位不符")
            self.index += 1
            yield pair, []
        offset = self.index - start
        if offset:
            print(f"恢复 {offset}/{len(jobs)} 组换边", flush=True)
        for i, (pair, paths) in enumerate(self.executor.map(fn, jobs[offset:]), offset+1):
            payload = _line([self.index, pair])
            self.fp.write(hashlib.sha256(payload).hexdigest().encode() + b" " + payload)
            self.fp.flush()
            self.index += 1
            if i % 100 == 0 or i == len(jobs):
                print(f"本批 {i}/{len(jobs)} 组换边，累计 {2*self.index} 局", flush=True)
            yield pair, paths

    def finish(self, out, report):
        if self.fp.read(1):
            raise ValueError("评测进度含多余对局")
        tmp = out.with_suffix(".partial")
        tmp.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2), "utf8")
        tmp.replace(out)
        self.fp.close()
        self.path.unlink()
