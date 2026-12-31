"""Fetch only the MIT-licensed headless headers and compile the CPU policy runner."""
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.request

ROOT = Path(__file__).resolve().parent
REPO = "itzik123/ClashRoyaleAi"
COMMIT = "ec28641b59e08967dca6b9b8c86d10f2f391182e"
LIB = ROOT / ".lib" / ("arena-" + COMMIT[:12])
EXE = LIB / ("hog_cpu.exe" if os.name == "nt" else "hog_cpu")


def fetch(url):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(
                    url, headers={"User-Agent": "offline-hog26/1.0"}), timeout=20) as response:
                return response.read(2_000_000)
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2**attempt)


def headers():
    LIB.mkdir(parents=True, exist_ok=True)
    manifest = LIB / "headers.json"
    if not manifest.exists():
        data = json.loads(fetch(f"https://api.github.com/repos/{REPO}/git/trees/{COMMIT}?recursive=1"))
        assert not data["truncated"]
        files = {f["path"]: f["sha"] for f in data["tree"] if f["type"] == "blob"
                 and (f["path"] == "LICENSE" or f["path"].startswith(("include/core/", "include/entities/")))}
        manifest.write_text(json.dumps(files, indent=2), encoding="utf8")
    files = json.loads(manifest.read_text(encoding="utf8"))

    def verify(name):
        if not re.fullmatch(r"LICENSE|include/(core|entities)/(stats/)?[a-zA-Z0-9_]+\.h", name):
            raise ValueError(name)
        path = LIB / name
        data = path.read_bytes() if path.exists() else fetch(
            f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/{name}")
        if hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() != files[name]:
            raise ValueError(f"Bad Git blob: {name}")
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        list(pool.map(verify, files))
    print(f"Verified {len(files)} files, {REPO}@{COMMIT[:12]}", flush=True)


def build():
    if os.name == "nt":
        vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
        vs = subprocess.check_output([vswhere, "-latest", "-products", "*", "-requires",
                                     "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                                     "-property", "installationPath"], text=True).strip()
        vcvars = Path(vs) / "VC/Auxiliary/Build/vcvars64.bat"
        command = (f'call "{vcvars}" >nul && cl /nologo /EHsc /std:c++17 /O2 /DNDEBUG /utf-8 '
                   '/Iinclude/core /Iinclude/entities ../../hog_cpu.cpp /Fe:hog_cpu.exe')
        subprocess.run(command, cwd=LIB, check=True, shell=True)
    else:
        subprocess.run(["c++", "-std=c++17", "-O3", "-DNDEBUG", "-Iinclude/core",
                        "-Iinclude/entities", "../../hog_cpu.cpp", "-o", str(EXE)], cwd=LIB, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--headers-only", action="store_true")
    args = parser.parse_args()
    headers()
    if not args.headers_only:
        build()
