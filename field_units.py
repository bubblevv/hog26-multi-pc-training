"""Offline tile detector for the 2.6 observer. No screen or device I/O."""
from dataclasses import dataclass, replace
from hashlib import file_digest
from pathlib import Path
import math

import cv2
import numpy as np
from arena import ROOT

# Channel order of PBatch23888/clashroyale units_tiles.onnx, revision f485dc2d.
# The two channels for each unit are friendly, enemy, in that order.
MODEL_HASH = "65600908b448a72d94d470b234868105a3425059bbaddb365b7976d71f7d3c67"
MODEL_PATHS = tuple(ROOT / ".lib" / folder / "units_tiles.onnx"
                    for folder in ("field_vision", "cr_dec"))
LABELS = """
archer archer_queen balloon bandit barbarian barbarian_hut bat battle_healer
battle_ram bomb_tower bomber bowler brawler cannon cannon_cart dark_prince
dart_goblin electro_dragon electro_giant electro_spirit electro_wizard
elite_barbarian elixir_collector elixir_golem_large elixir_golem_medium
elixir_golem_small executioner fire_spirit firecracker fisherman flying_machine
furnace giant giant_skeleton giant_snowball goblin goblin_cage goblin_drill
goblin_hut golden_knight golem golemite guard heal_spirit hog hog_rider
baby_dragon hunter ice_golem ice_spirit ice_wizard inferno_dragon inferno_tower
knight lava_hound lava_pup little_prince lumberjack magic_archer mega_knight
mega_minion mighty_miner miner minion minipekka monk mortar mother_witch
musketeer night_witch pekka phoenix_egg phoenix_large phoenix_small prince
princess ram_rider rascal_boy rascal_girl royal_ghost royal_giant royal_guardian
royal_hog royal_recruit skeleton skeleton_dragon skeleton_king sparky spear_goblin
tesla tombstone valkyrie wall_breaker witch wizard x_bow zappy berserker
boss_bandit goblin_demolisher goblin_giant goblin_machine goblinstein
goblinstein_doctor rune_giant skeleton_barrel spirit_empress
spirit_empress_mounted suspicious_bush bomb
""".split()

GROUND, AIR, BUILDING = range(3)
FLYING = frozenset("""
baby_dragon balloon bat electro_dragon flying_machine inferno_dragon lava_hound
lava_pup mega_minion minion phoenix_large phoenix_small skeleton_barrel
skeleton_dragon spirit_empress_mounted
""".split())
BUILDINGS = frozenset("""
barbarian_hut bomb_tower cannon elixir_collector goblin_cage goblin_drill
goblin_hut inferno_tower mortar tesla tombstone x_bow
""".split())
# Neither spells nor delayed death effects are targets. The model does not
# distinguish a rolling Cannon Cart from its immobilised form.
INVALID = frozenset(("giant_snowball", "bomb"))
UNCERTAIN = frozenset(("cannon_cart", "phoenix_egg"))
# Optional, only for a seat known to be the classic Hog 2.6 deck. TV replays
# can show any two decks and must not be forced into this roster.
HOG26_UNITS = frozenset(("hog_rider", "musketeer", "ice_golem", "cannon",
                         "skeleton", "ice_spirit"))
# Multiple different cards can spawn e.g. a skeleton. Never invent its parent.
PARENTS = {
    "archer": "archers", "barbarian": None, "bat": None, "brawler": "goblin_cage",
    "elite_barbarian": "elite_barbarians", "elixir_golem_large": "elixir_golem",
    "elixir_golem_medium": "elixir_golem", "elixir_golem_small": "elixir_golem",
    "goblin": None, "goblinstein_doctor": "goblinstein", "golemite": "golem",
    "guard": "guards", "hog": "mother_witch", "lava_pup": "lava_hound",
    "minion": None, "phoenix_egg": "phoenix", "phoenix_large": "phoenix",
    "phoenix_small": "phoenix", "rascal_boy": "rascals", "rascal_girl": "rascals",
    "royal_guardian": "little_prince", "royal_hog": "royal_hogs",
    "royal_recruit": None, "skeleton": None, "skeleton_dragon": "skeleton_dragons",
    "spear_goblin": None, "spirit_empress_mounted": "spirit_empress",
    "wall_breaker": "wall_breakers", "zappy": "zappies",
}

# Level-1 base HP from the local Dec game_data.json, in detector order.
# Scale to the worker's level 11. This is a prior, not HP OCR.
BASE_HP = (
    119,391,655,354,280,455,32,750,378,530,119,813,438,322,707,469,102,410,1544,84,
    279,524,418,613,298,141,500,84,119,340,240,284,1550,1313,0,79,305,513,461,703,
    2000,406,32,84,246,663,450,346,480,84,269,506,683,690,1399,84,273,501,207,1560,
    327,879,473,90,543,865,535,207,282,354,1469,124,411,411,750,102,690,716,102,
    450,1236,625,327,214,32,219,898,567,52,462,207,745,129,328,295,625,207,
    350,1025,508,1215,885,875,282,1100,208,438,438,32,0,
)


@dataclass(frozen=True)
class Unit:
    team: int
    x: float
    y: float
    hp: int
    kind: int | None
    name: str | None
    card: str | None
    layer: str
    confidence: float
    source: str = "onnx"
    # There are no evolution or hero channels in this detector.
    form: str = "unknown"

    def marker(self):
        if self.kind is not None:
            return [self.team, self.x, self.y, self.hp, self.kind]


class UnitHistory:
    """Optional one-sided temporal check for uniformly sampled replay frames.

    Use one instance per match. A match supplies evidence for a current
    detection only. It never fills in an absent body or creates a play event.
    """
    def __init__(self):
        self._frame = -1
        self._previous = []

    def update(self, frame, board_visible, units):
        if type(frame) is not int or frame <= self._frame:
            raise ValueError("Expected strictly increasing frame numbers")
        self._frame = frame
        if not board_visible:
            self._previous.clear()
            return []
        current = list(units)
        old = [(n,u) for n,u in self._previous if frame-n <= 2]
        matches = []
        for i,u in enumerate(current):
            if u.kind is None or u.name is None:
                continue
            for j,(n,v) in enumerate(old):
                if (u.team,u.name,u.kind) != (v.team,v.name,v.kind):
                    continue
                distance = math.hypot(u.x-v.x,u.y-v.y)
                if distance <= (.65 if u.kind==BUILDING else 1.8*(frame-n)):
                    matches.append((frame-n,distance,i,j))
        supported, used = set(), set()
        for _,_,i,j in sorted(matches):
            if i not in supported and j not in used:
                supported.add(i)
                used.add(j)
        self._previous = [pair for j,pair in enumerate(old) if j not in used and frame-pair[0]<2]
        self._previous.extend((frame,u) for u in current if u.kind is not None and u.name is not None)
        return [u if u.kind is None or u.confidence >= .75 or i in supported else
                replace(u, kind=None, layer="unknown", name=None, card=None,
                        form="unknown", source="unconfirmed") for i,u in enumerate(current)]


def decode(probs, offsets, threshold=.40):
    """Convert half-tile cells into the engine's center-based 18 x 34 grid."""
    if probs.shape != (1, 220, 64, 36) or offsets.shape != (1, 2, 64, 36):
        raise ValueError("unexpected unit detector output dimensions")
    if not 0 < threshold <= 1:
        raise ValueError("threshold must be in (0, 1]")
    cells = np.argwhere(probs[0] >= threshold)
    candidates = []
    for channel, row, col in cells:
        i, team = divmod(int(channel), 2)
        name = LABELS[i]
        score = float(probs[0, channel, row, col])
        if name in INVALID or not score <= 1:
            continue
        dr, dc = map(float, offsets[0, :, row, col])
        # Model row zero is at the enemy end. The engine adds a tile of
        # padding at each end, with the river at y=16.5.
        x = (int(col) + dc) / 2 - .5
        y = 32.5 - (int(row) + dr) / 2
        if not (-.5 <= x <= 17.5 and .5 <= y <= 32.5):
            continue
        kind = (None if name in UNCERTAIN else AIR if name in FLYING
                else BUILDING if name in BUILDINGS else GROUND)
        layer = "unknown" if kind is None else ("ground", "air", "building")[kind]
        card = PARENTS.get(name, name)
        if card:
            card = "mini-pekka" if card == "minipekka" else card.replace("_", "-")
        candidates.append(Unit(team, round(min(17, max(0, x)), 2), round(y, 2),
                               BASE_HP[i]*256//100, kind, name, card,
                               layer, round(score, 4)))
    result = []
    for u in sorted(candidates, key=lambda a: -a.confidence):
        # A ground troop can stand directly under a flyer. Swarm members
        # occupy separate feet, whereas adjacent cells can vote for one foot.
        if any(u.team == a.team and (u.kind == AIR) == (a.kind == AIR)
               and math.hypot(u.x-a.x, u.y-a.y) < .60 for a in result):
            continue
        result.append(u)
        if len(result) == 100:
            break
    return result


def confirm(candidates, badges, rosters=None):
    """Keep weak hypotheses for inspection, never cast them to ground."""
    result = []
    for u in candidates:
        if rosters and u.team in rosters and u.name not in rosters[u.team]:
            result.append(replace(u, kind=None, layer="unknown", name=None, card=None,
                                  source="outside_roster"))
            continue
        # Adjacent team channels can fire at the very same foot. Do not
        # assign a contested unit to either team without a clear margin.
        contested = any(a.team != u.team and a.name == u.name and
                        a.confidence + .12 >= u.confidence and
                        math.hypot(a.x-u.x, a.y-u.y) < .35 for a in candidates)
        # Spell effects and frozen towers frequently resemble flyers. Ask
        # for a strong response or a raised badge on the same team.
        high_badge = u.kind == AIR and any(
            a.team == u.team and abs(a.x-u.x) <= .85 and 1.45 <= a.y-u.y <= 3.5
            for a in badges)
        minimum = (.75 if u.kind == AIR and not high_badge else
                   .55 if u.kind == AIR else .45 if u.kind == BUILDING else .50)
        if contested or u.confidence < minimum:
            u = replace(u, kind=None, layer="unknown", name=None, card=None,
                        source="ambiguous" if contested else "low_confidence")
        result.append(u)
    return result


class UnitDetector:
    def __init__(self, path=None):
        self.path = (Path(path) if path is not None else
                     next((p for p in MODEL_PATHS if p.is_file()), MODEL_PATHS[0]))
        self.session = None
        self.error = None
        if not self.path.is_file():
            self.error = f"model unavailable: {self.path}"
            return
        try:
            import onnxruntime as ort
        except ImportError as e:
            self.error = str(e)
            return
        with self.path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != MODEL_HASH:
                self.error = "unrecognised detector revision, channel labels unavailable"
                return
        options = ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.session = ort.InferenceSession(str(self.path), options,
                                           providers=["CPUExecutionProvider"])

    def detect(self, im, board):
        if self.session is None or board is None:
            return []
        # Standard model view has 16.64 px per column and river at (176,260).
        # Re-anchor from the visible tower rows to handle the shifted TV HUD.
        scale = 16.64 * 11 / board.span
        river = board.model_river
        matrix = np.float32([[scale, 0, 176-board.center*scale],
                             [0, scale, 260-river*scale]])
        rgb = cv2.cvtColor(cv2.warpAffine(im, matrix, (352, 480)), cv2.COLOR_BGR2RGB)
        probs, offsets = self.session.run(["tile_probs", "foot_offsets"], {"images": rgb[None]})
        return decode(probs, offsets)
