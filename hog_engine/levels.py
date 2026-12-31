"""Level curves for the frozen December reference, independent of the training runtime."""
from copy import deepcopy

LEVELS = range(11, 17)
DEFAULT = 16
# RoyaleSim 55e3173, rarities.Common.multiplier_percent_by_level. A card's
# rarity constrains its unlock level, not the unit's unified stat curve.
POWER = (256, 281, 309, 339, 372, 409)
# Tower base HP, damage and whether the attack follows the unit curve.
TOWERS = {"king": (2400, 50, False), "princess": (1400, 50, False),
          "royal-chef": (1240, 50, False), "cannoneer": (1200, 125, True),
          "dagger-duchess": (1270, 42, True)}
# These hits use ceil(final_damage * share / 100). Other tower hits
# (e.g. poison, earthquake, zap) have their own integer base stat.
CROWN = {"arrows": 20, "fireball": 23, "rocket": 23, "the-log": 13, "giant-snowball": 25,
         "lightning": 25, "miner": 20, "lumberjack": 50, "balloon": 10, "bowler": 50,
         "goblin-machine": 50}
STATS = {"hp", "shield_hp", "snowman_hp", "damage", "tower_damage", "building_damage",
         "power_shot_damage", "heal_per_skeleton",
         "first_charge_damage", "next_charge_damage", "subsequent_damage", "landing_damage",
         "decoy_damage", "max_damage", "charge_damage", "death_damage"}
SERIES = {"damage_sequence", "damage_by_targets", "tower_damage_by_targets"}


def check_level(level):
    if type(level) is not int or level not in LEVELS:
        raise ValueError("等级必须为 11 至 16 的整数")
    return level


def tower_percent(level, king_hp=False):
    pct = 100
    for n in range(2, level + 1):
        rate = 10 if n > 9 else (7 if king_hp else 8)
        pct = pct * (100 + rate) // 100
    return pct


def _stat(value, power):
    # floor(base * 2.56) is injective for nonnegative integer base.
    # Check the round trip before scaling, never multiply rounded 11-level HP.
    base = (value * 100 + 255) // 256
    if base * 256 // 100 != value:
        raise ValueError(f"无法还原 11 级整数基值 {value}")
    return base * power // 100


def _scale(obj, slug, power):
    if isinstance(obj, list):
        for child in obj:
            _scale(child, slug, power)
    if not isinstance(obj, dict):
        return
    share = CROWN.get(slug) if "tower_damage" in obj else None
    if share and (obj["damage"] * share + 99) // 100 != obj["tower_damage"]:
        raise ValueError(f"{slug} 对塔倍率与参考表不符")
    for key, value in obj.items():
        if key == "tower_damage" and share:
            continue
        if key in SERIES:
            obj[key] = [_stat(x, power) for x in value]
        elif key in STATS:
            obj[key] = _stat(value, power)
        elif isinstance(value, (list, dict)):
            _scale(value, slug, power)
    if share:
        obj["tower_damage"] = (obj["damage"] * share + 99) // 100
    if obj.get("method") == "spin_chain":
        obj["damage_per_s"] = obj["damage"] * 4
    if slug == "witch" and "evolution" in obj:
        # Witch_EV1_Heal_Buff.allowed_over_heal_pct is applied to scaled HP.
        obj["evolution"]["max_hp"] = obj["units"][0]["hp"] * 173 // 100


def at_level(reference, level):
    check_level(level)
    if reference["level"] != 11:
        raise ValueError("等级换算必须从 11 级原始表开始")
    db = deepcopy(reference)
    if level == 11:
        return db
    power = POWER[level - 11]
    for slug, card in db["cards"].items():
        _scale(card["forms"], slug, power)
    for slug, tower in db["towers"].items():
        hp, dmg, use_card = TOWERS[slug]
        tower["hp"] = hp * tower_percent(level, slug == "king") // 100
        tower["attack"]["damage"] = dmg * (power if use_card else tower_percent(level)) // 100
    db["level"] = level
    return db
