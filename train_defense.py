"""Run the offline four-card defense curriculum with parallel workers.

The simulator is deterministic.  This command records the no-play baseline,
the planner's best legal response, and a traced replay audit for every drill.
It does not connect to a game client or modify the frozen policy weights.
"""

import argparse
import json
import os
import sys
import time
from dataclasses import asdict
from pathlib import Path

import defense


def _json_task(task):
    row = asdict(task)
    row["wave"] = [list(x) for x in row["wave"]]
    row["order"] = list(row["order"])
    return row


def _run(lab, task, width):
    policy_baseline = lab.run(task, "base")
    # This is deliberately separate from the frozen policy baseline.  A
    # threat that the princess tower handles by itself must not be credited to
    # the planner as a successful defense.
    idle = lab.run(task, "manual", ())
    best = lab.run(task, "search", width=width)
    replay = lab.run(task, "manual", best["plan"], trace=True)
    defense.audit(task, replay)
    if replay["damage"] != best["damage"]:
        raise RuntimeError(f"search replay mismatch for {task.tag}")
    return {
        "task": _json_task(task),
        "policy_baseline": policy_baseline,
        "idle": idle,
        "best": best,
        "damage_reduction": idle["damage"] - best["damage"],
        "policy_delta": policy_baseline["damage"] - best["damage"],
        "solved": best["damage"] == 0,
        "replay_end": replay["end"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path,
                        default=defense.OUT / "training.json")
    parser.add_argument("--width", type=int, default=5,
                        help="planner beam width, from 1 to 18")
    parser.add_argument("--blind", action="store_true",
                        help="also run all 70 four-card openings for each core threat")
    parser.add_argument("--replicates", type=int, default=1,
                        help="number of randomized blind-test sets per core threat")
    parser.add_argument("--workers", type=int, default=16,
                        help="parallel local simulator processes")
    parser.add_argument("--chunk", type=int, default=256,
                        help="tasks submitted per progress batch")
    args = parser.parse_args(argv)
    if not 1 <= args.width <= 18:
        parser.error("--width must be between 1 and 18")
    if args.replicates < 1:
        parser.error("--replicates must be positive")
    if not 1 <= args.workers <= 20:
        parser.error("--workers must be between 1 and 20")
    if not 1 <= args.chunk:
        parser.error("--chunk must be positive")

    tasks = list(defense.syllabus())
    if args.blind:
        for replicate in range(args.replicates):
            for cid in defense.CORE:
                tasks.extend(defense.exam(cid, replicate=replicate))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    rows = []
    failures = []
    print(f"training tasks={len(tasks)} workers={args.workers} width={args.width} "
          f"blind={args.blind} replicates={args.replicates}",
          flush=True)
    def safe_run(lab, task):
        try:
            return _run(lab, task, args.width), None
        except Exception as exc:
            return None, {"tag": task.tag, "error": repr(exc)}

    with defense.Lab(args.workers) as lab:
        for offset in range(0, len(tasks), args.chunk):
            batch = tasks[offset:offset + args.chunk]
            for row, failure in lab.map(lambda task: safe_run(lab, task), batch):
                if row is not None:
                    rows.append(row)
                if failure is not None:
                    failures.append(failure)
                    print(f"FAIL {offset + len(rows) + len(failures)}/{len(tasks)} "
                          f"{failure['tag']}: {failure['error']}", flush=True)
            index = offset + len(batch)
            solved = sum(r["solved"] for r in rows)
            reduced = sum(r["damage_reduction"] > 0 for r in rows)
            elapsed = time.time() - started
            print(f"{index}/{len(tasks)} solved={solved} improved={reduced} "
                  f"elapsed={elapsed:.1f}s", flush=True)

    payload = {
        "version": 1,
        "source": "offline defense simulator",
        "workers": args.workers,
        "width": args.width,
        "blind": args.blind,
        "replicates": args.replicates,
        "tasks": len(tasks),
        "completed": len(rows),
        "failures": failures,
        "elapsed_seconds": round(time.time() - started, 3),
        "summary": {
            "solved": sum(r["solved"] for r in rows),
            "improved": sum(r["damage_reduction"] > 0 for r in rows),
            "idle_damage": sum(r["idle"]["damage"] for r in rows),
            "policy_baseline_damage": sum(r["policy_baseline"]["damage"] for r in rows),
            "best_damage": sum(r["best"]["damage"] for r in rows),
            "best_spent": sum(r["best"]["spent"] for r in rows),
        },
        "results": rows,
    }
    temp = args.out.with_suffix(args.out.suffix + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                    encoding="utf8")
    os.replace(temp, args.out)
    print(json.dumps({k: payload[k] for k in
                      ("workers", "width", "blind", "tasks", "completed",
                       "failures", "elapsed_seconds", "summary")},
                     ensure_ascii=False), flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
