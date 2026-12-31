"""Publish a small, attributable slice of the supplied package for this defence."""
import csv
import hashlib
import json
from pathlib import Path
import tomllib
import zipfile


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "output/hog_engine/null_royale_1228"
LOGIC = "assets/csv_logic/"
CHARS = LOGIC + "characters/"
TILEMAP = "assets/tilemaps/tilemap.csv"

# CSV group, spell, TOML filename, TOML table. The order follows deck.json.
CARDS = {
    "hog-rider": ("characters", "HogRider", "hogrider", "CHARACTER"),
    "musketeer": ("characters", "Musketeer", "musketeer", "CHARACTER"),
    "ice-golem": ("characters", "IceGolemite", "icegolemite", "CHARACTER"),
    "cannon": ("buildings", "Cannon", "cannon", "BUILDING"),
    "skeletons": ("characters", "Skeletons", "skeleton", "CHARACTER"),
    "ice-spirit": ("characters", "IceSpirits", "icespirits", "CHARACTER"),
    "fireball": ("other", "Fireball", "fireballspell", "PROJECTILE"),
    "the-log": ("other", "Log", "logprojectile", "PROJECTILE"),
}


def read_json(path):
    return json.loads(path.read_bytes())


def publish_sources():
    """Keep decoded bytes intact. Check both digests against the local source."""
    folder = OUT / "decoded_text"
    manifest = {v["relative_path"]: v for v in read_json(folder / "manifest.json")["records"]}
    deck = read_json(ROOT / "deck.json")["cards"]
    assert list(CARDS) == list(deck)
    sources = {TILEMAP, LOGIC + "rarities.csv", LOGIC + "characters_evo.toml",
               LOGIC + "character_buffs_evo.toml", LOGIC + "decos.csv",
               "assets/locations/training_arena.csv"}
    sources.update(LOGIC + "spells_" + key + ".csv" for key in
                   ("buildings", "characters", "other", "evolved", "hero_form"))
    related = ["royalgiant", "princesstower", "king_tower", "cannon_ev1",
               "hero_form/musketeer_hero", "hero_form/musketeer_hero_spell"]
    sources.update(CHARS + name + ".toml" for name in related + [c[2] for c in CARDS.values()])
    entries = {}
    with zipfile.ZipFile(ROOT / "user-provided/nulls-royale.apk") as apk:
        for name in sorted(sources):
            row = manifest[name]
            raw = apk.read(name)
            decoded = (folder / name).read_bytes()
            assert hashlib.sha256(raw).hexdigest() == row["source_sha256"], name
            assert hashlib.sha256(decoded).hexdigest() == row["decoded_sha256"], name
            entries[name] = row

    def config(name):
        return tomllib.loads((folder / name).read_text("utf-8-sig").rstrip("\0"))

    def spell(group, key):
        name = LOGIC + "spells_" + group + ".csv"
        with (folder / name).open(encoding="utf-8-sig", newline="") as f:
            (line, row), = [(i, r) for i, r in enumerate(csv.DictReader(f), 2) if r["Name"] == key]
        return dict(csv=name, record=line, name=key, cost=int(row["ManaCost"]),
                    unit=row.get("SummonCharacter") or row.get("Projectile"))

    def card(group, name, stem, section):
        data = spell(group, name)
        path = CHARS + stem + ".toml"
        assert data["unit"] in config(path)[section]
        return dict(data, file=path, section=section + "." + data["unit"])

    cards = {slug: card(*ref) for slug, ref in CARDS.items()}
    for slug, entry in cards.items():
        entry["label"], cost = deck[slug]
        assert entry["cost"] == cost
    enemy = card("characters", "RoyalGiant", "royalgiant", "CHARACTER")
    assert enemy["cost"] == 6
    hero = spell("hero_form", "Musketeer_hero")
    hero_spell = CHARS + "hero_form/musketeer_hero_spell.toml"
    override = config(hero_spell)["SPELL_HERO"][hero["name"]]
    assert hero["unit"] == "Musketeer" and override["SummonCharacter"] == "MusketeerHero"
    assert hero["cost"] == override["ManaCost"] == cards["musketeer"]["cost"]
    hero_file = CHARS + "hero_form/musketeer_hero.toml"
    ext = config(hero_file)["EXT"][override["SummonCharacter"]]
    assert ext["Base"] == cards["musketeer"]["section"]
    assert ext["PrefabAsset"] == read_json(OUT / "audit/bindings/index.json")["prefab"]
    hero.update(specialized_spell=hero_spell, specialized_unit=override["SummonCharacter"],
                file=hero_file, prefab=ext["PrefabAsset"])
    cannon = card("evolved", "Cannon_EV1", "cannon_ev1", "EXT")
    skel = spell("evolved", "Skeletons_EV1")
    skel["file"] = LOGIC + "characters_evo.toml"
    assert config(skel["file"])[skel["unit"]]["Base"] == cards["skeletons"]["unit"]
    assert (skel["cost"], cannon["cost"]) == (cards["skeletons"]["cost"], cards["cannon"]["cost"])
    audit = read_json(OUT / "audit/audit.json")
    assert all(unit["source"] in sources for unit in audit["units"].values())
    data = dict(apk_sha256=audit["text"]["apk_sha256"], deck=cards, enemy=enemy, tilemap=TILEMAP,
                variants=dict(musketeer=hero, cannon=cannon, skeletons=skel), sources=entries,
                note="保留原表中的不同引用。CSV 记录从表头算起。模拟器使用自身数值表，精英火枪手单位名与专用 TOML 一致。"
                     "相关摘录用于核查静态参数，不包含完整运行时、所有依赖或客户端执行顺序。")
    name = "audit/defense-sources.json"
    (OUT / name).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", "utf-8")
    return [name] + ["decoded_text/" + k for k in entries]


def publish_index():
    results = read_json(OUT / "audit/lane-results.json")
    assert len(results) == 24
    rows = []
    for cell, direction in [(3, "左桥"), (8, "中路偏左"), (14, "右桥")]:
        for gun, label in [(19, "左前"), (20, "左后"), (22, "右前"), (23, "右后")]:
            a, b = [results[f"lane-{cell}-{gun}-{musk}"] for musk in (8, 11)]
            assert a["paired"] and b["paired"] and a["placements"][:2] == b["placements"][:2]
            assert all(sum(p["cost"] for p in run["placements"] if not p["side"]) == 7
                       for run in (a, b))
            href = f'battle.html?view=lane&amp;lane={cell}&amp;gun={gun}'
            cols = "".join(f'<td>{r["loss"]:,} <span>/ {r["enemy_tower_loss"]:,}</span></td>'
                           for r in (a, b))
            rows.append(f'<tr><th scope="row">{direction}</th><td>{label}</td>{cols}'
                        f'<td><a href="{href}" aria-label="{direction}进攻，{label}炮位回放">回放 ↗</a></td></tr>')
    template = Path(__file__).with_name("index.html").read_text("utf-8")
    assert template.count("__PAIRS__") == 1
    (OUT / "index.html").write_text(template.replace("__PAIRS__", "\n".join(rows)), "utf-8")
    print("PASS offline index, 12 paired routes")


if __name__ == "__main__":
    print("Published", len(publish_sources()) - 1, "decoded sources")
    publish_index()
