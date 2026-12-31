"""Collect and compare RoyaleAPI's public static reference. No account or API token."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

from card_catalog import OLD
from hog_engine.cards import MOVEMENT, TARGETS, TYPES, load_catalog
from recent import ROOT, download

CACHE = ROOT / "output/cards/royaleapi"
HASHES = ROOT / "data/royaleapi_sha256.json"
URL = OLD.rsplit("/", 1)[0]
LABELS = {"cost": "费用", "type": "卡牌类型", "movement": "移动类型", "move_tiles_s": "移速（格/秒）",
          "range_tiles": "攻击距离（格）", "sight_tiles": "索敌距离（格）", "interval_s": "攻击间隔（秒）",
          "targets": "目标", "projectile_tiles_s": "弹速（格/秒）", "radius_tiles": "作用半径（格）",
          "travel_tiles": "路径（格）"}


def collect(cache=CACHE, *, fetch=False):
    """Keep the exact 15 published JSON files. Download only on explicit request."""
    files = {}
    for name, digest in json.loads(HASHES.read_text("utf8")).items():
        path = cache / f"{name}.json"
        if fetch:
            raw = download(f"{URL}/{path.name}", 4_000_000, sha=digest)
        else:
            raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"RoyaleAPI 文件校验失败 {path}")
        files[name] = json.loads(raw)
        if fetch:
            cache.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".partial")
            tmp.write_bytes(raw)
            tmp.replace(path)
    for key, rows in files["cards_stats"].items():
        if rows != files[f"cards_stats_{key}"]:
            raise ValueError(f"汇总属性与分表不一致 {key}")
    return files


def _fields(old, current, tables):
    """Compare like units only. Never compare base HP/damage across different level scales."""
    orig = {"type": old["type"].lower()}
    now = {"type": current["type"]}
    if current["cost"] is not None:
        orig["cost"], now["cost"] = old["elixir"], current["cost"]
    profile = current["forms"]["base"]
    key = old["sc_key"]
    if orig["type"] == "spell":
        spell = profile["spell"]
        area = tables["spell"].get("RoyalDeliveryArea" if key == "RoyalDelivery" else key)
        p = tables["projectile"].get(key + "ProjectileRolling") or tables["projectile"].get(key + "Spell")
        if area and area.get("radius"):
            orig["radius_tiles"] = area["radius"] / 1000
        if p:
            orig["projectile_tiles_s"] = p["speed"] / 50
            if p.get("projectile_range"):
                orig["travel_tiles"] = p["projectile_range"] / 1000
            # An arrow's individual impact radius is not the radius of the whole volley.
            if key in ("Fireball", "Rocket", "Snowball") and p.get("radius"):
                orig["radius_tiles"] = p["radius"] / 1000
        now.update(spell)
    else:
        if orig["type"] == "building":
            unit = tables["building"][key.replace(" ", "")]
        else:
            name = "HealSpirit" if key == "Heal" else tables["troop"][key]["summon_character"]
            unit = tables["characters"][name]
        first = profile["units"][0]
        orig.update(movement="fixed" if orig["type"] == "building" else
                    "air" if unit["flying_height"] else "ground", move_tiles_s=unit["speed"] / 50)
        now.update(first)
        if first["attack"] and unit["range"] and unit["hit_speed"] and orig["type"] == now["type"]:
            targets = ["building", "tower"] if unit["target_only_buildings"] else (
                ["ground", "air", "building", "tower"] if unit["attacks_air"] else ["ground", "building", "tower"])
            orig.update(targets=targets, range_tiles=unit["range"] / 1000, sight_tiles=unit["sight_range"] / 1000)
            hit = first["attack"]
            if hit.get("interval_s") and not hit.get("return_s"):
                orig["interval_s"] = unit["hit_speed"] / 1000
            projectile = tables["projectile"].get(unit.get("projectile"))
            if projectile and projectile.get("speed"):
                orig["projectile_tiles_s"] = projectile["speed"] / 50
            now.update(hit)
    return {k: [v, now[k]] for k, v in orig.items() if k in now}


def compare(files):
    db = load_catalog()
    cards = db["cards"]
    legacy = {row["key"]: row for row in files["cards"]}
    names = {row["key"]: row["_lang"]["name"]["cn"] for row in files["cards_i18n"]}
    tables = {k: {r["name"]: r for r in rows if r["name"]} for k, rows in files["cards_stats"].items()}
    comparisons, changes = {}, {}
    for slug in sorted(cards.keys() & legacy.keys()):
        old, current = legacy[slug], cards[slug]
        if (old["id"] != current["id"] or old["sc_key"] != current["source_key"]
                or names[slug] not in [current["name_zh"], *current.get("aliases", [])]):
            raise ValueError(f"RoyaleAPI 标识或中文名不一致 {slug}")
        pairs = comparisons[slug] = _fields(old, current, tables)
        diff = {k: values for k, values in pairs.items() if values[0] != values[1]}
        if diff:
            changes[slug] = diff
    return dict(source=URL, published=db["sources"]["royaleapi"]["as_of"],
                current_balance=db["balance_date"], historical_only=True, files=len(files),
                rows={k: len(v) for k, v in files.items()}, matched_ids=len(legacy.keys() & cards.keys()),
                missing=sorted(cards.keys() - legacy.keys()), extra=sorted(legacy.keys() - cards.keys()),
                old_evolutions=sum(bool(row["is_evolved"]) for row in files["cards_evo"]),
                compared_fields=list(LABELS), comparisons=comparisons, changes=changes)


def localized_pairs(report, slug):
    """Present the same values in the offline page and the spreadsheet."""
    def display(value):
        if isinstance(value, list):
            return "、".join(TARGETS[t] for t in value)
        return TYPES.get(value, MOVEMENT.get(value, value))

    return {LABELS[k]: [display(v) for v in pair] for k, pair in report["comparisons"].get(slug, {}).items()}


def write_report(report, dest):
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "royaleapi_comparison.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", "utf8")
    with (dest / "royaleapi_comparison.csv").open("w", newline="", encoding="utf-8-sig") as fp:
        writer = csv.writer(fp)
        writer.writerow(["卡牌 ID", "名称", "标准名", "旧表覆盖", "差异字段",
                         f"RoyaleAPI {report['published']}", f"国际服 {report['current_balance']}", "实际核对字段"])
        for slug, card in load_catalog()["cards"].items():
            prefix = [card["id"], card["name_zh"], slug]
            pairs = localized_pairs(report, slug)
            checked = "、".join(pairs)
            if slug in report["missing"]:
                writer.writerow(prefix + ["未收录", "", "", "", ""])
            elif slug not in report["changes"]:
                writer.writerow(prefix + ["已匹配", "可比字段无差异", "", "", checked])
            else:
                for field in report["changes"][slug]:
                    label = LABELS[field]
                    writer.writerow(prefix + ["已匹配", label, *pairs[label], checked])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="联网下载并校验 15 份公开卡牌数据")
    args = parser.parse_args()
    try:
        report = compare(collect(fetch=args.download))
        write_report(report, CACHE.parent)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"RoyaleAPI · {report['files']} 份文件 · 匹配 {report['matched_ids']} 张 · "
          f"未收录 {len(report['missing'])} 张 · 可比字段有差异 {len(report['changes'])} 张")
    print(CACHE.parent / "royaleapi_comparison.csv")
