"""2.6 Hog matches on the local headless Daybreak probe's ordinary observation API."""
import json
import numpy as np

from daybreak_check import LOCATION, request
from . import learning
from .env import FRAME, MOVES, TILES
from .features import INPUTS, ORDER, OPPONENT, encode


# In features.ORDER. These are native global IDs, not classic simulator indices.
HOG = (26000021, 26000014, 26000038, 27000000, 26000010, 26000030, 28000000, 28000011)
ENEMY = {c: OPPONENT[key] for c, key in zip(HOG, ORDER)}
ENEMY.update({26000000: 0, 26000003: 2, 26000018: 5, 26000024: 18, 26000005: 41,
              26000015: 44, 26000007: 71, 26000084: 75, 28000015: 101})
DECKS = {
    "mirror": HOG,
    "giant": (26000003, 26000018, 26000001, 26000000, 26000005, 28000001, 28000000, 26000014),
    "royal-giant": (26000024, 26000044, 26000061, 26000050, 26000010, 26000084, 28000000, 28000011),
    "graveyard": (28000010, 28000009, 26000000, 26000015, 26000023, 27000009, 28000012, 28000015),
}
START = 90
STRIDE = 10  # native clock 20 Hz, one decision every 0.5 seconds
TIEBREAK = 6000


def point(action, seat):
    x, y = TILES.reshape(-1, 2)[action - 1]
    y = int(y) * 1000 - 500
    return int(x) * 1000 + 500, 32000 - y if seat else y


def towers(state, seat):
    hp = np.zeros(6, dtype="f4")
    for o in state["objects"]:
        if o["cardId"] != -1 or not o["maxHp"] or o["x"] not in (9000, 3500, 14500):
            continue
        column = (9000, 3500, 14500).index(o["x"])
        y = 32000 - o["y"] if o["owner"] else o["y"]
        if y != (6500 if column else 3000):
            continue
        slot = 3 * (o["owner"] != seat) + column
        hp[slot] = max(0, o["hp"]) / o["maxHp"] * (3584 if column else 6144)
    return hp


def frame(state, seat, events):
    """Only one hand, public tower/unit state and confirmed plays enter the policy."""
    f = np.zeros((), FRAME)
    tick = state["tick"]
    p = state["players"][seat]
    hist = f["history"]
    hist[0] = (tick - START) / 2
    hist[5], hist[7], hist[8] = -1000, -1, -1000
    recent = 0
    for when, owner, card, x in reversed(events):
        if owner == seat and recent < 4:
            if not recent:
                hist[5:7] = ((when - START) / 2, x // 1000)
            recent += 1
            hist[recent] = HOG.index(card) + 1
        elif owner != seat and hist[8] < 0:
            hist[7:] = (ENEMY.get(card, -2), (when - START) / 2, x // 1000)
        if recent == 4 and hist[8] >= 0:
            break
    f["hp"] = towers(state, seat)
    f["elixir"] = p["elixirRaw"] / 10000
    f["next"][HOG.index(p["nextCard"]["cardId"])] = 1
    f["mask"][0] = 1
    for c in p["hand"]:
        index = HOG.index(c["cardId"])
        f["hand"][index] = 1
        if c["cost"] * 10000 <= p["elixirRaw"] and hist[0] - hist[5] >= 10 and tick < TIEBREAK:
            f["mask"][1 + 6 * index:7 + 6 * index] = 1
    for o in state["objects"]:
        card = o["cardId"]
        if not 26000000 <= card < 28000000 or not o["hp"] or o["hp"] < 0:
            continue
        x = o["x"]
        y = (32000 - o["y"] if seat else o["y"]) / 1000 + 1
        lane = f["lanes"][int(x >= 9000)]
        hp = min(1.5, o["hp"] / 600)
        building = card >= 27000000
        if o["owner"] == seat:
            lane[0 if building else 1 if y < 16.5 else 2] += hp
            if building:
                for a in range(19, 25):
                    cx, cy = point(a, seat)
                    if abs(x - cx) < 3000 and abs(o["y"] - cy) < 3000:
                        f["mask"][a] = 0
        elif building:
            lane[3] += hp
        else:
            lane[4] += hp
            if y <= 21:
                if card in (26000005, 26000015):
                    lane[5] += hp
                lane[6] += .2
                lane[7] = max(lane[7], (22 - y) / 16)
    # Soft prior in the same 49-action space. No access to the other hand.
    threat = f["lanes"][:, 7]
    lane = int(threat.argmax())
    if threat[lane] > .12:
        choices = [1, 5, 6] if f["lanes"][lane, 5] else [3, 1, 4, 5, 7, 2]
        f["priority"] = 1.0
    elif f["elixir"] >= 6:
        lane = int(f["hp"][4] > f["hp"][5])
        if not f["hp"][4 + lane]:
            lane = 1 - lane
        choices = [0, 2, 5, 4, 1, 6, 7]
    else:
        choices = []
    for index in choices:
        action = 1 + index * 6 + lane * 3 + (1, 1, 0, 0, 1, 0, 0, 0)[index]
        if f["mask"][action]:
            f["guide"] = action
            break
    return f


def confirmed(before, after, card):
    cost = next(c["cost"] for c in before["hand"] if c["cardId"] == card)
    # At most 0.54 elixir regenerates in a half-second, even in triple elixir.
    spent = before["elixirRaw"] - after["elixirRaw"]
    return (card not in {c["cardId"] for c in after["hand"]}
            and after["cycle"][-1]["cardId"] == card
            and cost * 10000 - 6000 <= spent <= cost * 10000)


def validate(state, generation, tick):
    if (state["generation"] != generation or state["tick"] != tick or state.get("truncated", True)
            or [p["owner"] for p in state["players"]] != [0, 1]
            or state.get("queuedCommands", 0)):
        raise RuntimeError(f"Stale or incomplete native observation at tick {tick}")


def decide(state, seat, events, actor, rng):
    view = frame(state, seat, events)
    x, bias = encode(view.reshape(1))
    logits = learning.forward(actor, x)[0] + bias
    logp = learning.log_probs(logits)
    action = int(logits.argmax() if rng is None else learning.sample(logp, rng)[0])
    move = (HOG[(action-1)//6], *point(action, seat)) if action else None
    return move, (x[0], bias[0], action, logp[0, action])


def scripted(state, seat, name):
    """Fixed sparring partners use only their own hand and public towers."""
    player = state["players"][seat]
    hand = {c["cardId"] for c in player["hand"] if c["cost"] * 10000 <= player["elixirRaw"]}
    if not hand or player["elixirRaw"] < 48000:
        return None
    card = next(c for c in DECKS[name] if c in hand)
    hp = towers(state, seat)
    x = 3500 if hp[4] and (not hp[5] or hp[4] <= hp[5]) else 14500
    if 27000000 <= card < 28000000:
        x, y = (6500 if x == 3500 else 11500), 10500
    elif card >= 28000000 and card not in (28000011, 28000015):
        y = 25500
    else:
        y = 14500
    return card, x, 32000 - y if seat else y


def queue(engine, state, owner, move):
    card, x, y = move
    p = state["players"][owner]
    c = next(item for item in p["hand"] if item["cardId"] == card)
    tick = state["tick"]
    command = dict(ct=86, c=dict(t=tick-20, t2=tick, idHi=p["accountIdHigh"], idLo=p["accountIdLow"],
                                 px=x, py=y, sid=-1, sel=dict(os=c["commandCardId"], pd=c["cardParameter"])))
    ack = request(engine, "inject " + json.dumps(command, separators=(",", ":")))
    if ack["generation"] != state["generation"] or ack["tick"] != tick:
        raise RuntimeError("Mismatched native command receipt")


def advance(engine, generation, tick, steps):
    step = request(engine, f"step {steps}")
    if step["generation"] != generation or not tick < step["tick"] <= tick + steps:
        raise RuntimeError("Native step skipped a boundary")
    state = request(engine, "observe")
    validate(state, generation, step["tick"])
    if state["tick"] != tick + steps and not state["finalized"]:
        raise RuntimeError("Short step in a live native match")
    return state


def play(engine, template, seed, seat, actor, opponent, rival, rng=None):
    """One full match. Training samples only the specialist. Evaluation is greedy."""
    battle = dict(template["battle"], location=LOCATION)
    for i in (0, 1):
        key = f"deck{i}"
        cards = HOG if i == seat else DECKS[opponent]
        battle[key] = dict(battle[key], sp=[dict(d=c) for c in cards])
    spec = dict(template, battle=battle, rndSeed=seed)
    config = request(engine, "configure " + json.dumps(spec, separators=(",", ":")))
    if not config["configured"] or config["tick"] != 0:
        raise RuntimeError("Native reset failed")
    gen = config["generation"]
    state = advance(engine, gen, 0, START)
    opening = []
    for i, p in enumerate(state["players"]):
        cards = [c["cardId"] for c in p["hand"] + p["cycle"]]
        deck = HOG if i == seat else DECKS[opponent]
        if len(p["hand"]) != 4 or sorted(cards) != sorted(deck):
            raise RuntimeError("Unexpected native opening deck")
        opening.append([deck.index(c) for c in cards])

    path, events = [], []
    available = np.zeros(8, dtype=int)
    missed = [0, 0]
    while not state["finalized"]:
        tick = state["tick"]
        if tick >= TIEBREAK:
            raise RuntimeError("Native result did not finalize during tiebreak")
        moves = [None, None]
        moves[seat], decision = decide(state, seat, events, actor, rng)
        available += (decision[1][1:].reshape(8, 6) > -1e8).any(axis=1)
        if opponent == "mirror":
            moves[1-seat] = decide(state, 1-seat, events, rival, None)[0]
        else:
            moves[1-seat] = scripted(state, 1-seat, opponent)
        for owner, move in enumerate(moves):
            if move:
                queue(engine, state, owner, move)
        after = advance(engine, gen, tick, STRIDE)
        reward = -.005 if moves[seat] is None and state["players"][seat]["elixirRaw"] >= 99990 else 0.
        for owner, move in enumerate(moves):
            if not move:
                continue
            card, x, _ = move
            if confirmed(state["players"][owner], after["players"][owner], card):
                events.append((tick, owner, card, x))
            else:
                missed[owner] += 1
                if owner == seat:
                    reward -= .05
        if after["tick"] >= TIEBREAK and not after["finalized"]:
            after = advance(engine, gen, after["tick"], template["endTick"] - after["tick"])
        delta = towers(after, seat) - towers(state, seat)
        reward += .15 * float(delta[:3].sum() - delta[3:].sum()) / 3584
        if after["finalized"]:
            outcome = 0 if after["winner"] is None else (1 if after["winner"] == seat else -1)
            reward += outcome
        if rng is not None:
            path.append((*decision, reward))
        state = after

    status = request(engine, "status")
    if (not status["finalized"] or status.get("generation", gen) != gen
            or state["winner"] not in (0, 1, None)
            or any(status[k] != state[k] for k in ("tick", "winner", "crownsRaw"))):
        raise RuntimeError("Inconsistent native terminal state")
    own = [card for _, owner, card, _ in events if owner == seat]
    if not own or len(own) == len(events):
        raise RuntimeError("No confirmed two-sided native play")
    result = dict(seed=seed, seat=seat, opponent=opponent, outcome=outcome, tick=state["tick"],
                  crowns=state["crownsRaw"], plays=len(own), missed=missed[seat],
                  other_plays=len(events)-len(own), other_missed=missed[1-seat],
                  cards=[own.count(card) for card in HOG], available=available.tolist(), opening=opening)
    return result, path


def batch(trajectories):
    dims = max(map(len, trajectories)), len(trajectories)
    x = np.zeros((*dims, INPUTS), "f4")
    bias = np.zeros((*dims, MOVES), "f4")
    actions = np.zeros(dims, "i4")
    old, rewards = np.zeros(dims, "f4"), np.zeros(dims, "f4")
    valid, done = np.zeros(dims, bool), np.ones(dims, bool)
    for i, path in enumerate(trajectories):
        if not path:
            raise ValueError("Empty native trajectory")
        valid[:len(path), i] = True
        done[:len(path)-1, i] = False
        for t, row in enumerate(path):
            x[t, i], bias[t, i], actions[t, i], old[t, i], rewards[t, i] = row
    return x, bias, actions, old, rewards, done, valid
