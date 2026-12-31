"""Build an isolated, reproducible December approximation. Preserve version 84."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

from setup_arena import ROOT, LIB, COMMIT, headers

BUILD = ROOT / ".lib" / "dec26"
EXE = BUILD / ("dec_cpu.exe" if os.name=="nt" else "dec_cpu")
GAME_DATA = ROOT / ".lib/cr_dec/game_data.json"

# Supercell Dec 8/16, Aug 4 and subsequent August adjustment (see DECEMBER.md).
# Verify the exact original expressions before adapting a copy of the MIT engine.
CHANGES = {
    "GameManager.h": [
        ("0.035f;", "(1.f/28.f);", 1),
        ("TRIPLE_ELIXIR_TICK = 1800;   // 3:00", "TRIPLE_ELIXIR_TICK = 2400;   // 4:00", 1),
        ("TRIPLE_ELIXIR_TICK == MatchRules::REGULATION_END_TICK,",
         "TRIPLE_ELIXIR_TICK == MatchRules::REGULATION_END_TICK + 600,", 1),
        ("overtime and triple elixir both begin when regulation ends", "triple at 4:00", 1)],
    "PlayerState.h": [("elixir = 5.0f;", "elixir = 6.0f;", 2)],
    "CardFactories.h": [
        ("board.addEntity(building);", "board.addEntity(building);\n    spawnDeployEffect(stats, x, y, team, board);", 1),
        # The first update occurs one tick after placement. Seven skipped updates
        # make the first impact at 0.8s, the nearest 10Hz time to 0.75s.
        ("0, stats.symbol, stats.spawnEffectOnHit);",
         "stats.id == 25 ? 7 : 0, stats.symbol, stats.spawnEffectOnHit);", 1)],
    "CardRegistry.h": [
        ("3760, SPEED_SLOW, 1.2f, 842, 18, 'E'", "3891, SPEED_SLOW, 1.2f, 867, 18, 'E'", 3),
        ("'E').withSightRange(5.0f)", "'E').withSightRange(5.5f)", 1),
        ("'E')\n                .withSightRange(5.0f)", "'E')\n                .withSightRange(5.5f)", 1),
        ("withHealOnHit(40, 6242).withSightRange(5.0f)", "withHealOnHit(40, 6459).withSightRange(5.5f)", 1),
        ('"Giant Skeleton Bomb"))\n            .withSightRange(5.0f)',
         '"Giant Skeleton Bomb"))\n            .withSightRange(5.5f)', 1),
        ("4.5f, 179, 24, 'x'", "4.5f, 186, 24, 'x'", 3),
        ("1.0f, 194, 13, '1'", "1.0f, 194, 11, '1'", 1),
        ("1766, SPEED_MEDIUM, 1.0f, 250, 17", "1861, SPEED_MEDIUM, 1.0f, 250, 17", 1),
        ("1766, 0.5f, 5.0f, 104, 11", "1861, 0.5f, 5.0f, 104, 10", 1),
        ("1.2f, 161, 9, 'k'", "1.2f, 184, 9, 'k'", 1),
        ("GoldenKnightDashEffect>(335,", "GoldenKnightDashEffect>(368,", 1),
        ("1.2f, 180, 16, 'K'", "1.2f, 222, 16, 'K'", 1),
        ("5.5f, 104, 12, 'p'", "5.5f, 110, 12, 'p'", 1),
        ('"Monk", 4.0f,', '"Monk", 5.0f,', 1),
        ("withPeriodicEffect(22, std::make_shared<ProximityGatedPeriodicSpawnEffect>",
         "withPeriodicEffect(24, std::make_shared<ProximityGatedPeriodicSpawnEffect>", 1),
        ("withPeriodicEffect(70, std::make_shared<PeriodicSpawnEffect>(furnaceFireSpiritStats()",
         "withPeriodicEffect(60, std::make_shared<PeriodicSpawnEffect>(furnaceFireSpiritStats()", 3),
        ('"Void", 3.0f, 2.5f, 0, 8', '"Void", 5.0f, 2.5f, 0, 7', 1),
        ("withSpellTieredDamage(340, 160, 76)", "withSpellTieredDamage(696, 335, 168)", 1)],
    # Last confirmed crown damage per wave for Void. Other spells configured
    # when played. Never apply the single-target troop amount to a tower.
    "AreaSpell.h": [
        ("int dealt = entity->isTower() ? towerDamage(effectiveDamage) : effectiveDamage;",
         "int dealt = entity->isTower() ? towerDamage(effectiveDamage) : effectiveDamage;\n"
         "            if (cardId==104 && entity->isTower()) dealt = candidates.size()==1 ? 97 : candidates.size()<=4 ? 51 : 35;", 1)]
}


def stage():
    headers()
    for name in json.loads((LIB/"headers.json").read_text("utf8")):
        source = LIB / name
        target = BUILD / name
        target.parent.mkdir(exist_ok=True, parents=True)
        if source.name in CHANGES:
            content = source.read_text("utf8")
            for old,new,n in CHANGES[source.name]:
                if content.count(old)!=n:
                    raise ValueError(f"Unexpected {source.name} near {old!r}: {content.count(old)} matches")
                content = content.replace(old,new)
            target.write_text(content,encoding="utf8",newline="\n")
        else:
            target.write_bytes(source.read_bytes())


def digest(*paths):
    h = hashlib.sha256(COMMIT.encode())
    for path in paths:
        h.update(hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()


def fingerprint():
    return digest(*(ROOT/f for f in ("build_dec.py","hog_cpu.cpp","dec_cpu.cpp")),LIB/"headers.json")


def compile_one(name):
    if name not in ("dec_cpu","dec_probe"):
        raise ValueError(name)
    if os.name == "nt":
        vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
        vs = subprocess.check_output([vswhere,"-latest","-products","*","-requires",
            "Microsoft.VisualStudio.Component.VC.Tools.x86.x64","-property","installationPath"],text=True).strip()
        vcvars = Path(vs) / "VC/Auxiliary/Build/vcvars64.bat"
        command = (f'call "{vcvars}" >nul && cl /nologo /EHsc /std:c++17 /O2 /DNDEBUG /utf-8 '
                   f'/Iinclude/core /Iinclude/entities ../../{name}.cpp /Fe:{name}.exe')
        subprocess.run(command,cwd=BUILD,check=True,shell=True)
    else:
        subprocess.run(["c++","-std=c++17","-O3","-DNDEBUG","-Iinclude/core","-Iinclude/entities",
                        f"../../{name}.cpp","-o",name],cwd=BUILD,check=True)
    if name=="dec_cpu":
        (BUILD/"dec_cpu.sha256").write_text(fingerprint()+" "+digest(EXE), "ascii")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--only", choices=["dec_probe","dec_cpu"])
    args=parser.parse_args()
    stage()
    for name in [args.only] if args.only else ["dec_probe","dec_cpu"]:
        compile_one(name)
