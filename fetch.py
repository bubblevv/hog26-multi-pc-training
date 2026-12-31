"""Helpers for the opt-in, one-shard-at-a-time replay reader."""
import hashlib
import json
from pathlib import Path
import time
import urllib.request

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "IL_Replay_1115"
REV = "90273c9116825a50c9f4bea0b643368cb77bff56"
ORIGIN = "https://huggingface.co/datasets/A1A2CV3/IL_Replay_1115"
MANIFEST_SHA = "58256d7fd2bca13e06fb33b76709550e72480fecdc8fcdc2ca546f052cb5a36f"


def download(name, sha):
    path = DATA / name
    if path.exists():
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError(f"Existing file differs from the pinned dataset: {name}")
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    for i in range(5):
        try:
            req = urllib.request.Request(f"{ORIGIN}/resolve/{REV}/{name}", headers={"User-Agent": "personal-replay-study/1"})
            with urllib.request.urlopen(req, timeout=55) as r:
                data = r.read(22_000_000)
            if hashlib.sha256(data).hexdigest() != sha:
                raise ValueError(f"Failed checksum on {name}")
            temp = path.with_suffix(".partial")
            temp.write_bytes(data)
            temp.replace(path)
            print(f"OK {name} {len(data):,}", flush=True)
            return path
        except (OSError, ValueError) as err:
            if i == 4:
                raise
            print(f"Retry {name} ({err})", flush=True)
            time.sleep(2**i)


def parts():
    raw = (DATA / "manifest.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != MANIFEST_SHA:
        raise ValueError("Unexpected dataset manifest")
    return [f for f in json.loads(raw)["files"] if f["path"].startswith("replays/part-")]
