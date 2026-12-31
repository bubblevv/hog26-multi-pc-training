"""Self-contained battle reference, per-level tables and a verified offline bundle."""
import argparse
import base64
import csv
import hashlib
import json
from pathlib import Path
import zipfile

from . import levels
from .cards import (FORMS, METHODS, MOVEMENT, PATTERNS, PRIORITY, ROLES, TARGETS,
                    TYPES, get_card, load_catalog, tower_charge_text)

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output/cards"
ICONS = ROOT / "data/card_icons"
MAP = ROOT / "data/arena_1v1.json"
RARITIES = {"common": "普通", "rare": "稀有", "epic": "史诗", "legendary": "传奇", "champion": "英雄"}
FIELDS = {
    "name": "卡牌", "slug": "标准名", "id": "卡牌 ID", "form": "形态", "kind": "类型", "rarity": "稀有度",
    "cost": "费用", "unit": "单位", "role": "来源", "count": "数量", "hp": "生命值", "shield": "护盾",
    "move": "移动方式", "speed": "移速（格/秒）", "method": "攻击方式", "targets": "目标", "priority": "攻击偏好",
    "range": "攻击距离（格）", "minRange": "最小射程（格）", "sight": "索敌距离（格）", "interval": "攻击间隔（秒）",
    "windup": "起手前摇（秒）", "projectile": "弹速（格/秒）", "radius": "作用半径（格）", "travel": "飞行或滚动距离（格）",
    "width": "宽度（格）", "damage": "单次伤害", "towerDamage": "单次塔伤", "deploy": "部署（秒）",
    "lifetime": "寿命（秒）", "spawn": "产兵间隔（秒）", "duration": "持续（秒）", "cycles": "觉醒周期",
    "abilityCost": "技能费", "sim": "旧模拟器 ID", "notes": "机制说明",
    "waves": "波次", "firstHit": "首次生效（秒）", "maxTargets": "最多目标数", "bands": "目标数分档",
    "buildingDamage": "单次建筑伤害", "projectiles": "每次弹丸数", "damageSteps": "伤害序列",
    "intervalSteps": "间隔序列（秒）", "stageDurations": "各阶段持续（秒）", "thresholds": "切换所需命中数",
    "chargeDistance": "冲锋启动距离（格）", "chargeDamage": "冲锋伤害", "dashMin": "突进最短（格）",
    "dashRange": "突进最远（格）", "dashDamage": "突进伤害", "hookMin": "钩索最短（格）",
    "hookRange": "钩索最远（格）", "hookSpeed": "钩索速度（格/秒）",
    "ammo": "飞刀上限（把）", "recharge": "单把充能（秒）", "refill": "空仓补满（理论秒数）",
    "cookStart": "煎饼开局延迟（秒）", "cookIdle": "煎饼双塔空闲（秒）",
    "cookMixed": "煎饼一塔空闲（估算秒数）", "cookAttacking": "煎饼双塔攻击（公告秒数）",
}


def _sequence(values):
    return " / ".join(map(str, values)) if values else None


def _line(unit, role, attack):
    a = attack or {}
    targets = a.get("targets", [])
    charge, dash, hook = (unit.get(k, {}) for k in ("charge", "dash", "hook"))
    return dict(unit=unit.get("name_zh", "法术"), role=role, count=unit.get("count"),
                spawnedBuilding=unit.get("key") in ("BrokenCannon", "MusketeerTurret"),
                hp=unit.get("hp"), shield=unit.get("shield_hp"), move=MOVEMENT.get(unit.get("movement")),
                speed=unit.get("move_tiles_s"), sight=unit.get("sight_tiles"),
                method=METHODS.get(a.get("method"), "无普攻") + PATTERNS.get(a.get("pattern"), ""),
                targets="、".join(TARGETS[t] for t in targets), priority=PRIORITY.get(a.get("priority")),
                range=a.get("range_tiles"), minRange=a.get("min_range_tiles"),
                interval="一次" if a.get("single_use") else a.get("interval_s"),
                windup=a.get("windup_s"), projectile=a.get("projectile_tiles_s"),
                radius=a.get("radius_tiles"), travel=a.get("travel_tiles"), width=a.get("width_tiles"),
                damage=a.get("damage", _sequence(a.get("damage_by_targets"))),
                towerDamage=a.get("tower_damage", _sequence(a.get("tower_damage_by_targets"))),
                waves=a.get("waves"), firstHit=a.get("first_hit_s", a.get("delay_s")),
                bands=_sequence(a.get("target_bands")), maxTargets=a.get("max_targets"),
                projectiles=a.get("projectiles", a.get("bolts")), buildingDamage=a.get("building_damage"),
                damageSteps=_sequence(a.get("damage_sequence")), intervalSteps=_sequence(a.get("interval_sequence_s")),
                stageDurations=_sequence(a.get("stage_durations_s")), thresholds=_sequence(a.get("threshold_hits")),
                chargeDistance=charge.get("distance_tiles"), chargeDamage=charge.get("damage"),
                dashMin=dash.get("min_range_tiles"), dashRange=dash.get("range_tiles"), dashDamage=dash.get("damage"),
                hookMin=hook.get("min_range_tiles"), hookRange=hook.get("range_tiles"), hookSpeed=hook.get("projectile_tiles_s"),
                deploy=unit.get("deploy_s"), lifetime=unit.get("lifetime_s"),
                spawn=unit.get("spawn_interval_s"), duration=a.get("duration_s"))


def _load_icons(entries):
    manifest = json.loads((ICONS / "sources.json").read_text("utf8"))
    icons = {}
    files = {path.stem: path for path in ICONS.glob("*.webp")}
    for entry in entries:
        key = entry["icon"]
        if key not in files or key not in manifest["icons"]:
            raise ValueError(f"缺少图标或来源记录 {key}")
        raw = files[key].read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest["icons"][key]["sha256"]:
            raise ValueError(f"卡牌图标校验失败 {key}")
        icons[key] = "data:image/webp;base64," + base64.b64encode(raw).decode("ascii")
    return icons, manifest["royaleapi"]


def _entry(slug, card, form, profile, level):
    lines = []
    if "spell" in profile:
        lines.append(_line({}, "施放", profile["spell"]))
    for u in profile["units"]:
        role = ROLES[u["role"]]
        if "cost" in u:
            role += f" · {u['cost']}费"
        lines.append(_line(u, role, u["attack"]))
        if "secondary_attack" in u:
            lines.append(_line(u, "副攻击", u["secondary_attack"]))
    ability, evo = profile.get("ability", {}), profile.get("evolution", {})
    notes = [profile.get("notes"), evo.get("description"), ability.get("description")]
    if "power_shot_damage" in evo:
        notes.append(f"强力射击伤害 {evo['power_shot_damage']}。")
    if "heal_per_skeleton" in evo:
        notes.append(f"每只回复 {evo['heal_per_skeleton']}，生命上限 {evo['max_hp']}。")
    if slug == "valkyrie" and form == "ev1":
        notes.append(f"旋风每次伤害 {evo['damage']}，对塔 {evo['tower_damage']}。")
    if ability.get("method") == "spin_chain":
        notes.append(f"旋转每 {ability['interval_s']} 秒伤害 {ability['damage']}，每秒 {ability['damage_per_s']}。")
    if form == "tower":
        notes.append(tower_charge_text(card))
        if card.get("aliases"):
            notes.append("也称" + "、".join(card["aliases"]) + "。")
        if "ammo" in card:
            lines[0].update(ammo=card["ammo"], recharge=card["recharge_s"],
                            refill=round(card["ammo"] * card["recharge_s"], 3))
        if "first_level_up_delay_s" in card:
            lines[0].update(cookStart=card["first_level_up_delay_s"], cookIdle=card["cooking_while_idle_s"],
                            cookMixed=card["cooking_one_idle_estimate_s"], cookAttacking=card["cooking_while_attacking_s"])
    # Princess is both a troop and a tower. Never reuse art across forms.
    icon = {"base": slug, "tower": f"tower-{slug}"}.get(form, f"{slug}-{form}")
    return dict(slug=slug, icon=icon, name=card["name_zh"], name_en=card.get("name_en", ""),
                aliases=card.get("aliases", []), id=card.get("id"), form=FORMS.get(form, "塔"),
                kind=TYPES.get(card.get("type"), "塔"), rarity=RARITIES.get(card.get("rarity")),
                cost={"previous_plus_one": "上一张+1", "ground_3_air_6": "3/6"}.get(card.get("cost_rule"), card.get("cost")),
                cycles=profile.get("cycles"), sim=profile.get("sim_id"), abilityCost=ability.get("cost"),
                notes="".join(filter(None, notes)), lines=lines,
                profile=get_card(slug, form, level=level) if form in FORMS else profile)


def _entries(db):
    entries = [_entry(slug, card, form, p, db["level"]) for slug, card in db["cards"].items()
               for form, p in card["forms"].items()]
    entries.extend(_entry(k, row, "tower", {"units": [row]}, db["level"]) for k, row in db["towers"].items())
    return entries


def _changes(rows, path=()):
    """Only store fields that vary by level, keeping notes and icons shared."""
    first = rows[0]
    if all(x == first for x in rows[1:]):
        return
    if isinstance(first, dict):
        for k in dict.fromkeys(k for row in rows for k in row):
            yield from _changes([x.get(k) for x in rows], (*path, k))
    elif isinstance(first, list):
        for i, group in enumerate(zip(*rows, strict=True)):
            yield from _changes(group, (*path, i))
    else:
        yield path, rows


def _csv(path, tables, include_level=True):
    fields = {"level": "等级", **FIELDS} if include_level else FIELDS
    with path.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=fields, extrasaction="ignore")
        writer.writerow(fields)
        for level, entries in tables.items():
            for entry in entries:
                for line in entry["lines"]:
                    writer.writerow({"level": level, **entry, **line})


def _validation(dest):
    check = dest / "arena-validation.json"
    if check.is_file():
        report = json.loads(check.read_text("utf8"))
        if report.get("map_sha256") == hashlib.sha256(MAP.read_bytes()).hexdigest():
            return report


def export(dest=OUT):
    catalogs = {level: load_catalog(level) for level in levels.LEVELS}
    tables = {level: _entries(db) for level, db in catalogs.items()}
    db, entries = catalogs[11], tables[11]
    changes = list(_changes(list(tables.values())))
    layout = json.loads(MAP.read_text("utf8"))
    icons, icon_source = _load_icons(entries)
    cache = dest / "royaleapi"
    if cache.is_dir():
        # Recompare the verified raw data. A previously exported diff may be stale.
        from collect_royaleapi import collect, compare, localized_pairs
        report = compare(collect(cache))
        for entry in entries:
            if entry["form"] == FORMS["base"]:
                entry["legacy"] = localized_pairs(report, entry["slug"])
    dest.mkdir(parents=True, exist_ok=True)
    _csv(dest / "cards.csv", {11: entries}, include_level=False)
    _csv(dest / "cards-16.csv", {16: tables[16]})
    _csv(dest / "cards-by-level.csv", tables)
    (dest / "battle_cards-by-level.json").write_text(
        json.dumps(catalogs, ensure_ascii=False, allow_nan=False, separators=(",", ":")), "utf8")
    payload = dict(entries=entries, icons=icons, fields=FIELDS, level=db["level"], validation=_validation(dest),
                   arena=layout, defaultLevel=levels.DEFAULT, levels=list(levels.LEVELS), changes=changes,
                   sources={**db["sources"], "icons": icon_source},
                   patch=db["balance_date"], checked=db["as_of"])
    template = Path(__file__).with_name("card_report.html").read_text("utf8")
    template = template.replace("__CARD_TOOLS__", Path(__file__).with_name("card_tools.html").read_text("utf8"))
    # Escape HTML end tags even when card names come from a future external feed.
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    (dest / "cards.html").write_text(template.replace("__CARD_DATA__", data), "utf8")
    return dest / "cards.html"


def bundle(dest=OUT):
    """Rebuild from the verified local snapshot and publish the ZIP atomically."""
    from collect_royaleapi import collect, compare, write_report
    raw = collect(dest / "royaleapi")
    export(dest)
    write_report(compare(raw), dest)
    docs = ["docs/BATTLE_CARDS.md", "docs/LADDER_TRAINING.md", "data/RoyaleSim-LICENSE.txt",
            "data/battle_cards.json", "data/arena_1v1.json", "data/royaleapi_sha256.json",
            "data/card_icons/sources.json"]
    files = ["cards.html", "cards.csv", "cards-16.csv", "cards-by-level.csv", "battle_cards-by-level.json",
             "royaleapi_comparison.csv", "royaleapi_comparison.json"]
    if _validation(dest):
        files.append("arena-validation.json")
    files.extend(f"royaleapi/{key}.json" for key in raw)
    entries = {name: (ROOT / name).read_bytes() for name in docs}
    entries.update({"output/cards/" + name: (dest / name).read_bytes() for name in files})
    entries["README.txt"] = (
        "解压后打开 output/cards/cards.html。网页含全部数据和图标，单独复制也能离线使用。\n"
        "默认 16 级，可切换至 11～16 级。用「等级对照」比较一次命中，用「地图落点」查看部署区和回放。\n"
        "满级表为 cards-16.csv，六级合表为 cards-by-level.csv，分级数据为 battle_cards-by-level.json。\n"
        "cards.csv 和 data/battle_cards.json 保持 11 级口径。地图数据见 data/arena_1v1.json。\n"
        "docs 目录提供数据说明、训练用法和校验范围。训练代码、存档、原始回放和客户端未打包。\n"
        "这份非官方资料采用国际服参考值，国服同步情况未核实。\n"
    ).encode("utf-8-sig")
    checks = {name: hashlib.sha256(content).hexdigest() for name, content in entries.items()}
    entries["SHA256SUMS.txt"] = "".join(f"{sha}  {name}\n" for name, sha in checks.items()).encode()
    path = dest / f"battle-cards-{load_catalog()['balance_date']}.zip"
    temp = path.with_suffix(".zip.partial")
    try:
        with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for name, content in entries.items():
                z.writestr(name, content)
        with zipfile.ZipFile(temp) as z:
            if set(z.namelist()) != entries.keys() or any(z.read(k) != v for k, v in entries.items()):
                raise ValueError("压缩包文件校验失败")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", action="store_true", help="使用已下载的 RoyaleAPI 原表同时生成离线包")
    print(bundle() if parser.parse_args().bundle else export())
