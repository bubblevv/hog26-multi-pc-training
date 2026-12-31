"""Build the read-only December observer without touching frozen training files."""
import os
from pathlib import Path
import subprocess
import tempfile

from build_dec import BUILD, ROOT, digest, fingerprint

EXE = BUILD / ("dec_observer.exe" if os.name == "nt" else "dec_observer")
STAMP = BUILD / "dec_observer.sha256"


def _stamp():
    files = sorted((BUILD / "include").rglob("*.h"))
    return " ".join((fingerprint(), digest(ROOT / "dec_observer.cpp", Path(__file__), *files),
                     digest(EXE)))


def verify():
    if not EXE.is_file() or not STAMP.is_file() or STAMP.read_text("ascii") != _stamp():
        raise RuntimeError("Run python build_observer.py to build the December observer")


def build():
    if not (BUILD / "include/core/GameManager.h").is_file():
        raise RuntimeError("Build the December worker with python build_dec.py first")
    # dec_cpu.cpp itself defines and undefines 'main' around hog_cpu.cpp.
    # Extract the policy before its batch entry point, leaving both files intact.
    source = (ROOT / "dec_cpu.cpp").read_text("utf8")
    entry = "\nint main() {"
    if source.count(entry) != 1:
        raise RuntimeError("Unexpected December worker entry point")
    policy = source.split(entry)[0]
    with tempfile.TemporaryDirectory(dir=BUILD) as temp:
        folder = Path(temp)
        (folder / "december_policy.inc").write_text(policy, encoding="utf8")
        if os.name == "nt":
            vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
            vs = subprocess.check_output([vswhere, "-latest", "-products", "*", "-requires",
                "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"],
                text=True).strip()
            vcvars = Path(vs) / "VC/Auxiliary/Build/vcvars64.bat"
            command = (f'call "{vcvars}" >nul && cl /nologo /EHsc /std:c++17 /O2 /DNDEBUG /utf-8 '
                       '/I../../.. /I../include/core /I../include/entities /I. '
                       '../../../dec_observer.cpp /Fe:dec_observer.exe')
            subprocess.run(command, cwd=folder, check=True, shell=True)
        else:
            subprocess.run(["c++", "-std=c++17", "-O3", "-DNDEBUG", "-I../../..",
                            "-I../include/core", "-I../include/entities", "-I.",
                            "../../../dec_observer.cpp", "-o", EXE.name], cwd=folder, check=True)
        (folder / EXE.name).replace(EXE)
    STAMP.write_text(_stamp(), "ascii")
    verify()


if __name__ == "__main__":
    build()
