"""Build the observation adapter alongside the existing offline worker."""
import os
from pathlib import Path
import subprocess

from setup_arena import LIB, headers


def build():
    headers()
    if os.name == "nt":
        vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
        vs = subprocess.check_output(
            [vswhere, "-latest", "-products", "*", "-requires",
             "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
             "-property", "installationPath"], text=True).strip()
        vcvars = Path(vs) / "VC/Auxiliary/Build/vcvars64.bat"
        command = (f'call "{vcvars}" >nul && cl /nologo /EHsc /std:c++17 /O2 /DNDEBUG /utf-8 '
                   '/Iinclude/core /Iinclude/entities ../../field_policy.cpp /Fe:field_policy.exe')
        subprocess.run(command, cwd=LIB, check=True, shell=True)
    else:
        subprocess.run(["c++", "-std=c++17", "-O3", "-DNDEBUG", "-Iinclude/core",
                        "-Iinclude/entities", "../../field_policy.cpp", "-o", "field_policy"],
                       cwd=LIB, check=True)


if __name__ == "__main__":
    build()
