"""Offline battle reference. IDs in this module are API IDs, never engine slots."""
from collections import Counter
from copy import deepcopy
from functools import lru_cache
import json
from math import isfinite
from pathlib import Path
import re

from . import levels

DATABASE = Path(__file__).resolve().parents[1] / "data" / "battle_cards.json"
FORMS = {"base": "基础", "ev1": "觉醒", "hero": "精英"}
TYPES = {"troop": "部队", "building": "建筑", "spell": "法术"}
METHODS = {
    "melee": "近战", "bomb_drop": "投弹", "projectile": "远程", "electric": "电击",
    "beam": "持续射线", "drill": "钻击", "impact": "撞击", "jump": "跳击",
    "release": "接触释放", "capture": "捕获", "blast": "范围爆炸", "waves": "多波范围",
    "rage": "狂暴增益和伤害", "summon": "召唤", "freeze": "冰冻", "copy": "复制上一张",
    "lightning": "多目标雷击", "stun": "眩晕", "damage_over_time": "持续伤害",
    "roll": "滚动击退", "pull": "范围牵引", "clone": "复制友军", "earthquake": "地震",
    "roll_summon": "滚动召唤", "drop": "延迟空投", "tiered": "分档伤害",
    "curse": "诅咒转化", "grounding": "缠绕落地",
}
PATTERNS = {
    "single": "单体", "multi": "多目标", "splash": "范围", "radial": "周身范围",
    "piercing": "穿透", "returning": "往返", "spread": "散射", "split": "分裂",
    "chain": "连锁", "ramp_damage": "递增伤害", "combo": "连击", "ramp_speed": "攻速递增",
    "summon": "召唤",
}
TARGETS = {"ground": "地面", "air": "空中", "building": "建筑", "tower": "塔",
           "ally_ground": "友方地面", "ally_air": "友方空中"}
MOVEMENT = {"fixed": "固定", "ground": "地面", "air": "飞行", "attached": "随载体"}
ROLES = {"deploy": "部署", "choice": "择一", "spawn": "产兵", "death": "阵亡",
         "ability": "技能", "spell": "法术生成", "rider": "搭载", "curse": "诅咒",
         "transform": "转形", "rebirth": "重生", "split": "分裂", "on_hit": "命中", "tower": "塔"}
PRIORITY = {"nearest_valid": "普通索敌", "buildings_only": "只打建筑和塔",
            "unsnared_first": "优先未被缠住的敌兵", "highest_hp": "生命值最高优先",
            "area": "范围内", "path": "沿路径", "location": "指定落点", "previous_card": "上一张可复制牌"}


def _normalize(key):
    return re.sub(r"[\s._-]", "", str(key)).casefold()


def _positive(value):
    return type(value) in (int, float) and isfinite(value) and value > 0


def _spell_ok(s):
    method = s["method"]
    if (method not in METHODS or s["priority"] not in PRIORITY
            or not set(s["targets"]) <= TARGETS.keys()
            or (not s["targets"] and method not in {"copy", "summon"})):
        return False
    if method != "copy" and not ("radius_tiles" in s or "travel_tiles" in s):
        return False
    for key in ("radius_tiles", "travel_tiles", "width_tiles", "projectile_tiles_s",
                "interval_s", "waves", "duration_s", "first_hit_s", "max_targets"):
        if key in s and not _positive(s[key]):
            return False
    if method == "tiered":
        if s["target_bands"] != ["1", "2-4", "5+"]:
            return False
        for key in ("damage_by_targets", "tower_damage_by_targets"):
            if len(s[key]) != len(s["target_bands"]) or not all(map(_positive, s[key])):
                return False
    return True


def _unit_ok(u):
    if (u["role"] not in ROLES or u["movement"] not in MOVEMENT or not _positive(u["hp"])
            or type(u["count"]) is not int or u["count"] <= 0):
        return False
    speed = u["move_tiles_s"]
    if u["movement"] == "attached":
        if speed is not None:
            return False
    elif (speed != 0 if u["movement"] == "fixed" else not _positive(speed)):
        return False
    if u["attack"] is None:
        return u["movement"] == "fixed" and "secondary_attack" not in u
    for key in ("attack", "secondary_attack"):
        if key not in u:
            continue
        a = u[key]
        if (a["method"] not in METHODS or a["pattern"] not in PATTERNS
                or not a["targets"] or not set(a["targets"]) <= TARGETS.keys()
                or a["priority"] not in PRIORITY or not isfinite(a["damage"]) or a["damage"] < 0
                or not _positive(a["range_tiles"]) or not _positive(u["sight_tiles"])
                or not 0 <= a.get("min_range_tiles", 0) < a["range_tiles"]
                or (a["method"] == "projectile" and "projectile_tiles_s" not in a)
                or not _positive(a.get("projectile_tiles_s", 1))):
            return False
        if (a["interval_s"] is not None if a.get("single_use") else not _positive(a["interval_s"])):
            return False
        if (a["priority"] == "buildings_only") != (a["targets"] == ["building", "tower"]):
            return False
    return True


def validate(db):
    """Reject broken or incomplete snapshots before exposing them to training."""
    if (db["schema"], db["region"]) != (1, "international"):
        raise ValueError("卡牌数据版本、地区或等级不匹配")
    levels.check_level(db["level"])
    names, sim, counts = {}, set(), Counter()
    for slug, card in db["cards"].items():
        try:
            if (type(card["id"]) is not int or card["id"] < 26000000 or card["type"] not in TYPES
                    or not card["rarity"] or "base" not in card["forms"]
                    or (card["cost"] is None) != ("cost_rule" in card)):
                raise ValueError("卡牌基本信息不完整")
            for alias in (slug, card["name_zh"], card["id"], card["name_en"], *card.get("aliases", [])):
                key = _normalize(alias)
                if not key or names.setdefault(key, slug) != slug:
                    raise ValueError(f"名称或 ID 冲突 {alias}")
            for form, profile in card["forms"].items():
                counts[form] += 1
                number = profile["sim_id"]
                if number is not None:
                    if type(number) is not int or number < 0 or number in sim:
                        raise ValueError(f"模拟器 ID 冲突 {number}")
                    sim.add(number)
                if form == "ev1" and (profile["cycles"] < 1 or not profile["evolution"]["description"]):
                    raise ValueError("缺少觉醒规则")
                if form == "hero" or card["rarity"] == "champion":
                    if profile["ability"]["cost"] <= 0 or profile["ability"]["uses"] < 1:
                        raise ValueError("缺少技能信息")
                if card["type"] == "spell":
                    if not _spell_ok(profile["spell"]):
                        raise ValueError("法术错误")
                elif not profile["units"]:
                    raise ValueError("缺少出场单位")
                for unit in profile["units"]:
                    if not _unit_ok(unit):
                        raise ValueError(f"单位属性异常 {unit['key']}")
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{slug} · {exc}") from exc
    if counts != {"base": 124, "ev1": 46, "hero": 18}:
        raise ValueError(f"12 月卡池不完整 {counts}")
    if (set(db["towers"]) != {"king", "princess", "dagger-duchess", "cannoneer", "royal-chef"}
            or not all(_unit_ok(row) for row in db["towers"].values())):
        raise ValueError("塔数据不完整")
    duchess = db["towers"]["dagger-duchess"]
    if (type(duchess.get("ammo")) is not int or duchess["ammo"] < 1
            or not _positive(duchess.get("recharge_s"))):
        raise ValueError("dagger-duchess · 飞刀储量或充能时间异常")
    chef = db["towers"]["royal-chef"]
    cooking = [chef.get(k) for k in ("cooking_while_idle_s", "cooking_one_idle_estimate_s",
                                     "cooking_while_attacking_s")]
    if (not _positive(chef.get("first_level_up_delay_s")) or not all(map(_positive, cooking))
            or not cooking[0] <= cooking[1] <= cooking[2]):
        raise ValueError("royal-chef · 煎饼开局延迟或充能时间异常")
    return names


@lru_cache(maxsize=6)
def _snapshot(level=11):
    if level == 11:
        db = json.loads(DATABASE.read_text("utf8"))
        if db["level"] != 11:
            raise ValueError("缺少 11 级原始参考表")
    else:
        db = levels.at_level(_snapshot()[0], level)
    return db, validate(db)


def load_catalog(level=11):
    """Return a caller-owned copy. A trial may edit its cards without affecting the next one."""
    return deepcopy(_snapshot(levels.check_level(level))[0])


def get_card(identifier, form="base", *, level=11):
    """Resolve a name, slug or API ID. Never silently substitute another form."""
    db, index = _snapshot(levels.check_level(level))
    slug = index.get(_normalize(identifier))
    if not slug:
        raise ValueError(f"未收录的卡牌 {identifier}")
    card = db["cards"][slug]
    if form not in card["forms"]:
        raise ValueError(f"{card['name_zh']} 没有 {form} 形态")
    common = {k: v for k, v in card.items() if k != "forms"}
    return deepcopy(dict(common, slug=slug, form=form, **card["forms"][form]))


def _attack_text(hit):
    if hit is None:
        return "无普攻"
    parts = [METHODS[hit["method"]] + PATTERNS.get(hit.get("pattern"), ""),
             PRIORITY[hit["priority"]]]
    if hit["targets"] and hit["priority"] != "buildings_only":
        parts.append("/".join(TARGETS[t] for t in hit["targets"]))
    if "range_tiles" in hit:
        low = f"{hit['min_range_tiles']:g}–" if "min_range_tiles" in hit else ""
        parts.append(f"射程 {low}{hit['range_tiles']:g} 格")
    if hit.get("single_use"):
        parts.append("一次性")
    if "waves" in hit:
        parts.append(f"{hit['waves']} 波")
    for key, label, unit in (("radius_tiles", "半径", " 格"), ("travel_tiles", "路径", " 格"),
                             ("width_tiles", "宽度", " 格"), ("windup_s", "前摇", " 秒"),
                             ("first_hit_s", "首次生效", " 秒"), ("delay_s", "延迟", " 秒"),
                             ("duration_s", "持续", " 秒"), ("max_targets", "最多目标", " 个"),
                             ("interval_s", "间隔", " 秒"), ("projectile_tiles_s", "弹速", " 格/秒"),
                             ("building_damage", "对建筑", ""), ("projectiles", "每次弹丸", " 枚"),
                             ("damage", "单次伤害", ""), ("tower_damage", "对塔", "")):
        if ((key == "interval_s" and "interval_sequence_s" in hit)
                or (key == "damage" and "damage_sequence" in hit)):
            continue
        if hit.get(key) is not None:
            parts.append(f"{label} {hit[key]:g}{unit}")
    for key, label, suffix in (("target_bands", "目标数", " 个"), ("damage_by_targets", "每波伤害", ""),
                               ("tower_damage_by_targets", "每波对塔", ""), ("damage_sequence", "伤害序列", ""),
                               ("interval_sequence_s", "间隔序列", " 秒"), ("threshold_hits", "切换命中数", "")):
        if key in hit:
            parts.append(label + " " + " / ".join(map(str, hit[key])) + suffix)
    return " · ".join(parts)


def describe(card):
    cost = {"previous_plus_one": "上一张＋1", "ground_3_air_6": "3/6"}.get(card.get("cost_rule"), card["cost"])
    print(f"{card['name_zh']} · {FORMS[card['form']]} · {TYPES[card['type']]} · {cost} 费 · {card['id']}")
    if card.get("notes"):
        print(card["notes"])
    if "spell" in card:
        print(_attack_text(card["spell"]))
    for u in card["units"]:
        move = MOVEMENT[u["movement"]]
        if u["move_tiles_s"]:
            move += f" {u['move_tiles_s']:g} 格/秒"
        if "sight_tiles" in u:
            move += f" · 索敌 {u['sight_tiles']:g} 格"
        if "spawn_interval_s" in u:
            move += f" · 每 {u['spawn_interval_s']:g} 秒一批"
        print(f"  {ROLES[u['role']]} · {u['name_zh']} ×{u['count']} · 生命 {u['hp']} · {move}")
        print("    " + _attack_text(u["attack"]))
        if "secondary_attack" in u:
            print("    副攻击 · " + _attack_text(u["secondary_attack"]))
        if "hook" in u:
            h = u["hook"]
            print(f"    钩索 {h['min_range_tiles']:g}–{h['range_tiles']:g} 格 · 钩速 {h['projectile_tiles_s']:g} 格/秒")
        if "dash" in u:
            d = u["dash"]
            print(f"    突进 {d['min_range_tiles']:g}–{d['range_tiles']:g} 格 · 伤害 {d['damage']}")
        if "charge" in u:
            c = u["charge"]
            print(f"    冲锋启动距离 {c['distance_tiles']:g} 格 · 冲锋伤害 {c['damage']}")
    if "evolution" in card:
        print(f"觉醒周期 {card['cycles']} · {card['evolution']['description']}")
    if "ability" in card:
        a = card["ability"]
        print(f"技能 {a['cost']} 费 · {a['uses']} 次 · {a['description']}")
    if card["sim_id"] is None:
        print("原 C++ 模拟器未登记此形态。")


def tower_charge_text(tower):
    if "ammo" in tower:
        count, seconds = tower["ammo"], tower["recharge_s"]
        return (f"最多储存 {count} 把飞刀。停火时每 {seconds:g} 秒恢复 1 把，"
                f"从空仓到满仓理论上需 {count * seconds:g} 秒。")
    if "first_level_up_delay_s" in tower:
        start, idle = tower["first_level_up_delay_s"], tower["cooking_while_idle_s"]
        return (f"开局 {start:g} 秒后开始充能，两塔共用进度。"
                f"双塔空闲时每张煎饼需 {idle:g} 秒，首张约在开局 {start + idle:g} 秒时充满。"
                f"仅一塔空闲时每张约需 {tower['cooking_one_idle_estimate_s']:g} 秒（推算），"
                f"双塔持续攻击时需 {tower['cooking_while_attacking_s']:g} 秒（公告值）。")
    return ""


def add_arguments(parser):
    parser.add_argument("query", nargs="?", help="卡牌或防御塔的中文名、英文名、短名或卡牌 API ID")
    parser.add_argument("--form", choices=FORMS, help="只查指定形态，单卡默认基础形态")
    parser.add_argument("--json", dest="as_json", action="store_true", help="输出结构化数据")
    parser.add_argument("--level", type=int, choices=levels.LEVELS, default=levels.DEFAULT,
                        help="卡牌或塔的等级，默认 16，统一等级联赛用 11")


def run(query=None, form=None, as_json=False, level=11):
    db, index = _snapshot(levels.check_level(level))
    # Prefer the card if a tower shares its slug (notably "princess").
    if query is not None and not form and _normalize(query) not in index:
        for slug, tower in db["towers"].items():
            names = (slug, tower["name_zh"], tower.get("name_en", slug), *tower.get("aliases", []))
            if _normalize(query) not in map(_normalize, names):
                continue
            if as_json:
                print(json.dumps(tower, ensure_ascii=False, indent=2, allow_nan=False))
            else:
                print(f"国际服 · {db['level']} 级 · 平衡调整 {db['balance_date']}")
                print(f"{tower['name_zh']} · 塔 · 生命 {tower['hp']}")
                if charge := tower_charge_text(tower):
                    print("充能 · " + charge)
                print("普攻 · " + _attack_text(tower["attack"]))
            return
    if query is not None:
        result = get_card(query, form or "base", level=level)
    elif form:
        result = [get_card(slug, form, level=level) for slug, card in db["cards"].items() if form in card["forms"]]
    else:
        result = db
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return
    print(f"国际服 · {db['level']} 级 · 平衡调整 {db['balance_date']}")
    if query is not None:
        describe(result)
    else:
        for label, title in FORMS.items():
            if not form or form == label:
                names = [row["name_zh"] for row in db["cards"].values() if label in row["forms"]]
                print(f"{title} {len(names)} 张\n" + "、".join(names))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    add_arguments(parser)
    try:
        run(**vars(parser.parse_args()))
    except ValueError as exc:
        parser.error(str(exc))
