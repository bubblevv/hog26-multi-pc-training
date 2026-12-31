"""Build a separate native adapter without replacing the classic runner."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from setup_arena import COMMIT, LIB, ROOT, headers

HERE = Path(__file__).resolve().parent
LIBRARY = LIB / ("hog_batch.dll" if os.name == "nt" else "hog_batch.so")
DEC = ROOT / ".lib" / "holdout"
CORRECTED = DEC / LIBRARY.name


def digest(*paths):
    h = hashlib.sha256(COMMIT.encode())
    for path in paths:
        h.update(path.name.encode())
        h.update(path.read_bytes())
    return h.hexdigest()


def signature(library=LIBRARY):
    source = [HERE / "batch.cpp"] if library == LIBRARY else [HERE / "december.cpp", ROOT / "dec_cpu.cpp"]
    return digest(*source, HERE / "observation.h", HERE / "batch_api.h", ROOT / "hog_cpu.cpp",
                  Path(__file__), *sorted((library.parent / "include").rglob("*.h")), library)


def verify(library=LIBRARY):
    stamp = library.with_suffix(".sha256")
    if not library.is_file() or not stamp.is_file() or stamp.read_text("ascii") != signature(library):
        flag = " --december" if library == CORRECTED else ""
        raise RuntimeError(f"请运行 python -m hog_engine build{flag} 编译并校验训练引擎。")


def build(december=False):
    library = CORRECTED if december else LIBRARY
    source = "december.cpp" if december else "batch.cpp"
    if december:
        import build_holdout
        from build_dec import digest as dec_digest
        stamp = DEC / "dec_cpu.sha256"
        if (not stamp.is_file() or not build_holdout.EXE.is_file()
                or stamp.read_text("ascii") != build_holdout.fingerprint()+" "+dec_digest(build_holdout.EXE)):
            raise RuntimeError("请先运行 python build_holdout.py 构建修正版 12 月环境。")
    else:
        headers()
        import setup_arena
        if not setup_arena.EXE.is_file():
            setup_arena.build()
    with tempfile.TemporaryDirectory(dir=library.parent) as tmp:
        out = Path(tmp) / library.name
        if december:
            policy, entry, _ = (ROOT / "dec_cpu.cpp").read_text("utf8").partition("\nint main() {")
            if not entry:
                raise RuntimeError("Unexpected December worker")
            (Path(tmp) / "policy.inc").write_text(policy, "utf8")
        if os.name == "nt":
            where = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
            vs = subprocess.check_output([where, "-latest", "-products", "*", "-requires",
                                          "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                                          "-property", "installationPath"], text=True).strip()
            vcvars = Path(vs) / "VC/Auxiliary/Build/vcvars64.bat"
            command = (f'call "{vcvars}" >nul && cl /nologo /EHsc /std:c++17 /O2 /DNDEBUG /utf-8 '
                       '/LD /openmp /I. /I../../.. /I../include/core /I../include/entities '
                       f'../../../hog_engine/{source} /Fe:{out.name}')
            subprocess.run(command, cwd=tmp, shell=True, check=True)
        else:
            flags = [] if sys.platform == "darwin" else ["-fopenmp"]
            subprocess.run(["c++", "-std=c++17", "-O3", "-DNDEBUG", "-shared", "-fPIC", *flags,
                            "-Iinclude/core", "-Iinclude/entities", "-I"+tmp, "-I"+str(ROOT),
                            str(HERE / source), "-o", str(out)], cwd=library.parent, check=True)
        out.replace(library)
    library.with_suffix(".sha256").write_text(signature(library), "ascii")
    verify(library)
    print(f"Built {library}")


if __name__ == "__main__":
    build()
