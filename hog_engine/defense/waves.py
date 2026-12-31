"""Paired public attack prefixes. One tick is 50 ms, all taps view Hog at the bottom."""
import itertools
import json
from pathlib import Path
import random
from typing import NamedTuple
try:
    from pydantic_core import from_json as decode
except ImportError:
    from json import loads as decode

from tools.hog_lab import engine as e
from hog_engine import elixir

DELAY = 21
ORDER = e.S.ORDER
COST = e.COSTS
CAT = e.S.CATALOG
HANDS = tuple(itertools.combinations(range(8), 4))
DIRECT = e.DIRECT
START = e.START
OUT = e.OUT.parent / 'hog26_defense_exact_1229'
FILLERS = ('archers','knight','bats','fireball','goblins','minions','zap','giant','prince')
SINGLE_SEED = 1841000000
COMBO_SEED = 1842000000


class Wave(NamedTuple):
    seed: int
    blue: tuple
    mana: int
    red: tuple  # (tick, key, form, x, y)


class Public(NamedTuple):
    tick: int
    ready: int
    hand: tuple
    next_card: int
    mana: int
    seen: tuple
    played: tuple
    units: tuple  # (side, x, y, hp, max_hp, building)
    towers: tuple


class Outcome(NamedTuple):
    loss: int
    gain: int
    cost: int
    hp: int
    healthy: int
    counter: int
    mana: int
    clear_gain: int
    clear: int
    stop: int
    defenders: tuple  # card, hp, max_hp, x, y, uid


class Rejected(ValueError):
    """A real deployment or an already finished wave invalidated a proposed line."""


def prefix(wave, count):
    if not 1 <= count <= len(wave.red):
        raise ValueError('可见前缀长度越界')
    return wave._replace(red=wave.red[:count])


# No access to raw replay files is required during training or inference.
PLACEMENTS = Path(__file__).with_name('golden.json')
_TABLE = json.loads(PLACEMENTS.read_text(encoding='utf8'))


def cells(key):
    row = _TABLE['cards'][key]
    return tuple(map(tuple, row['train'] + row['test']))


def placement_profile(key):
    return _TABLE['cards'][key]['profile']


def placement_manifest():
    return _TABLE['cards']


def deal(seed, four):
    rng=random.Random(seed)
    held=list(four)
    rest=sorted(set(range(8))-set(held))
    rng.shuffle(held)
    rng.shuffle(rest)
    return tuple(held+rest)


def singles(variant, split):
    key,form=variant
    n=e.VARIANTS.index(variant)
    seed=SINGLE_SEED+100*n
    hands=list(HANDS)
    random.Random(seed).shuffle(hands)
    result=[]
    for i in {'train':range(60),'test':range(60,70)}[split]:
        x,y=cells(key)[i%6 if i<60 else 6+i%4]
        prep=()
        t=0
        if key=='mirror':
            prep=((0,'goblin-barrel','base',x,y),)
            t=54
        elif key=='clone':
            prep=((0,'minion-horde','base',x,17),)
            t=32
        elif key=='elixir-collector':
            prep=((0,'ice-spirit','base',x,17),)
            t=24
        mana=(5400,7607,9300,6500,8100)[(n+i)%5]
        result.append(Wave(seed+i,deal(seed+i,hands[i]),mana,prep+((t,key,form,x,y),)))
    return result


def score(pair):
    """Tower safety is lexicographic. Only surviving participants earn a transition bonus."""
    loss=[r.loss for r in pair]
    def value(r):
        return min(2500,r.hp) + 220*r.healthy + min(3000,r.counter)*0.60 - 225*r.cost
    values=list(map(value,pair))
    return (max(loss),sum(loss),-min(values),-sum(values),max(r.cost for r in pair))


def sides(wave, seat):
    enemies=[k for _,k,_,_,_ in wave.red]
    if len(set(enemies))!=len(enemies) or len(enemies)>4:
        raise ValueError('敌方脚本需要不同的卡牌，复制请用镜像')
    enemies.extend(k for k in FILLERS if k not in enemies)
    enemies=enemies[:8]
    forms={k:f for _,k,f,_,_ in wave.red}
    flags=[[e.S.FORMS[c] for c in wave.blue],[e.FORMS.index(forms.get(k,'base')) for k in enemies]]
    cycles=[[0]*8,[CAT[k]['forms'][forms.get(k,'base')].get('cycles',0) for k in enemies]]
    decks=[[e.keys()[ORDER[c]] for c in wave.blue],[e.keys()[k] for k in enemies]]
    return tuple(a[::-1] if seat else a for a in (decks,flags,cycles,[wave.mana,10000]))


def threats(s, foe):
    """Ignore shots fired by a tower at our returning push. Retain orphaned troop shots."""
    return (any(u[1]==foe and u[4]<0 and u[7]>0 for u in s['entities'])
            or any(p[0]==foe and p[7]!=-1 for p in s['projectiles'])
            or any(p[0]==foe for p in s['spells'])
            or any(p[2]==foe for p in s['areas']) or bool(s['players'][foe]['pending'])
            or pending_damage(s, 1-foe))


def pending_damage(state, victim):
    # RoyaleSim 0.1.76 extra entity field buff_rows: (row, ms, pulse_ms, pulse).
    # A mark on a tower can outlive the area that applied it, including Poison's
    # last pulse. Slow/freeze timers have no positive pulse.
    return any(ms >= until > 0 and damage > 0
               for u in state['entities'] if u[1] == victim and u[7] > 0
               for _, ms, until, damage in u[43])


def move_hand(hand, draw, card):
    if card not in hand:
        raise Rejected('出牌尚未转到手里')
    hand[hand.index(card)]=draw


def validate(public, plan):
    hand=list(public.hand)
    ready=public.ready
    if len(plan)>4:
        raise Rejected('每次最多规划四手')
    for j,(t,c,x,y) in enumerate(plan):
        if not all(type(a) is int for a in (t,c,x,y)) or not (0<=c<8 and 0<=x<18 and 0<=y<32):
            raise Rejected('无效卡牌或点击格')
        if t<ready or t>public.tick+300:
            raise Rejected('出牌早于可见时刻、间隔不足或超出规划时间')
        move_hand(hand,public.next_card if j==0 else -1,c)
        ready=t+20


class Battle:
    """Replay only the revealed events and already committed taps, then branch."""
    def __init__(self,wave,prior,seat):
        self.wave,self.prior,self.seat=wave,tuple(prior),seat
        self.b=e.worker_battle()
        self.foe=1-seat
        self.by_id={e.keys()[k]:i for i,k in enumerate(ORDER)}
        decks,flags,cycles,mana=sides(wave,seat)
        self.b.reset(wave.seed,decks,0,START,mana,None,[],forms=flags,evo_counts=cycles,
                     levels=[[16]*8]*2,tower_levels=[16]*2,king_levels=[16]*2)
        s=self.state()
        self.deal=tuple(tuple(s['players'][i]['hand']+s['players'][i]['queue']) for i in (seat,self.foe))
        if self.deal[0]!=tuple(decks[seat]) or s['players'][seat]['elixir_milli']!=wave.mana:
            raise RuntimeError('引擎起手或费用不符')
        self.now=wave.red[-1][0]+DELAY
        if any(m[0]>=self.now for m in prior):
            raise ValueError('已执行出牌不能晚于观察时刻')
        self.touched=set()
        self.actions=[]
        self.initial_loss=[0.,0.]
        schedule={}
        for t,k,f,x,y in wave.red:
            schedule.setdefault(t,[]).append((self.foe,k,f,x,y))
        for t,c,x,y in prior:
            schedule.setdefault(t,[]).append((seat,ORDER[c],None,x,y))
        ticks=sorted(schedule)+[self.now]
        for t,end in zip(ticks,ticks[1:]):
            if t!=s['tick']-START:
                raise RuntimeError('脚本与引擎时刻不同步')
            cmds=[]
            for team,k,form,x,y in sorted(schedule[t]):
                p=s['players'][team]
                cid=e.keys()[k]
                slot=p['hand'].index(cid)
                if form and e.FORMS[p['hand_plays'][slot][1]]!=form:
                    raise RuntimeError(('形态不符',k,form,p['hand_plays']))
                cmds.append((team,slot,*e.S.L.centre(x,y,seat)))
            track = bool(prior and t >= prior[0][0])
            receipts=self.b.step(cmds,1 if track else end-t)
            for cmd,receipt,act in zip(cmds,receipts,sorted(schedule[t]),strict=True):
                if receipt[1] or receipt[2]!=START+t or receipt[0]!=e.keys()[act[1]]:
                    raise Rejected(('已知出牌失败',wave,prior,cmd,receipt))
                self.actions.append((t,act,receipt))
            prev,s=s,self.state()
            self.accrue(self.initial_loss,prev,s,cmds)
            self.contact(s,self.touched)
            if track:
                for _ in range(t+1,end):
                    self.b.step([],1)
                    prev,s=s,self.state()
                    self.accrue(self.initial_loss,prev,s,())
                    self.contact(s,self.touched)
        if s['tick']!=START+self.now:
            raise Rejected('观察时战斗已结束')
        self.snapshot=self.b.save()
        self.initial=s
        p=s['players'][seat]
        ready=max(self.now,prior[-1][0]+20 if prior else 0)
        units=tuple(sorted((u[1]^seat,u[5]//e.TILE,self.y(u[6]),u[7],u[8],int(u[2]==1))
                           for u in s['entities'] if u[4]<0 and u[7]>0))
        self.public=Public(self.now,ready,tuple(self.by_id[c] for c in p['hand']),
                           self.by_id[p['next_card']],p['elixir_milli'],wave.red,tuple(prior),units,
                           tuple(p['tower_hp']+s['players'][self.foe]['tower_hp']))

    def y(self,y):
        return (32*e.TILE-y if self.seat else y)//e.TILE

    def state(self):
        return decode(self.b.state_json(extra=True))

    def contact(self,s,touched):
        live=[u for u in s['entities'] if u[4]<0 and u[7]>0]
        foes={u[0] for u in live if u[1]==self.foe}
        targeted={u[15] for u in live if u[1]==self.foe}
        for u in live:
            if (u[1]==self.seat and u[2]==0 and self.by_id.get(u[3],0)!=0
                    and (u[15] in foes or u[0] in targeted)):
                touched.add(u[0])

    def survivors(self,s,touched):
        return tuple((self.by_id[u[3]],u[7],u[8],u[5]//e.TILE,self.y(u[6]),u[0])
                     for u in s['entities'] if u[1]==self.seat and u[0] in touched
                     and u[7]>0 and u[4]<0 and u[2]==0 and u[3] in self.by_id)

    @staticmethod
    def accrue(total, before, after, commands):
        players=after['players']
        if players[0]['elixir_milli']==10000 or players[1]['elixir_milli']==10000:
            a,b=elixir.losses(before,after,commands)
            total[0]+=a
            total[1]+=b

    def play(self,plan,save_clear=False):
        validate(self.public,plan)
        self.b.load(self.snapshot)
        touched=self.touched.copy()
        wasted=self.initial_loss.copy()
        s,t=self.initial,self.now
        turn=None
        i=0
        while True:
            self.contact(s,touched)
            if turn is None and (s['game_over'] or not threats(s,self.foe)):
                turn=t,s,self.survivors(s,touched)
                if save_clear:
                    self.transition=self.b.save()
            if s['game_over'] or (turn and i==len(plan) and not e.active(s,self.seat)
                                  and not e.active(s,self.foe) and not pending_damage(s,self.foe)):
                break
            if t>=6200:
                raise RuntimeError('战斗未结算')
            cmds=[]
            if i<len(plan) and plan[i][0]==t:
                _,c,x,y=plan[i]
                slot=s['players'][self.seat]['hand'].index(e.keys()[ORDER[c]])
                cmds=[(self.seat,slot,*e.S.L.centre(x,y,self.seat))]
                i+=1
            # The last defender can die in a single tick. Only batch the tail
            # after all hostile troops, projectiles and damage pulses are gone.
            gap=100 if turn else 1
            end=min(t+gap,plan[i][0] if i<len(plan) else 6200)
            receipts=self.b.step(cmds,end-t)
            if cmds:
                cid,error,tick,px,py=receipts[0]
                if error:
                    raise Rejected(('落点或圣水不足',plan[i-1],error))
                if tick!=t+START or cid!=e.keys()[ORDER[c]]:
                    raise RuntimeError('实际出牌与指令不同')
            prev,s=s,self.state()
            if turn is None:
                self.accrue(wasted,prev,s,cmds)
            t=s['tick']-START
        if i<len(plan):
            raise Rejected('战斗已提前结束')
        clear,mid,alive=turn
        self.overflow_milli=round(wasted[self.seat]),round(wasted[self.foe])
        loss=e.HP-sum(s['players'][self.seat]['tower_hp'])
        gain=e.HP-sum(s['players'][self.foe]['tower_hp'])
        before=e.HP-sum(mid['players'][self.foe]['tower_hp'])
        # Do not label late, unrelated reinforcements as counterattacking defenders.
        counter=max(0,gain-before) if alive and (not plan or plan[-1][0]<clear) else 0
        return Outcome(loss,gain,sum(COST[m[1]] for m in (*self.prior,*plan)),
                       sum(a[1] for a in alive),sum(a[1]*2>=a[2] for a in alive),counter,
                       mid['players'][self.seat]['elixir_milli'],before,clear,t,alive)


def pair(wave,prior):
    cases=[Battle(wave,prior,seat) for seat in (0,1)]
    if cases[0].deal!=cases[1].deal:
        raise RuntimeError('换边后牌序不同')
    return cases
