"""Compile against the isolated, healing-corrected headers, with no network I/O."""
import os
from pathlib import Path
import subprocess
import tempfile

import build_holdout
from build_dec import ROOT, digest

BUILD = ROOT / ".lib" / "coach"
EXE = BUILD / ("coach.exe" if os.name == "nt" else "coach")
STAMP = BUILD / "coach.sha256"
HEADERS = build_holdout.BUILD / "include"


def fingerprint():
    return digest(Path(__file__), ROOT/"coach_engine.cpp", ROOT/"dec_cpu.cpp",
                  ROOT/"hog_cpu.cpp", *sorted(HEADERS.rglob("*.h")))


def verify():
    if not EXE.is_file() or not STAMP.is_file() or STAMP.read_text("ascii") != fingerprint()+" "+digest(EXE):
        raise RuntimeError("Run python build_coach.py first")


def build():
    if "if (!entity->isBuilding()) entity->hp += amount;" not in (HEADERS/"entities/CombatEntity.h").read_text("utf8"):
        raise RuntimeError("Need the corrected engine headers from build_holdout.py")
    source = (ROOT/"dec_cpu.cpp").read_text("utf8")
    entry = "\nint main() {"
    if source.count(entry) != 1:
        raise ValueError("Unexpected December worker")
    BUILD.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=BUILD) as temp:
        here = Path(temp)
        (here/"policy.inc").write_text(source.split(entry)[0], encoding="utf8")
        inc = [ROOT, HEADERS/"core", HEADERS/"entities", here]
        if os.name == "nt":
            find = Path(os.environ["ProgramFiles(x86)"])/"Microsoft Visual Studio/Installer/vswhere.exe"
            vs = subprocess.check_output([find, "-latest", "-products", "*", "-requires",
                "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"], text=True).strip()
            tool = Path(vs)/"VC/Auxiliary/Build/vcvars64.bat"
            flags = " ".join(f'/I"{p}"' for p in inc)
            command = (f'call "{tool}" >nul && cl /nologo /EHsc /std:c++17 /O2 /DNDEBUG /utf-8 '
                       f'{flags} "{ROOT / "coach_engine.cpp"}" /Fe:coach.exe')
            subprocess.run(command, cwd=here, check=True, shell=True)
        else:
            subprocess.run(["c++", "-std=c++17", "-O3", "-DNDEBUG", *["-I"+str(i) for i in inc],
                            str(ROOT/"coach_engine.cpp"), "-o", EXE.name], cwd=here, check=True)
        (here/EXE.name).replace(EXE)
    STAMP.write_text(fingerprint()+" "+digest(EXE), encoding="ascii")
    verify()


if __name__ == "__main__":
    build()
