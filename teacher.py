"""Historical 2.6 next-card teacher, conditional on an observed play at this tick.

Training uses only prior card events and own deck configuration. Abilities have
no source ID here. They are counted separately and never treated as card plays.
Run --train for fitting and validation, then --test to score the frozen files.
"""
from array import array
from bisect import bisect_right
from collections import Counter, defaultdict, namedtuple
from itertools import groupby
from pathlib import Path
from statistics import quantiles, stdev
import argparse
import gzip
import hashlib
import json
import math
import os

from fetch import REV, parts
from prepare import DECK, ROOT, SAMPLES, SIDES, base, split

ORDER = list(DECK['cards'])
DEST = ROOT / 'output' / 'dec25'
HZ = 20
History = namedtuple('History', 'tick setup mine theirs')
SEED = 261115
EPOCHS = 6
CYCLE_PENALTY = 10.0


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf8')


def save(name, obj):
    DEST.mkdir(exist_ok=True, parents=True)
    path = DEST / name
    temp = path.with_suffix('.partial')
    temp.write_bytes(encode(obj))
    temp.replace(path)


def samples(part):
    """Require all manifest shards; reject stray or mistyped partition labels."""
    names = sorted(Path(item['path']).stem + '.jsonl.gz' for item in parts())
    paths = sorted(SAMPLES.glob('part-*.jsonl.gz'))
    if len(names) != 32 or names != [p.name for p in paths]:
        raise ValueError('Prepare all 32 replay shards first')
    for path in paths:
        with gzip.open(path, 'rt', encoding='utf8') as stream:
            for line in stream:
                row = json.loads(line)
                if split(row['tag']) != row['split']:
                    raise ValueError('Mismatched replay partition')
                if row['split'] == part:
                    yield row


def checked(rows, part, allow_actions=False):
    seen = set()
    for row in rows:
        if allow_actions and set(row) == {'actions', 'split'} and row['split'] == part:
            # Action-only probes have no game ID or setup; exclude from game totals.
            yield row
            continue
        if not {'tag', 'side', 'deck', 'split'}.issubset(row):
            raise ValueError('Missing replay metadata')
        tag, side = row['tag'], row['side']
        if not tag or row['split'] != part or split(tag) != part:
            raise ValueError('Mismatched replay partition')
        if side not in SIDES or (tag, side) in seen:
            raise ValueError('Repeated or unknown perspective')
        seen.add((tag, side))
        if len(row['deck']) != 8 or set(map(base, row['deck'])) != set(ORDER):
            raise ValueError('Expected the complete 2.6 deck')
        yield row


def setup_key(row):
    if 'deck' not in row:
        return 'unknown'
    cards = {base(k): k for k in row['deck']}
    return '/'.join(cards[k] for k in ORDER)


def examples(row):
    """Apply one tick atomically. Neither side sees another action at this tick."""
    setup = setup_key(row)
    mine, theirs = [], []
    last = -1
    for tick, batch in groupby(row['actions'], lambda a: a[0]):
        if not isinstance(tick, int) or tick <= last:
            raise ValueError('Expected chronological replay ticks')
        last = tick
        plays = []
        for _, own, kind, card, *_ in batch:
            if own not in (0, 1) or kind not in ('activate_ability', 'play_card'):
                raise ValueError('Unknown side or action')
            if kind == 'play_card':
                if not card or (own and base(card) not in ORDER):
                    raise ValueError('Unknown card in a 2.6 replay')
                plays.append((own, base(card)))
        for own, card in plays:
            if own:
                yield History(tick, setup, tuple(mine[-8:]), tuple(theirs[-2:])), card
        for own, card in plays:
            (mine if own else theirs).append((tick, card))


def recent_enemy(h):
    if h.theirs and h.tick - h.theirs[-1][0] <= 5 * HZ:
        return h.theirs[-1][1]
    return None


class Profile:
    """Smoothed conditional frequencies for downstream CPU policies."""
    def __init__(self):
        self.tags = set()
        self.views = self.abilities = 0
        self.towers = Counter()
        self.overall = Counter()
        self.opening = Counter()
        self.responses = defaultdict(Counter)
        self.previous = defaultdict(Counter)
        self.first = defaultdict(list)

    def view(self, row):
        self.views += 1
        if 'tag' in row:
            self.tags.add(row['tag'])
        self.towers[row.get('tower') or 'unknown'] += 1
        self.abilities += sum(own and kind == 'activate_ability'
                              for _, own, kind, *_ in row['actions'])

    def observe(self, h, card, first):
        self.overall[card] += 1
        if h.mine:
            self.previous[h.mine[-1][1]][card] += 1
        else:
            self.opening[card] += 1
        enemy = recent_enemy(h)
        if enemy:
            self.responses[enemy][card] += 1
        if first:
            self.first[card].append(h.tick / HZ)

    def export(self):
        freq = [(self.overall[k]+1)/(self.overall.total()+8) for k in ORDER]

        def smooth(count):
            return [(count[k]+12*p)/(count.total()+12) for k, p in zip(ORDER, freq)]

        result = dict(games=len(self.tags), views=self.views, plays=self.overall.total(),
                      towers=self.towers, ability_events=self.abilities,
                      overall=freq, opening=smooth(self.opening), first_play_seconds={})
        for card, values in self.first.items():
            q1, mid, q3 = (quantiles(values, n=4, method='inclusive')
                           if len(values) > 1 else values * 3)
            result['first_play_seconds'][card] = dict(n=len(values), q1=q1, median=mid, q3=q3)
        for kind, table in [('responses', self.responses), ('previous', self.previous)]:
            result[kind] = {key: smooth(row) for key, row in sorted(table.items())}
            result[kind + '_n'] = {key: row.total() for key, row in sorted(table.items())}
        return result


def collect(rows, observe=None):
    total, setups = Profile(), defaultdict(Profile)
    for row in checked(rows, 'train', allow_actions=observe is None):
        group = setups[setup_key(row)]
        total.view(row)
        group.view(row)
        played = set()
        for h, card in examples(row):
            total.observe(h, card, card not in played)
            group.observe(h, card, card not in played)
            played.add(card)
            if observe:
                observe(h, card)
    if not total.overall:
        raise ValueError('No observed training plays')
    return dict(order=ORDER, **total.export(), by_setup={k: v.export() for k, v in sorted(setups.items())},
                source='A1A2CV3/IL_Replay_1115', revision=REV, split='train', hz=HZ)


def prior(rows):
    return collect(rows)


def features(h):
    """Categorical features fixed before evaluating held-out matches."""
    own = [c for _, c in reversed(h.mine)]
    own += ['-'] * (8 - len(own))
    gap = h.tick - h.mine[-1][0] if h.mine else h.tick
    delay = bisect_right((8, 20, 35, 50, 70, 85, 110, 150, 200, 280), gap)
    enemy = recent_enemy(h) or '-'
    age = bisect_right((8, 20, 40, 70, 100), h.tick - h.theirs[-1][0]) if h.theirs else 6
    older = h.theirs[-2][1] if len(h.theirs) == 2 and h.tick - h.theirs[-2][0] <= 200 else '-'
    phase = bisect_right((800, 1800, 2400, 3600, 4800), h.tick)
    return ['all', f'deck:{h.setup}', f'phase:{phase}', f'gap:{delay}', f'pace:{phase}/{delay}',
            f'lastgap:{own[0]}/{delay}', f'pair:{own[1]}/{own[0]}', f'enemy:{enemy}',
            f'age:{enemy}/{age}', f'older:{older}', f'reply:{own[0]}/{enemy}',
            *[f'own{i}:{card}' for i, card in enumerate(own)]]


def cycle(h):
    return {card for _, card in h.mine[-4:]}


def fit(rows):
    """Streaming encoding, then single-threaded minibatch AdaGrad softmax."""
    for key in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS'):
        os.environ[key] = '1'
    import numpy as np
    vocab = {}
    x, y, masks = array('I'), array('B'), array('B')

    def encode_play(h, card):
        x.extend(vocab.setdefault(key, len(vocab)) for key in features(h))
        y.append(ORDER.index(card))
        masks.append(sum(1 << ORDER.index(c) for c in cycle(h)))

    p = collect(rows, encode_play)
    labels = np.frombuffer(y, dtype=np.uint8)
    inputs = np.frombuffer(x, dtype=np.uint32).reshape(len(y), -1)
    blocked = np.frombuffer(masks, dtype=np.uint8)
    bits = 1 << np.arange(8)
    rng = np.random.default_rng(SEED)
    weights = np.zeros((len(vocab), 8))
    accumulator = np.full_like(weights, 16.)
    order = np.arange(len(y))
    for _ in range(EPOCHS):
        rng.shuffle(order)
        for start in range(0, len(y), 512):
            ids = order[start:start+512]
            ix = inputs[ids]
            scores = weights[ix].sum(axis=1)
            scores -= CYCLE_PENALTY * ((blocked[ids, None] & bits) != 0)
            probs = np.exp(scores - scores.max(axis=1, keepdims=True))
            probs /= probs.sum(axis=1, keepdims=True)
            probs[np.arange(len(ids)), labels[ids]] -= 1
            # Merge repeated feature rows before the update.
            active, inverse = np.unique(ix.ravel(), return_inverse=True)
            grad = .02 * weights[active]
            np.add.at(grad, inverse, probs.repeat(ix.shape[1], axis=0))
            accumulator[active] += grad * grad
            weights[active] -= .12 * grad / np.sqrt(accumulator[active])
    model = dict(order=ORDER, seed=SEED, epochs=EPOCHS, cycle_penalty=CYCLE_PENALTY,
                 weights={key: weights[i].round(8).tolist() for key, i in vocab.items()},
                 prior_sha256=hashlib.sha256(encode(p)).hexdigest())
    return model, p


def predict(model, h):
    """Inference is dependency-free. Same ordering as the exported priors."""
    blocked = cycle(h)
    logits = [-model['cycle_penalty'] if c in blocked else 0.0 for c in ORDER]
    for key in features(h):
        for i, w in enumerate(model['weights'].get(key, ())):
            logits[i] += w
    peak = max(logits)
    probs = [math.exp(z-peak) for z in logits]
    total = sum(probs)
    return [p/total for p in probs]


def check_pair(model, p):
    if model.get('order') != ORDER or p.get('order') != ORDER or p.get('split') != 'train':
        raise ValueError('Expected train priors in the configured deck order')
    if model.get('prior_sha256') != hashlib.sha256(encode(p)).hexdigest():
        raise ValueError('Model and priors are from different runs')


class Score:
    def __init__(self):
        self.correct = self.top3 = 0
        self.loss = 0.

    def add(self, probs, target):
        ranked = sorted(range(8), key=probs.__getitem__, reverse=True)
        hit = target == ranked[0]
        self.correct += hit
        self.top3 += target in ranked[:3]
        self.loss -= math.log(max(1e-15, probs[target]))
        return hit

    def export(self, n):
        return dict(top1=self.correct/n, top3=self.top3/n, log_loss=self.loss/n)


def evaluate(model, p, rows, part):
    """Score unseen games only. Each mirror match counts once for game averages."""
    if part not in ('validation', 'test'):
        raise ValueError('Expected a held-out partition')
    check_pair(model, p)
    scores = {name: Score() for name in ('frequency', 'rotation', 'teacher')}
    game_hits = defaultdict(Counter)
    game_plays = Counter()
    setups = defaultdict(Counter)
    views = n = blocked_targets = 0
    penalty = math.exp(-model['cycle_penalty'])
    for row in checked(rows, part):
        views += 1
        tag = row['tag']
        setup = setups[setup_key(row)]
        setup['views'] += 1
        for h, card in examples(row):
            target = ORDER.index(card)
            blocked = cycle(h)
            blocked_targets += card in blocked
            n += 1
            game_plays[tag] += 1
            setup['plays'] += 1
            rotation = [f * (penalty if c in blocked else 1.)
                        for c, f in zip(ORDER, p['overall'])]
            norm = sum(rotation)
            for name, probs in [('frequency', p['overall']),
                                ('rotation', [f/norm for f in rotation]),
                                ('teacher', predict(model, h))]:
                hit = scores[name].add(probs, target)
                game_hits[tag][name] += hit
                setup[name] += hit
    if not n:
        raise ValueError('No held-out plays')
    metrics = {key: score.export(n) for key, score in scores.items()}
    for key in metrics:
        metrics[key]['game_top1'] = sum(game_hits[tag][key]/count
                                        for tag, count in game_plays.items())/len(game_plays)
    # One paired difference per match keeps both sides of a mirror together.
    differences = [(game_hits[tag]['teacher']-game_hits[tag]['rotation'])/count
                   for tag, count in game_plays.items()]
    delta = sum(differences)/len(differences)
    ci = None
    if len(differences) > 1:
        radius = 1.96 * stdev(differences)/math.sqrt(len(differences))
        ci = [delta-radius, delta+radius]
    return dict(split=part, games=len(game_plays), views=views, plays=n,
                recent_four_repeats=blocked_targets, scores=metrics,
                teacher_minus_rotation_game_top1=dict(mean=delta, normal_ci95=ci),
                by_setup={key: dict(views=v['views'], plays=v['plays'],
                                    top1={m: v[m]/v['plays'] for m in scores} if v['plays'] else {})
                          for key, v in sorted(setups.items())})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--train', action='store_true', help='Fit train games and evaluate validation')
    mode.add_argument('--test', action='store_true', help='Evaluate the frozen model on test games')
    args = parser.parse_args()
    if args.train:
        model, p = fit(samples('train'))
        save('teacher_prior.json', p)
        save('teacher_model.json', model)
        part = 'validation'
    else:
        part = 'test'
    # Score exactly the exported files, including rounded parameters.
    model = json.loads((DEST / 'teacher_model.json').read_bytes())
    p = json.loads((DEST / 'teacher_prior.json').read_bytes())
    result = evaluate(model, p, samples(part), part)
    result.update(model_sha256=hashlib.sha256(encode(model)).hexdigest(),
                  prior_sha256=model['prior_sha256'], train_games=p['games'],
                  train_views=p['views'], train_plays=p['plays'], revision=p['revision'])
    save(f'teacher_{part}.json', result)
    print(json.dumps({k: v for k, v in result.items() if k != 'by_setup'}, indent=2))


if __name__ == '__main__':
    main()
