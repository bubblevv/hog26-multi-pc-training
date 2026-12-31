"""Atomic, non-pickle checkpoints. The latest archive owns all resume state."""
import hashlib
import io
import json
from pathlib import Path
import re

import numpy as np

import arena
from .build import HERE, digest
from .env import MOVES
from .features import INPUTS
from .learning import WIDTH

OUT = arena.ROOT / "output" / "hog_engine"
SHAPES = dict(w=(INPUTS, WIDTH), b=(WIDTH,), u=(WIDTH, MOVES), c=(MOVES,))


def folder(root, run):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", run):
        raise ValueError("Invalid run name")
    return Path(root) / run


def version(rules="classic"):
    # This covers action semantics, feature order, simulator and update rules.
    extra = []
    if rules == "android":
        extra = [HERE / n for n in ("android_worker.cpp", "android.py", "android_train.py")]
    if rules == "december":
        from dec_eval import BEST
        extra = [HERE / "december.cpp", arena.ROOT / "dec_cpu.cpp", arena.ROOT / "coach.py",
                 arena.ROOT / "dec_arena.py", arena.ROOT / "build_dec.py", arena.ROOT / "build_holdout.py",
                 BEST, *(BEST.parent / n for n in ("international.json", "catalog.json",
                                                  "teacher_model.json", "teacher_prior.json"))]
    return digest(arena.ROOT / "hog_cpu.cpp", HERE / "batch.cpp", *sorted(HERE.glob("*.h")), *extra,
                  *(HERE / n for n in ("env.py", "features.py", "learning.py", "replays.py",
                                       "rollout.py", "train.py")),
                  arena.ROOT / "deck.json", arena.ROOT / "prepare.py", arena.ROOT / "teacher.py")


def clone(model):
    return {k: v.copy() for k, v in model.items()}


def validate(name, model):
    shapes = SHAPES.copy()
    if name in ("critic", "opt_critic"):
        shapes.update(u=(WIDTH, 1), c=(1,))
    if name.startswith("opt_"):
        shapes = {prefix+k: v for k, v in shapes.items() for prefix in ("m", "v")}
    if model.keys() != shapes.keys():
        raise ValueError(f"Invalid parameter set for {name}")
    for key, p in model.items():
        if p.shape != shapes[key] or p.dtype != np.float32 or not np.isfinite(p).all():
            raise ValueError(f"Invalid tensor {name}.{key}")


def write(path, meta, models):
    arrays = {}
    for name, model in models.items():
        validate(name, model)
        arrays.update({f"{name}.{k}": v for k, v in model.items()})
    tmp = path.with_suffix(".partial")
    with tmp.open("wb") as out:
        np.savez(out, metadata=json.dumps(meta, ensure_ascii=False, allow_nan=False), **arrays)
    tmp.replace(path)


def unpack(path):
    """Decode and validate tensors. Each engine checks its own metadata and required groups."""
    models = {}
    with np.load(path, allow_pickle=False) as src:
        meta = json.loads(src["metadata"].item())
        for name in src.files:
            if name != "metadata":
                group, key = name.split(".")
                models.setdefault(group, {})[key] = src[name]
    for group, model in models.items():
        validate(group, model)
    return meta, models


def read(path):
    meta, models = unpack(path)
    rules = meta.get("config", {}).get("rules", "classic")
    if rules not in ("classic", "december", "android") or meta.get("version") != version(rules):
        raise ValueError("模型与当前训练引擎版本不一致。")
    if rules == "android":
        worker = meta["config"].get("worker")
        if (not isinstance(worker, dict) or worker.get("abi") not in ("x86_64", "arm64-v8a")
                or not re.fullmatch("[0-9a-f]{64}", str(worker.get("sha256")))):
            raise ValueError("缺少有效的 Android 程序标识。")
    if rules != "december":
        arena.serial(meta["guide"])
    elif meta["guide"] is not None:
        raise ValueError("Expected the frozen December guide")
    required = {"actor"}
    if "step" in meta:
        required.update(("critic", "opt_actor", "opt_critic", *meta["pool"]))
        if meta["phase"] == "ppo":
            required.update(("champion", "initial"))
        elif meta["il_epochs_done"]:
            required.add("il_best")
    if not required.issubset(models):
        raise ValueError("Incomplete model archive")
    return meta, models


def _policy(path):
    meta, models = read(path)
    if meta["phase"] != "ppo":
        raise ValueError("模仿学习尚未结束。")
    return meta, models["actor"]


def candidates(folder):
    """Read and identify the exact two exports used for a validation decision."""
    hashes, models = {}, {}
    for name in ("initial", "best"):
        data = (folder / f"{name}.npz").read_bytes()
        hashes[name] = hashlib.sha256(data).hexdigest()
        models[name] = _policy(io.BytesIO(data))
    if any(models["initial"][0][k] != models["best"][0][k]
           for k in ("config", "guide", "il")):
        raise ValueError("Initial policy does not match the run")
    return hashes, models


def confirmed(folder):
    """Resolve one frozen selection and both candidates from the same bytes."""
    path = folder / "selection.json"
    if not path.is_file():
        raise ValueError("请先运行 python -m hog_engine select 复核候选策略。")
    decision = json.loads(path.read_text("utf8"))
    hashes, models = candidates(folder)
    if (not isinstance(decision, dict) or decision.get("split") != "validation"
            or decision.get("hashes") != hashes
            or decision.get("best_update") != models["best"][0]["update"]
            or decision.get("rules") != models["best"][0]["config"]["rules"]
            or decision.get("selected") not in ("guide", "initial", "best")):
        raise ValueError("选模记录失效或候选策略已变化。请重新运行 select。")
    models["guide"] = (models["initial"][0], None)
    return decision, models


def policy(folder, which):
    if which in ("initial", "latest", "best"):
        return _policy(folder / f"{which}.npz")
    if which != "selected":
        raise ValueError("Unknown checkpoint")
    decision, models = confirmed(folder)
    name = decision["selected"]
    meta, actor = models[name]
    return dict(meta, source=name), actor


def export(folder, meta, models):
    for name, key, update in (("initial", "initial", 0), ("best", "champion", meta["best"])):
        info = {k: meta[k] for k in ("version", "guide", "config", "phase")}
        info.update(update=update, il=meta.get("il"))
        write(folder / f"{name}.npz", info, {"actor": models[key]})
