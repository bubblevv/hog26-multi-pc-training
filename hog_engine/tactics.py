"""Conditional, discrete action-value model for paired native 2.6 training.

The model's input is the public tap history in defender coordinates. Neither a
deal ID nor opponents' private cards/resources nor a future event is a feature.
The label is a cost measured over both seats in an isolated exercise.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
import json
import random
from statistics import mean
from typing import NamedTuple

from .features import ORDER

COST = (4,4,2,3,1,1,4,2)
FILLERS = ('knight','archers','skeletons','fireball','the-log','goblins','minions','bats')
H, M, I, C, S, E, F, L = range(8)


def reflect(x, right):
    return 17-x if right else x


@dataclass(frozen=True)
class Course:
    key: str
    title: str
    rules: str
    hand: tuple
    cue: tuple
    plans: tuple
    mode: str = 'guard'
    duration: int = 600

    @property
    def enemy(self):
        return tuple(dict.fromkeys([k for _,k,_,_ in self.cue if isinstance(k,str)] + list(FILLERS)))[:8]

    def public(self, right):
        return tuple((t, int(isinstance(card,str)), card, reflect(x,right),y) for t,card,x,y in self.cue)

    def choices(self, right):
        start = self.cue[-1][0]
        return ((),) + tuple(tuple((start+t,0,c,reflect(x,right),y) for t,c,x,y in plan)
                              for plan in self.plans)


class Deal(NamedTuple):
    seed: int
    order: list


def deal(course, right, split, i):
    if split not in ('train','test','dev') or not 0<=i<100:
        raise ValueError('未知分区或起手序号')
    index = next((j for j,c in enumerate(courses()) if c.key==course.key),None)
    if index is None:
        from .skillbook import EXTRA_IDS
        index=EXTRA_IDS[course.key]
    seed = 1960000000 + 10000*index + 1000*int(right) + 100*('train','dev','test').index(split) + i
    rng = random.Random(seed)
    def order(required):
        head = list(dict.fromkeys(required))
        assert len(head)<=4
        rest = sorted(set(range(8))-set(head))
        rng.shuffle(rest)
        tail = rest[4-len(head):]
        head.extend(rest[:4-len(head)])
        rng.shuffle(head)
        return head+tail
    own=order(course.hand)
    if course.key in ('cycle','rotate','king-loon'):
        j=own.index(L)
        own[4],own[j]=own[j],own[4]
    return Deal(seed,[own,order(course.enemy.index(k) for _,k,_,_ in course.cue if isinstance(k,str))])


def visible(history):
    # Relative times, not absolute clock. A right-edge push is a distinct state.
    t0 = history[-1][0]
    return json.dumps([[t-t0,side,card,x,y] for t,side,card,x,y in history],separators=(',',':'))


def measure_spells(groups):
    """Learn tower damage from matched, unsaturated single-spell training controls."""
    observed={F:set(),L:set()}
    for rows in groups:
        control,=[pair for _,moves,pair in rows if not moves]
        if len(control)!=2:
            raise ValueError('缺少不补牌对照席位')
        found=set()
        for _,moves,pair in rows:
            if len(moves)!=1 or moves[0][2] not in observed:
                continue
            card=moves[0][2]
            found.add(card)
            for (_,gain,_),(_,base,_) in zip(pair,control,strict=True):
                observed[card].add(gain-base)
        if found!={F,L}:
            raise ValueError('法术缺少单卡对照')
    if any(len(v)!=1 or min(v)<=0 for v in observed.values()):
        raise ValueError('两席或各起手的法术伤害不一致')
    return {'fireball':next(iter(observed[F])),'the-log':next(iter(observed[L]))}


def finisher(damage, enemy_hp, hand, raw, reserve=()):
    """Return the cheapest immediately funded princess-tower kill, in logical coordinates."""
    held=set(hand)-set(reserve)
    hit={F:damage['fireball'],L:damage['the-log']}
    for cards in ((L,),(F,),(F,L)):
        if not held.issuperset(cards) or raw<10000*sum(COST[c] for c in cards):
            continue
        for hp,x in sorted(zip(enemy_hp[1:],(3,14),strict=True)):
            if 0<hp<=sum(hit[c] for c in cards):
                return tuple((c,x,25 if c==F else 14) for c in cards)
    return None


def loss(course, pair, cost):
    """Tower HP units. Prefer the weaker seat. Reaching zero loss is primary in defence."""
    damage, gain, king = zip(*pair)
    risk = .7*max(damage) + .3*mean(damage)
    attack = .7*min(gain) + .3*mean(gain)
    if course.mode in ('attack','push'):
        return risk - attack + 75*cost
    if course.mode=='activate':
        return risk + 45*cost - 1800*all(king) - .05*attack
    if course.mode=='trade':
        return risk - .55*attack + 85*cost
    if course.mode=='finish':
        # Finish exercises damage just one target. The audit also checks its actual HP.
        return risk + 50*cost - 5000*(min(gain)>=4858)
    return 4000*(max(damage)>0) + 2*risk + 90*cost - .018*attack


def fit(groups):
    """Empirical action costs. No examples or unit states are needed at inference."""
    table = defaultdict(lambda: defaultdict(list))
    counts = Counter()
    for key, rows in groups:
        counts[key]+=1
        seen=set()
        for score, moves in rows:
            action=tuple(map(tuple,moves))
            if action in seen:
                raise ValueError('单个起手不能重复计入同一动作')
            seen.add(action)
            table[key][action].append(score)
    return {key: sorted((round(mean(v),5),moves) for moves,v in actions.items() if len(v)==counts[key])
            for key,actions in table.items()}


def choose(model, public, hand, raw):
    """Plans use offsets from the last observed play. Recheck the live hand and elixir."""
    for _, moves in model.get(public,()):
        held=set(hand)
        balance=raw
        last=0
        for tick,side,c,x,y in moves:
            balance=min(100000,balance+178*(tick-last))-10000*COST[c]
            if c not in held or balance<0:
                break
            held.remove(c)
            last=tick
        else:
            return tuple(map(tuple,moves))
    return None


def reserved_response(model, history, hand, raw, reserve=()):
    """Keep the selected cards available. Use only a fully recognized wave."""
    if not history or history[-1][1]!=1:
        return None
    plan=choose(model,visible(history),set(hand)-set(reserve),raw)
    if plan is None:
        return None
    now=history[-1][0]
    return tuple((now+dt,side,c,x,y) for dt,side,c,x,y in plan)


def opening_response(table, event, hand, next_card, raw):
    """Plan up to three taps. Only the first draw is known before the play."""
    if (event[1]!=1 or len(hand)!=4 or len(set(hand))!=4 or next_card in hand
            or type(next_card) is not int or next_card not in range(8)
            or not 0<=raw<=100000):
        return None
    for _,plan in table.get(visible([event]),()):
        if len(plan)>3:
            continue
        held=set(hand)
        last,mana=0,raw
        for dt,side,card,x,y in plan:
            if side or dt<=last or card not in held:
                break
            mana=min(100000,mana+(dt-last)*178)-10000*COST[card]
            if mana<0:
                break
            held.remove(card)
            if last==0:
                held.add(next_card)
            last=dt
        else:
            return tuple((event[0]+dt,*move) for dt,*move in plan)
    return None


def wave_response(model, event, hand, raw, *, save_log):
    """Single visible threat. A Log reservation ends on seeing a Barrel."""
    hold=(L,) if save_log and event[2]!='goblin-barrel' else ()
    return reserved_response(model,[event],hand,raw,hold)


def can_outcycle(history, hand, raw, counter):
    """A four-card rotation opportunity on the base-card offline ruleset.

    This checks the public cycle only. A previous building can still be alive.
    """
    if H not in hand or raw<10000*COST[H]:
        return False
    attack=answer=None
    ours=theirs=0
    for tick,side,card,_,_ in history:
        if side==0:
            if card==H:
                attack=tick
                answer=None
                ours=0
            else:
                ours+=1
        elif card==counter and attack is not None and tick>=attack:
            answer=tick
            theirs=0
        else:
            theirs+=1
    return answer is not None and ours>=4 and theirs<4


def rotation_response(model,history,hand,raw):
    """Plan four held cards followed by the known redraw of our opening Hog."""
    if len(history)!=2 or history[0][1:3]!=(0,H) or history[1][1:3]!=(1,'cannon'):
        return None
    now=history[-1][0]
    for value,moves in model.get(visible(history),()):
        if not moves:
            return ()
        if len(moves)!=5 or moves[-1][2]!=H or H in hand:
            continue
        if choose({'cycle':[(value,moves[:4])]},'cycle',hand,raw) is None:
            continue
        mana=raw
        prev=0
        for at,_,k,_,_ in moves[:4]:
            mana=min(100000,mana+(at-prev)*178)-COST[k]*10000
            prev=at
        mana=min(100000,mana+(moves[4][0]-prev)*178)
        plan=tuple((now+dt,s,k,x,y) for dt,s,k,x,y in moves)
        if can_outcycle([*history,*plan[:4]],[H],mana,'cannon'):
            return plan
    return None


def cannon_cycle(model,history,hand,next_card,raw):
    """Two Cannons with four real cycle cards. Only the first draw is visible."""
    if len(history)!=1 or tuple(history[0][1:3])!=(1,'balloon'):
        return None
    now=history[-1][0]
    for _,moves in model.get(visible(history),()):
        if not moves:
            return ()
        if (len(moves)!=6 or moves[0][2]!=C or moves[-1][2]!=C or C not in hand
                or next_card in hand or len(set(hand))!=4):
            continue
        held=set(hand)
        mana=raw
        prev=0
        for i,(at,side,k,x,y) in enumerate(moves):
            if side or at<=prev or k not in held:
                break
            mana=min(100000,mana+178*(at-prev))-COST[k]*10000
            if mana<0:
                break
            held.remove(k)
            if i==0:
                held.add(next_card)
            elif i==4:
                held.add(C)
            prev=at
        else:
            return tuple((now+at,*m) for at,*m in moves)
    return None


def follow_barrel(model,history,hand,raw):
    """Specialized second decision for the observed same-lane edge Barrel."""
    if len(history)!=3:
        return None
    first,defence,second=history
    right=first[3]==14
    if (tuple(first[1:])!=(1,'hog-rider',reflect(3,right),17) or
            tuple(defence[1:])!=(0,C,reflect(8,right),11) or defence[0]-first[0]!=20 or
            tuple(second[1:])!=(1,'goblin-barrel',reflect(1,right),4) or
            not 75<=second[0]-first[0]<=145):
        return None
    return reserved_response(model,[second],hand,raw)


def arrival_response(model, history, hand, raw, ticks_per_row):
    """Shift single-unit defences by estimated extra travel from the spawn row.

    Only use this on a fresh wave. The base action uses the same column.
    No clock adjustment is applied to spells, combinations or unknown units.
    """
    if len(history)!=1:
        return None
    tick,side,card,x,y=history[0]
    speed=ticks_per_row.get(card)
    if side!=1 or speed is None or not 17<=y<=22:
        return None
    delay=round((y-17)*speed)
    if delay<0:
        return None
    return reserved_response(model,[(tick+delay,1,card,x,17)],hand,min(100000,raw+178*delay))


def calibrate(model, card, column):
    """Fit one travel delay to the worse of the two lane costs on training deals.

    Require the same taps in the same order, with only a constant timing offset.
    Each input action cost already includes both physical seats.
    """
    lanes=[]
    for x in (column,17-column):
        base,back=(model.get(visible([(0,1,card,x,y)])) for y in (17,18))
        if not base or not back or not base[0][1]:
            return None
        plan=tuple(map(tuple,base[0][1]))
        costs={}
        for score,other in back:
            if len(other)!=len(plan):
                continue
            dt=other[0][0]-plan[0][0]
            if 0<dt<=40 and tuple((a+dt,*m) for a,*m in plan)==tuple(map(tuple,other)):
                costs[dt]=score
        lanes.append(costs)
    choices=lanes[0].keys() & lanes[1].keys()
    if not choices:
        return None
    def rank(dt):
        a,b=(scores[dt] for scores in lanes)
        return max(a,b),a+b
    cost=min(map(rank,choices))
    best=sorted(d for d in choices if rank(d)==cost)
    return best[len(best)//2]


def block_hog(model, history, hand, raw):
    """Two-card defence on the native board, with no seat, seed or future input.

    Use an exact row when trained. Otherwise translate only the approach in
    the same column. 120 native units per tick was measured after the jump.
    The river tile and the outside corner take different paths.
    """
    from .skillbook import BRIDGE_CELLS
    if len(history)!=1:
        return None
    now,side,card,x,y=history[0]
    column=min(x,17-x)
    if side!=1 or card!='hog-rider' or (column,y) not in BRIDGE_CELLS:
        return None
    earliest=19 if column==0 else 18
    for anchor in (y,*range(y-1,earliest-1,-1)):
        key=visible([(now,side,card,x,anchor)])
        if key not in model:
            continue
        delay=round((y-anchor)*1000/120)
        moves=choose(model,key,hand,min(100000,raw+178*delay))
        if not moves or len(moves)!=2 or {m[2] for m in moves}!={I,S}:
            return None
        return tuple((now+delay+dt,s,k,u,v) for dt,s,k,u,v in moves)
    return None


def bridge_opening(model, hand, attack):
    """A model-selected response to the first visible tap in a 16-level mirror."""
    if list(attack) not in ([0,1,H,1,17],[0,1,H,16,17]):
        return None
    history=[(0,1,'hog-rider',attack[3],17)]
    plan=reserved_response(model,history,hand,76020)
    if not plan or len(plan)!=2 or {m[2] for m in plan}!={I,S}:
        return None
    return [list(attack),*map(list,plan)]


def respond(model, history, hand, raw):
    """Called at an observed opponent play. Match the most specific public suffix.

    Return absolute tap ticks, an empty tuple for a learned pass, or None for
    an unknown situation. Re-evaluate if another play intervenes.
    """
    if not history or history[-1][1]!=1:
        return None
    start=history[-1][0]
    for offset in range(max(0,len(history)-40),len(history)):
        plan=choose(model,visible(history[offset:]),hand,raw)
        if plan is not None:
            return tuple((start+a,s,k,x,y) for a,s,k,x,y in plan)
    return None


def transfer(model, history, hand, raw):
    """Borrow a plan from the nearest complete cue, or abstain on a disagreement.

    Use a fresh wave only. A supported attack should never fall back to a response
    trained against just its last card. All times are relative to the last tap.
    """
    if not history or history[-1][1]!=1:
        return None
    cue=json.loads(visible(history))
    candidates=[]
    for key in model:
        known=json.loads(key)
        if len(known)!=len(cue):
            continue
        distance=0
        for a,b in zip(known,cue):
            dt=abs(a[0]-b[0])
            shift=abs(a[3]-b[3])+abs(a[4]-b[4])
            if (a[1:3]!=b[1:3] or (a[3]<9)!=(b[3]<9)
                    or dt>10 or shift>1 or (a[1]==0 and shift)):
                break
            distance+=dt+12*shift
        else:
            candidates.append((distance,key))
    if not candidates:
        return None
    best=min(candidates)[0]
    plans={choose(model,key,hand,raw) for cost,key in candidates if cost==best}
    if len(plans)!=1 or None in plans:
        return None
    start=history[-1][0]
    return tuple((start+tick,s,c,x,y) for tick,s,c,x,y in plans.pop())


def courses():
    from .skillbook import curriculum
    return curriculum()
