"""Verify the supplied text assets, arena and archived defence without training."""
import sys
sys.dont_write_bytecode = True
import csv
import hashlib
import itertools
import json
import lzma
from pathlib import Path
import tomllib
import zipfile

HERE = Path(__file__).resolve().parents[2] / "output/hog_engine/null_royale_1228/audit"
R, H, ROOT = HERE.parent, HERE.parents[1], HERE.parents[3]
sys.path.insert(0, str(ROOT))
from hog_engine import levels, specialist as S
from scenario import verify_scenario

D = R / "decoded_text"
C = D / "assets/csv_logic"
SIM = ROOT / ".lib/level_sim/royalesim/data"
TABLE = SIM / "derived/cards-172612006-20261207.json"
APK = ROOT / "user-provided/nulls-royale.apk"
B = H / "hog26_specialist_battle_replay_1228"
MATRIX = H / "hog26_specialist_defense_matrix_1228/matrix.json"
WEIGHTS = H / "hog26_specialist_warmup_1228/specialist.npz"
CAT = ROOT / "data/battle_cards.json"
ARENA = ROOT / "data/arena_1v1.json"
CAL = SIM / "calibration.json"
GRID = SIM / "derived/arena.json"


def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def records(path):
    return list(csv.reader(path.read_text("utf-8-sig").rstrip("\0").splitlines()))


def check_text():
    meta, source = read(D/"manifest.json"), read(R/"source.json")
    core = R/"runtime_core"
    core_doc = read(core/"manifest.json")
    actual = digest(APK)
    assert actual == source["sha256"] == core_doc["source"]["sha256"]
    assert APK.stat().st_size == source["bytes"] == core_doc["source"]["bytes"]
    keys = {r["relative_path"] for r in meta["records"]}
    assert len(keys) == len(meta["records"]) == meta["decoded_files"] == 601 and not meta["failures"]
    assert set(p.relative_to(D).as_posix() for p in D.rglob("*") if p.is_file()) == keys
    assert sum(r["decoded_bytes"] for r in meta["records"]) == meta["decoded_bytes"]
    src = {r["relative_path"]:r for r in core_doc["records"] if r["relative_path"] in keys}
    assert set(src) == keys - {"manifest.json"}
    compressed = plain = total = 0
    zeros = []
    with zipfile.ZipFile(APK) as apk:
        paths = apk.namelist()
        assert "manifest.json" not in paths
        for r in meta["records"]:
            name = r["relative_path"]
            if name == "manifest.json":
                # The extractor included its own manifest. The decoder finally
                # published a new index under the same name, replacing this copy.
                raw = decoded = (core/name).read_bytes()
                inner = dict(r, published_copy_matches=digest(D/name)==r["decoded_sha256"])
                assert not inner["published_copy_matches"]
            else:
                assert name.startswith("assets/") and Path(name).suffix in {".csv",".json",".toml"}
                assert paths.count(name) == 1 and src[name]["apk_member"] == name
                raw = apk.read(name)
                assert raw == (core/name).read_bytes()
                assert src[name]["sha256"] == r["source_sha256"] and src[name]["bytes"] == len(raw)
                if raw.startswith(b"]\x00\x00\x04\x00"):
                    # Four-byte size in the supplied assets. Preserve any final NUL
                    # emitted by the LZMA stream, just like the existing decoder.
                    size = int.from_bytes(raw[5:9], "little")
                    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE)
                    decoded = decoder.decompress(raw[:5]+b"\xff"*8+raw[9:], max_length=size+2)
                    if len(decoded) != size:
                        assert len(decoded) == size+1 and decoded[-1:] == b"\0", name
                        zeros.append(name)
                    compressed += 1
                else:
                    decoded = raw
                    plain += 1
                assert decoded == (D/name).read_bytes(), name
                total += len(decoded)
            for kind, data in (("source",raw), ("decoded",decoded)):
                assert len(data) == r[kind+"_bytes"] and hashlib.sha256(data).hexdigest() == r[kind+"_sha256"], name
            decoded.decode("utf-8-sig")
    assert total + inner["decoded_bytes"] == meta["decoded_bytes"]
    return dict(apk_sha256=actual, apk_bytes=APK.stat().st_size, indexed=len(keys),
                indexed_bytes=meta["decoded_bytes"], apk_text_verified=compressed+plain,
                verified_text_bytes=total, lzma=compressed, unchanged=plain,
                extra_terminal_nul=zeros, generated_entry=inner,
                explanation="601 条中 600 条来自包内文本。另 1 条为 runtime_core/manifest.json，其解码副本与新索引同名，按原清单复核。")


def geometry(cal, battle):
    ref, arena = read(GRID), read(ARENA)
    rows = records(D/"assets/tilemaps/tilemap.csv")
    assert rows[0][0] == "Map" and rows[67][0] == "Layout"
    grid = [[int(x or 0) for x in r[1:]] for r in rows[3:67]]
    width, height = ref["half_grid"]
    assert len(grid)==height==64 and all(len(r)==width==36 for r in grid)
    assert [width//2,height//2]==ref["tiles"]==arena["tiles"]
    assert all(value == arena[k] for k,value in battle["arena"].items())
    bits = ref["bits"]
    mask = sum(bits.values())
    changes = []
    for y,row in enumerate(grid):
        for x,v in enumerate(row):
            base = ref["grid"][y][x]
            assert (v&mask)==(base&mask), (x,y)
            if v!=base:
                changes.append(dict(x=x,y=y,apk=v,project=base,extra=v^base))
    water = [(x,y) for y,row in enumerate(grid) for x,v in enumerate(row) if v&bits["WATER"]]
    ys = sorted(set(y for _,y in water))
    assert ys == list(range(30,34)) and len(water)==ref["water_cells"]
    gaps = [x for x in range(width) if all((x,y) not in water for y in ys)]
    bridges = []
    for _,part in itertools.groupby(enumerate(gaps), lambda p:p[1]-p[0]):
        xs = [x for _,x in part]
        bridges.append([xs[0]/2,(xs[-1]+1)/2])
    assert bridges == arena["bridges"] == [[v["x_min"],v["x_max"]] for v in ref["bridges"]]
    assert sorted(set(y//2 for y in ys)) == ref["river_tile_rows"] == arena["river"]
    king = []
    for side in (0,1):
        cells = [(x,y) for y,row in enumerate(grid) for x,v in enumerate(row)
                 if v in (bits["NO_DEPLOY"] | bits["LANE_LEFT"],
                          bits["NO_DEPLOY"] | bits["LANE_RIGHT"]) and (y>=32)==bool(side)]
        xx,yy = zip(*cells)
        king.append([(min(q)+max(q)+1)/4 for q in (xx,yy)])
        assert len(cells)==36 and king[-1]==arena["centres"][side][0]==ref["king_blocks"][side]["center"]
    locations = records(C/"locations.csv")
    tilecol = locations[0].index("TileDataFileName")
    uses = [row[0] for row in locations[2:] if len(row)>tilecol and row[tilecol]=="tilemaps/tilemap.csv"]
    assert "PvP_barbarian" in uses
    demos = records(D/"assets/csv_client/demo.csv")
    examples = [i for i,row in enumerate(demos,1) if len(row)>8 and "GoblinBarrel" in row[8]
                and row[6] in ("3500","14500") and row[7] in ("6500","25500")]
    boxes = sorted(arena["footprints"])
    centres = arena["centres"]
    assert sorted([[p[0]-w,p[1]-w,p[0]+w,p[1]+w] for row in centres
                   for p,w in zip(row,(2,1.5,1.5))]) == boxes
    return dict(map="assets/tilemaps/tilemap.csv:4-67", locations_with_map=len(uses),
                example="assets/csv_logic/locations.csv PvP_barbarian", grid_half_tiles=[width,height],
                tiles=arena["tiles"], bit_meanings_from_project=bits, matched_masked_cells=width*height,
                grid_exact_matches=width*height-len(changes), raw_differences_half_grid_zero_based=changes,
                project_grid_provenance=ref["provenance"]["vintage"], water_cells=len(water),
                water_half_rows=ys, river_tile_rows=arena["river"], river_y=[ys[0]/2,(ys[-1]+1)/2],
                bridge_x=bridges, king_block_centres=king, tower_centres=centres,
                tower_centres_project_subtiles=[[[round(x*S.L.TILE),round(y*S.L.TILE)] for x,y in row] for row in centres],
                tower_centres_milli=[[[round(x*1000),round(y*1000)] for x,y in row] for row in centres],
                tower_order="席位 0、1，各按国王、左公主、右公主排列。世界坐标原点在席位 0 一侧。",
                project_footprints=boxes, project_footprint_rule=cal["placement"]["FOOTPRINT_TILES"]["value"],
                project_tower_rule=cal["placement"]["TOWER_FOOTPRINT_TILES"]["value"],
                demo_goblin_barrel_lines=examples,
                caveat="17/18 区块中心与王塔相符。公主塔中心、建筑占地取项目和回放。demo.csv 落点只作旁证，额外位未解释。")


def link_units(table, db, cal):
    def doc(name):
        return tomllib.loads((C/f"characters/{name}.toml").read_text("utf-8-sig"))
    def lookup(rows, name):
        return next(row for row in rows if row["name"] == name)
    def unit(slug, form="base", n=0):
        return db["cards"][slug]["forms"][form]["units"][n]
    def spell(name, key):
        data = records(C/f"spells_{name}.csv")
        return dict(zip(data[0], next(r for r in data if r[0]==key)))
    can, musk, rg, princess, king, hero, evo = map(doc,(
        "cannon","musketeer","royalgiant","princesstower","king_tower","hero_form/musketeer_hero","cannon_ev1"))
    hero_spell = doc("hero_form/musketeer_hero_spell")["SPELL_HERO"]["Musketeer_hero"]
    assert hero_spell["SummonCharacter"]=="MusketeerHero"
    assert hero["EXT"]["MusketeerHero"]["Base"]=="CHARACTER.Musketeer"
    assert evo["EXT"]["Cannon_EV1"]["Base"]=="CHARACTER.Cannon"
    skill = lookup(table["hero_forms"],"Musketeer_hero")
    hu = skill["tables"]["units"]
    ce = lookup(table["evolutions"],"Cannon_EV1")
    for ap,sim,slug in [(spell("buildings","Cannon"),lookup(table["cards"],"Cannon"),"cannon"),
                        (spell("characters","RoyalGiant"),lookup(table["cards"],"RoyalGiant"),"royal-giant"),
                        (hero_spell,skill,"musketeer"),(spell("evolved","Cannon_EV1"),ce,"cannon")]:
        assert int(ap["ManaCost"])==sim["elixir"]==db["cards"][slug]["cost"]
        assert ap["SummonCharacter"]==sim["summon_character"]
    assert int(spell("evolved","Cannon_EV1")["DarkElixirCost"])==ce["evo_cycles"]==2
    stats = [
        ("cannon.toml","BUILDING.Cannon",can["BUILDING"]["Cannon"],table["units"]["Cannon"],unit("cannon")),
        ("cannon_ev1.toml","EXT.Cannon_EV1",can["BUILDING"]["Cannon"]|evo["EXT"]["Cannon_EV1"],
         table["units"]["Cannon_EV1"],unit("cannon","ev1")),
        ("hero_form/musketeer_hero.toml","EXT.MusketeerHero",musk["CHARACTER"]["Musketeer"]|hero["EXT"]["MusketeerHero"],
         hu["MusketeerHero"],unit("musketeer","hero")),
        ("hero_form/musketeer_hero.toml","BUILDING.MusketeerTurret",hero["BUILDING"]["MusketeerTurret"],
         hu["MusketeerTurret"],unit("musketeer","hero",1)),
        ("royalgiant.toml","CHARACTER.RoyalGiant",rg["CHARACTER"]["RoyalGiant"],table["units"]["RoyalGiant"],unit("royal-giant")),
        ("princesstower.toml","BUILDING.PrincessTower",princess["BUILDING"]["PrincessTower"],
         table["units"]["PrincessTower"],db["towers"]["princess"]),
        ("king_tower.toml","BUILDING.KingTower",king["BUILDING"]["KingTower"],table["units"]["KingTower"],db["towers"]["king"])
    ]
    shots = {k:v for src in (can,musk,rg,princess,king) for k,v in src["PROJECTILE"].items()}
    ext = hero["EXT"]["MusketeerTurret_Projectile"]
    assert ext["Base"]=="PROJECTILE.MusketeerProjectile"
    shots["MusketeerTurret_Projectile"] = shots["MusketeerProjectile"]|ext
    pairs = dict(Range="range_milli",SightRange="sight_range_milli",HitSpeed="hit_speed_ms",
                 LoadTime="load_time_ms",DeployTime="deploy_time_ms",CollisionRadius="collision_radius_milli",
                 LifeTime="lifetime_ms",Hitpoints="hitpoints",Speed="speed",Mass="mass",AttacksGround="attacks_ground",
                 AttacksAir="attacks_air",TargetOnlyBuildings="target_only_buildings",IgnorePushback="ignore_pushback",
                 ProjectileStartRadius="projectile_start_radius_milli",ProjectileYOffset="projectile_y_offset_milli",
                 StopMovementAfterMS="stop_movement_after_ms",WaitMS="wait_ms",SightClipSide="sight_clip_side_milli")
    rows = {}
    for filename,section,apk,sim,project in stats:
        key = project["key"]
        assert key==sim["name"]
        p = apk["Projectile"]
        projectile = shots[p]
        assert sim["projectile"]["name"]==p
        assert sim["projectile"]["damage"]==projectile["Damage"]==sim["damage"]
        assert sim["projectile"]["speed"]==projectile["Speed"]
        raw = {k:apk.get(k) for k in pairs}
        for k,k2 in pairs.items():
            v = raw[k]
            if v is not None:
                assert v==sim.get(k2), (key,k,v,sim.get(k2))
            elif k in ("HitSpeed","LoadTime","DeployTime","LifeTime"):
                assert sim.get(k2) is None or (k2 in sim["defaults_applied"] and sim[k2]==0)
        raw.update({k:apk[k] for k in ["DeployDelay","SightClip","NoDeploySizeW","NoDeploySizeH","TileSizeOverride"] if k in apk})
        raw["Projectile"] = dict(name=p, Damage=projectile["Damage"], Speed=projectile["Speed"])
        attack = project["attack"]
        interval,credit = sim["hit_speed_ms"],sim["load_time_ms"]
        assert not sim["load_first_hit"] and cal["combat"]["ATTACK_CYCLE"]["value"]=="progress_credit"
        assert attack["range_tiles"]==raw["Range"]/1000 and project["sight_tiles"]==raw["SightRange"]/1000
        assert project["collision_tiles"]==raw["CollisionRadius"]/1000
        assert project.get("deploy_s")== (raw["DeployTime"]/1000 if raw["DeployTime"] else None)
        assert project.get("lifetime_s")== (raw["LifeTime"]/1000 if raw["LifeTime"] else None)
        assert attack["interval_s"]==interval/1000 and attack["windup_s"]==(interval-credit)/1000
        assert project["move_tiles_s"]==sim["speed"]/50 and attack["projectile_tiles_s"]==projectile["Speed"]/50
        assert ("air" in attack["targets"])==bool(raw["AttacksAir"])
        assert (attack["priority"]=="buildings_only")==bool(raw["TargetOnlyBuildings"])
        hp_pct, dmg_pct = levels.POWER[-1],levels.POWER[-1]
        if key in ("PrincessTower","KingTower"):
            hp_pct, dmg_pct = levels.tower_percent(16,key=="KingTower"), levels.tower_percent(16)
        assert project["hp"]==raw["Hitpoints"]*hp_pct//100
        assert attack["damage"]==sim["damage"]*dmg_pct//100
        rows[key] = dict(source="assets/csv_logic/characters/"+filename,section=section,
                         sim_path=("hero_forms[Musketeer_hero].tables.units." if key in hu else "units.")+key,
                         raw=raw,sim={k:sim.get(k) for k in pairs.values()},
                         sim_default_fields=sim["defaults_applied"],project_level16=project,
                         subtile_range=raw["Range"]*18,subtile_radius=raw["CollisionRadius"]*18,
                         cycle_ticks=interval//50,initial_preparation_ticks=(interval-credit)//50,
                         deploy_ticks=raw["DeployTime"]//50 if raw["DeployTime"] else None)
    return rows,compare_extras(king,hero,evo,ce,skill,db,cal)


def compare_extras(king,hero,evo,ce,skill,db,cal):
    b = ce["evo_barrage"]
    barrage = evo["ACTION"]["Cannon_EV1_barrage"]
    areas = barrage["BombAreaEffectObjects"]
    lives = [evo["AEO"][name]["LifeDuration"] for name in areas]
    assert len(areas)==len(b["bombs"])==9
    assert lives==[p["flight_life_ms"] for p in b["bombs"]]
    for key,axis in [("BombHorizontalOffsets","h"),("BombVerticalOffsets","v")]:
        assert barrage[key]==[p[axis] for p in b["bombs"]]
    ab = hero["ABILITY"]["Musketeer_hero_Ability"]
    a = skill["ability"]
    assert [ab["ManaCost"],ab["CastTime"],ab["TriggerDelay"]]==[a["mana_cost"],a["cast_ms"],a["trigger_delay_ms"]]
    assert hero["ACTION"]["Musketeer_hero_SpawnDummyBuilding"]["RelativeY"]==a["effect"]["relative_y"]
    return {
        "king": dict(apk_action_duration_ms=king["ACTION"]["WaitForKingTowerActivation"]["OnActivateAction"]["ActionDuration"],
                     sim_activation_ms=cal["match"]["KING_ACTIVATE_TIME_MS"]["value"],
                     scope="king_tower.toml:60 单个激活动作与 calibration.json match.KING_ACTIVATE_TIME_MS 的唤醒观测口径不同，本波王塔未激活。"),
        "hero": dict(apk_ability={k:ab[k] for k in ("ManaCost","CastTime","TriggerDelay","Cooldown")},
                     sim_ability=a, project=db["cards"]["musketeer"]["forms"]["hero"]["ability"],
                     scope="hero_form/musketeer_hero.toml:38-47 的 Cooldown 未在 hero_forms 对应技能填入。不能据此推出可重复施放。"),
        "evolution": dict(cycles=ce["evo_cycles"], apk_area_ms=lives,
                          apk_buff_dps=evo["BUFF"]["Cannon_EV1_barrage_damage_buff"]["DamagePerSecond"],
                          sim_buff_dps=b["buff_damage_per_second"], sim_drop_ms=sorted({p["drop_ms"] for p in b["bombs"]}),
                          sim_area_total_ms=[p["life_ms"] for p in b["bombs"]],
                          project=db["cards"]["cannon"]["forms"]["ev1"]["evolution"],
                          scope="cannon_ev1.toml:23-43,65,85,105,148 与 evolutions[Cannon_EV1].evo_barrage。仅比较配置字段，首炮没有弹幕。")}


def reference_check(table,cal):
    rar = records(C/"rarities.csv")
    col = rar[0].index("PowerLevelMultiplier")
    assert rar[2][0]=="Common" and int(rar[2][1])==16
    power = [100]+[int(v[col]) for v in rar[2:17]]
    assert power==table["rarities"]["Common"]["multiplier_percent_by_level"]
    assert power[-6:]==list(levels.POWER)
    g = {row[0]:(i,row[1] or row[2]) for i,row in enumerate(records(C/"globals.csv"),1) if row and row[0]}
    values = {}
    for k in ["ADD_CHARACTER_RANGE_TO_RADIUS","EXTRA_SIGHT_RANGE_TO_BUILDING","EXTRA_SIGHT_RANGE_TO_CROWN_TOWERS",
              "LOGIC_RANGE_EXTENSION_TO_KEEP_TARGET","LOGIC_CANCEL_HIT_FROM_LONG_DISTANCE_RANGE"]:
        line,value = g[k]
        parsed = True if value=="TRUE" else int(value)
        assert parsed==cal["targeting"][k]["value"]
        values[k]=dict(globals_csv_line=line,value=parsed)
    assert int(g["TOWER_SCALING_START_EXP_LEVEL"][1])==9
    for name,n in (("KING",7),("TOWER",8)):
        for stat in ["HITPOINT","DAMAGE"]:
            key = stat+"_INCREASE_PERCENT_PER_"+name+"_LEVEL"
            assert int(g[key][1])==(n if stat=="HITPOINT" else 8)
            assert all(int(g[key+suffix][1])==10 for suffix in ("_AT_TOURNAMENTCAP","_AFTER_TOURNAMENTCAP"))
    assert S.L.TILE==cal["representation"]["SUBTILE_PER_TILE"]["value"]==18000
    assert cal["representation"]["MILLITILE_PER_TILE"]["value"]==1000
    assert cal["time"]["TICK_MS"]["value"]==50 and cal["time"]["SPEED_TO_SUBTILES_PER_TICK"]["value"]==18
    return dict(sim_version=S.L.VERSION, selected_by_ladder=S.L.TABLE, derived_table=table["version"],
                catalogue=read(CAT)["sources"]["numerical"]["content"], default_calibration_table=cal["cards"]["CARD_TABLE"]["value"],
                tile_subunits=S.L.TILE, tile_milli=1000, tick_ms=50, raw_speed_times_subtiles_per_tick=18,
                speed_tiles_per_second="Speed / 50", distance_project="millitiles × 18",
                fresh_attack="(HitSpeed - LoadTime) / 50 ticks, includes attack entry tick",
                power_pct=power, tower_percent16={"king_hp":levels.tower_percent(16,True),"other":levels.tower_percent(16)},
                targeting=values, project_attack_rule=cal["targeting"]["ATTACK_RANGE_RULE"]["value"],
                caveat="对塔额外视野的方向、目标切换、碰撞判定与弹道时间不能由静态表直接推出。")


def main():
    if not __debug__:
        raise SystemExit("Run without -O so that all checks are active.")
    files = [CAT, ARENA, MATRIX, WEIGHTS, GRID, TABLE, CAL, ROOT/"deck.json", R/"source.json",
             R/"runtime_core/manifest.json", D/"manifest.json", B/"replay.json", B/"battle.json", B/"collect_battle.py"]
    files.extend(ROOT/"hog_engine"/(n+".py") for n in ("ladder","specialist","specialist_tempo","levels","native_battle","features","learning"))
    def hashes():
        return {p.relative_to(ROOT).as_posix():digest(p) for p in files}
    before = hashes()
    text = check_text()
    db,table,cal,battle = map(read,[CAT,TABLE,CAL,B/"battle.json"])
    assert digest(TABLE)==db["sources"]["numerical"]["sha256"]
    assert digest(CAL)==db["sources"]["calibration"]["sha256"]
    reference = reference_check(table,cal)
    units,extras = link_units(table,levels.at_level(db,16),cal)
    arena = geometry(cal,battle)
    scene = verify_scenario(battle,read(B/"replay.json"),read(MATRIX),WEIGHTS,digest(WEIGHTS),units)
    assert hashes()==before
    data = dict(text=text,reference=reference,units=units,exceptions=extras,geometry=arena,scenario=scene,
                input_sha256=before,originals_unchanged=True,runtime="RoyaleSim 0.1.76")
    payload = json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n"
    dest = HERE/"audit.json"
    if sys.argv[1:]==["--check"]:
        if dest.read_text("utf-8")!=payload:
            raise ValueError("audit.json 与重算结果不同")
    elif len(sys.argv)==1:
        dest.write_text(payload,encoding="utf-8",newline="\n")
        assert read(dest)==data
    else:
        raise SystemExit("usage: audit.py [--check]")
    print("PASS",text["apk_text_verified"],"APK texts,",len(units),"unit rows,",
          arena["matched_masked_cells"],"map cells, paired archive + frozen logits, sha256",digest(dest))


if __name__ == "__main__":
    main()
