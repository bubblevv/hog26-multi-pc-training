"""Prepare only the historical Daybreak Python client. Never change an Android app."""
import argparse
from contextlib import closing
import hashlib
import importlib
from pathlib import Path
import shutil
import subprocess
import sys

from setup_arena import fetch


COMMIT = "f92ccbecd6a1c9ad1fa3abaca54a51110607b6df"
LIB = Path(__file__).resolve().parent / ".lib"
PACKAGE = "daybreak_" + COMMIT[:7]
FILES = {
    "__init__.py": "8f08539a75c49476e788ec88492bd739beb8497cf11ab82229a3c3f13db35b63",
    "batch.py": "0e9c6222ce9ad28a35758ffe256040ae9ebf655f72450c8adf106da0f90ad2bc",
    "engine.py": "6e3db46a1771fae5c5794e80cdf78e7cb52830e272854fe20b686e7ad70d93e2",
    "observation.py": "2e7da0315606b26b9d4bafcf36e37f20d3252f11d0dc77e5d75f777559553ede",
    "protocol.py": "19b6c833afb7dce5f0954d0a0a281da4c78ccdefdc0d209cf74d421da1a798f2",
    "standard_match.json": "3b3c8c53e68127fae52a1997ce8a7270bd25eb9ff05b24cd6709122820e844ad",
    "benchmark.py": "f84f267d718741e4d170a30927d262682fa51172d3cac1a6b6bd4536756de672",
}


def source(name):
    repo = LIB / "ref-daybreak"
    if (repo / ".git").is_dir() and shutil.which("git"):
        result = subprocess.run(["git", "-C", str(repo), "show", f"{COMMIT}:{name}"],
                                capture_output=True, timeout=30)
        if not result.returncode:
            return result.stdout
    return fetch(f"https://raw.githubusercontent.com/Jason-XII/daybreak-cr/{COMMIT}/{name}")


def prepare():
    package = LIB / PACKAGE
    package.mkdir(exist_ok=True, parents=True)
    for name, expected in FILES.items():
        path = package / name
        data = path.read_bytes() if path.exists() else source(name)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Daybreak 文件校验失败，未覆盖现有文件 {path}")
        if not path.exists():
            tmp = path.with_suffix(".partial")
            tmp.write_bytes(data)
            tmp.replace(path)
    sys.path.insert(0, str(LIB))
    try:
        return importlib.import_module(PACKAGE)
    finally:
        sys.path.pop(0)


def status(client, port):
    if not 1 <= port <= 65535:
        raise ValueError("Invalid port")
    # Only request status. Do not reset, occupy a lane or end another session.
    with closing(client.Engine(port=port, timeout=3)) as engine:
        reply = engine.request("status")
    if not isinstance(reply, dict) or reply.get("ok") is False or reply.get("contentReady") is not True:
        raise RuntimeError("未确认战斗内容就绪。")
    return reply.get("mode", "unknown")


def main():
    parser = argparse.ArgumentParser(description="准备视频版本的 Daybreak Python 客户端")
    parser.add_argument("--status", action="store_true", help="只读检查本机已运行的战斗服务")
    parser.add_argument("--port", type=int, default=26789)
    args = parser.parse_args()
    try:
        client = prepare()
        print(f"Daybreak {COMMIT[:7]} Python client verified: {client.__file__}", flush=True)
    except (ValueError, OSError, ImportError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    if args.status:
        try:
            mode = status(client, args.port)
        except (OSError, RuntimeError, ValueError) as error:
            parser.exit(1, f"Daybreak 战斗服务未就绪 (127.0.0.1:{args.port}) {error}\n")
        print(f"Daybreak contentReady=true mode={mode}")


if __name__ == "__main__":
    main()
