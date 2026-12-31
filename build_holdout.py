"""Isolate a corrected measurement worker from the frozen training environment."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import build_dec


def isolated(name):
    # Both older modules bind output paths at import time. A private module
    # instance keeps their original paths and all checkpoint hashes intact.
    spec = spec_from_file_location(name+"_holdout", build_dec.ROOT/(name+".py"))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BUILD = build_dec.ROOT/".lib"/"holdout"
EXE = BUILD/build_dec.EXE.name


def fingerprint():
    return build_dec.fingerprint()+" "+build_dec.digest(Path(__file__))


def build():
    compiler = isolated("build_dec")
    compiler.BUILD, compiler.EXE = BUILD, EXE
    compiler.fingerprint = fingerprint
    # Towers derive from Building. Area healing must never modify either.
    compiler.CHANGES["CombatEntity.h"] = [
        ("entity->hp += amount;", "if (!entity->isBuilding()) entity->hp += amount;", 1)]
    compiler.stage()
    compiler.compile_one("dec_cpu")


def evaluation_league(workers):
    experiment = isolated("dec_arena")
    experiment.BUILD, experiment.EXE = BUILD, EXE
    experiment.fingerprint = fingerprint
    return experiment.League(workers)


if __name__=="__main__":
    build()
