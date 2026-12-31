"""One read-only Hog 2.6 scenario. Commands are relative ticks, card, cell x, cell y."""
from functools import lru_cache
import json
from pathlib import Path

from hog_engine import specialist as S

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'output/hog_engine/hog26_lab'
ART = ROOT / 'output/hog_engine/null_royale_1228/art2d'
SEED = 2026125101
START = 90
TILE = S.L.TILE
FORMS = ('base', 'ev1', 'hero')
VARIANTS = [(key, form) for key, c in S.CATALOG.items() for form in c['forms']]
LANES = (3, 8, 14)
HANDS = (
    (3,1,2,4,5,0,6,7), (7,4,5,2,1,3,0,6), (4,5,2,1,3,7,0,6),
    (1,6,5,3,4,7,0,2), (0,1,3,7,5,4,2,6),
)
COSTS = tuple(S.CATALOG[k]['cost'] for k in S.ORDER)
PRESSURE = {'bomb-tower','tesla','cannon','inferno-tower','elixir-collector','goblin-cage','tombstone'}
SIEGE = {'x-bow','mortar'}
DIRECT = {'miner','goblin-drill','goblin-barrel','graveyard','mirror'}
ROLL = {'the-log','barbarian-barrel','royal-delivery'}
DURATIONS = (520, 700, 940, 1240, 1600, 2000, 2500, 3200, 4000, 6000, 6200)
HP = 7728 + 4858*2


@lru_cache(maxsize=1)
def keys():
    game = S.Match(SEED, 0, 'royal-giant', shuffle=False, forms=True)
    return game.by_slug


def new_battle():
    sim = S.L.runtime()
    return sim.Battle(None, [[0,1,2]]*2, calibration_overrides=sim.client_arms(S.L.TABLE),
                      level=16, tower_level=16)


@lru_cache(maxsize=1)
def worker_battle():
    return new_battle()


def red_script(key, lane):
    # Both sides' taps are stored from Hog's own bottom-left corner.
    x, tower = lane, 14 if lane == 14 else 3
    target = 5 if lane == 8 else tower
    if key == 'mirror':
        return [(0,'goblin-barrel',target,6),(54,key,target,6)]
    if key == 'elixir-collector':
        return [(0,'ice-spirit',x,17),(24,key,x,21)]
    if key == 'miner':
        return [(0,key,target,8)]
    if key == 'graveyard':
        return [(0,'knight',x,17),(35,key,target,6)]
    if key == 'clone':
        return [(0,'minion-horde',x,17),(32,key,tower if lane!=8 else 7,16)]
    if key in DIRECT:
        return [(0,key,target,6 if key=='goblin-barrel' else 7)]
    if key in ROLL:
        return [(0,key,x,17)]
    if S.CATALOG[key]['type']=='spell':
        # A real push gives disruptive spells something to hit.
        y = 11 if key in ('earthquake','rage','tornado','goblin-curse') else 7
        return [(0,'hog-rider',x,17),(50,key, target if y==7 else (6 if lane==8 else x),y)]
    y = 18 if key in SIEGE else 21 if key in PRESSURE else 17
    return [(0,key,x,y)]


def active(s, team):
    return (any(v[1]==team and v[4]<0 and v[7]>0 for v in s['entities'])
            or any(v[0]==team for v in s['projectiles']+s['spells'])
            or any(v[2]==team for v in s['areas']) or bool(s['players'][team]['pending']))


class Case:
    def __init__(self,key,form,lane,hand,seat=0,battle=None):
        self.key,self.form,self.lane,self.hand,self.seat = key,form,lane,hand,seat
        self.b = battle if battle is not None else worker_battle()
        self.ids = keys()
        self.blue = HANDS[hand]
        self.red = red_script(key,lane)
        deck = [r[1] for r in self.red]
        deck += [k for k in ('archers','knight','bats','fireball','goblins','minions','zap','giant','prince')
                 if k not in deck]
        self.enemy = deck[:8]
        self.ref = S.CATALOG[key]['forms'][form]
        self.skill = self.ref.get('ability')
        self.press = key in PRESSURE and 0 in self.blue[:4]
        self.tower = 14 if lane==14 else 3
        self.initial = [7607,10000]
        self.decks = [[self.ids[S.ORDER[i]] for i in self.blue],[self.ids[k] for k in self.enemy]]
        self.flags = [[S.FORMS[i] for i in self.blue],[FORMS.index(form) if k==key else 0 for k in self.enemy]]
        self.evo = [[0]*8,[self.ref.get('cycles',0) if k==key else 0 for k in self.enemy]]
        self.reset()
        s = self.state()
        me,them = s['players'][seat],s['players'][1-seat]
        if me['hand']+me['queue'] != self.decks[0]:
            raise ValueError(('hand',key,me['hand']))
        self.deal = [p['hand']+p['queue'] for p in (me,them)]
        self.red_slots = []
        for i,(tick,card,x,y) in enumerate(self.red):
            p = self.state()['players'][1-seat] if i else them
            slot = p['hand'].index(self.ids[card])
            self.red_slots.append(slot)
            if card==key:
                self.played_form = FORMS[p['hand_plays'][slot][1]]
                self.acting = p['hand_plays'][slot][0]
                self.price = p['hand_costs'][slot]
                if self.played_form!=form:
                    raise ValueError(('form',key,form,p['hand_plays'][slot]))
            receipt, = self.b.step([self.cmd(1,slot,x,y)], self.red[i+1][0]-tick if i+1<len(self.red) else 1)
            if receipt[1] or receipt[2]!=START+tick:
                raise ValueError(('red',key,form,lane,receipt))
        self.reset()
        self.snapshot = self.b.save()

    def reset(self):
        def sides(a):
            return a[::-1] if self.seat else a
        self.b.reset(SEED,sides(self.decks),0,START,sides(self.initial),None,[],
                     forms=sides(self.flags),evo_counts=sides(self.evo),
                     levels=[[16]*8]*2,tower_levels=[16]*2,king_levels=[16]*2)

    def state(self):
        return json.loads(self.b.state_json(extra=True))

    def cmd(self,side,slot,x,y):
        return (self.seat^side,slot,*((0,0) if slot==4 else S.L.centre(x,y,self.seat)))

    def schedule(self,plan):
        actions = [(t,1,self.red_slots[i],x,y) for i,(t,_,x,y) in enumerate(self.red)]
        if self.skill:
            actions += [(t,1,4,0,0) for t in (56,76,96,116)]
        hand,queue=list(self.blue[:4]),list(self.blue[4:])
        for t,c,x,y in plan:
            slot=hand.index(c)
            actions.append((t,0,slot,x,y))
            queue.append(c)
            hand[slot]=queue.pop(0)
        result = {}
        for t,side,slot,x,y in sorted(actions):
            result.setdefault(t,[]).append(self.cmd(side,slot,x,y))
        return result

    def commands(self,cmds,cast):
        return sorted(c for c in cmds if c[1]!=4 or (not cast and self.b.check_deploy(*c)==0))

    def run(self,plan):
        self.b.load(self.snapshot)
        schedule = self.schedule(plan)
        ticks = list(schedule)+[DURATIONS[0]]
        cast = 0
        for t,end in zip(ticks,ticks[1:]):
            cmds = self.commands(schedule[t],cast)
            for cmd,receipt in zip(cmds,self.b.step(cmds,end-t),strict=True):
                if receipt[1] or receipt[2]!=START+t:
                    raise ValueError((self.key,self.form,self.lane,self.hand,plan,cmd,receipt))
                if cmd[1]==4:
                    cast=t
        for stop in DURATIONS:
            if stop>ticks[-1]:
                self.b.step([],stop-ticks[-1])
                ticks.append(stop)
            s = self.state()
            pending = int(not s['game_over'] and (active(s,0) or active(s,1)))
            if not pending or s['game_over']:
                break
        me,them = s['players'][self.seat],s['players'][1-self.seat]
        return [HP-sum(me['tower_hp']),HP-sum(them['tower_hp']),sum(COSTS[c] for _,c,_,_ in plan),
                s['tick']-START,pending,me['elixir_milli'],cast]

    def plans(self):
        yield ()
        x = self.tower
        l = 8 if x==3 else 9
        line = 5 if x==3 else 12
        inner = 7 if x==3 else 10
        far = 17-x
        target = 5 if self.lane==8 else x
        direct = self.key in DIRECT
        siege = self.key in SIEGE
        deploy = self.lane
        front = 8 if self.lane==8 else x
        # Every entry is a tap, not a claim that a building stays at that cell.
        options = {
            0:[(12,x,14),(12,far,14)],
            1:[(10,l,7),(10,line,9),(25,x,4),(12,inner,11)],
            2:[(12,17-l,13),(24,inner,12),(28,line,9)],
            3:[(10,l,10),(10,l,9),(10,inner,11),(10,line,12),(26,l,10)],
            4:[(28,front,13),(44,line,11),(60,x,9)],
            5:[(18,front,14),(36,x,11),(50,line,10)],
            6:[(10,deploy,17),(20,front,14),(30,x,11)],
            7:[(18,front,11),(35,x,8),(55,x,6)],
        }
        if direct:
            options[1]+=[(10,target,3)]
            options[2]+=[(12,target,8)]
            options[4]=[(12,target,7),(24,target,5),(40,target,6)]
            options[5]=[(18,target,4),(32,target,8),(52,target,4)]
            options[6]=[(12,target,6),(32,target,6),(60,target,6)]
            options[7]=[(t,target,y) for t,y in [(10,2),(20,3),(30,4),(40,4),(58,4),(80,4)]]
        if siege or self.key in PRESSURE:
            options[6]+=[(15,deploy,self.red[0][3])]
            options[3]+=[(10,deploy,13)]
            options[2]+=[(10,deploy,14)]
        if self.key=='mirror':
            options[7]+=[(92,target,4)]
        if self.key=='elixir-collector':
            options[0]=[(32,x,14),(32,far,14)]
            options[6].append((34,deploy,21))
        if self.key=='graveyard':
            options[4]+=[(80,target,6)]
            options[7]+=[(122,target,4),(160,target,4)]
        available=set(self.blue[:4])
        for c in sorted(available):
            for t,u,v in options[c]:
                yield ((t,c,u,v),)
        # Try paired defences and clean-up after a delay. Keep the deck and levels fixed.
        pairs = [(3,1),(3,4),(3,5),(3,7),(1,5),(1,4),(2,1),(2,4),(2,5),(4,5),
                 (1,7),(6,7),(6,5),(3,6),(7,4),(7,5),(5,1),(5,4),(4,1),(6,1),(6,3)]
        if self.press:
            pairs += [(0,7),(0,3)]
        for a,b in pairs:
            if a not in available or b not in available:
                continue
            ta,xa,ya = options[a][0]
            tb,xb,yb = options[b][0 if b==1 else 1]
            if b==7 and direct:
                tb,xb,yb=(90 if self.key=='mirror' else 108 if self.key=='graveyard' else 40,target,4)
            if a==7 and direct:
                ta,xa,ya=40,target,4
                tb=90 if self.key=='mirror' else 72
            if a==0:
                xa=far
            for i in range(3 if (a,b)==(3,1) else 1):
                if i:
                    ta,xa,ya=options[a][i]
                yield ((ta,a,xa,ya),(max(ta+20,tb),b,xb,yb))

    def refinements(self, top):
        """Try the next draws, late clean-up, different pulls and a second spell."""
        x=self.tower
        mid,near,inner=(8,5,7) if x==3 else (9,12,10)
        front=8 if self.lane==8 else x
        target=5 if self.lane==8 and self.key in DIRECT else x
        cards=self.blue[:4]
        positions={
            1:[(near,9),(mid,7),(x,4),(near,11)],
            2:[(17-mid,13),(inner,12),(target,8)],
            3:[(mid,9),(mid,10),(inner,11),(near,12)],
            4:[(front,13),(target,8),(near,10)],
            5:[(front,14),(near,10),(target,7)],
            6:[(self.lane,17),(target,7),(near,12)],
            7:[(target,4),(x,8),(front,11)]
        }
        # The first two cheap plays may unlock both the Musketeer and Cannon.
        for cheap in (4,5):
            if cheap not in cards:
                continue
            first=(10,cheap,*positions[cheap][0])
            for main in (1,3):
                if main not in self.blue[:5]:
                    continue
                for i,xy in enumerate(positions[main]):
                    pair=(first,(31,main,*xy))
                    yield pair
                    other=4-main
                    if other in self.blue[:6] and i<2:
                        for slot in (0,1):
                            yield (*pair,(52,other,*positions[other][slot]))
        # Change the timing or placement of promising plays, holding the rest fixed.
        for plan in top:
            for j,(t,card,u,v) in enumerate(plan):
                if card==0:
                    continue
                for xy in positions[card]:
                    yield plan[:j]+((t,card,*xy),)+plan[j+1:]
                for delay in (10,28):
                    if j+1==len(plan) or plan[j+1][0]-t-delay>=20:
                        yield plan[:j]+((t+delay,card,u,v),)+plan[j+1:]
            if not plan or len(plan)>2:
                continue
            used={a[1] for a in plan}
            for card in (1,3,4,5,7):
                if card in used or card not in self.blue[:4+len(plan)]:
                    continue
                cost=sum(COSTS[v] for v in used)+COSTS[card]
                if cost>9:
                    continue
                time=max(plan[-1][0]+21,80 if cost==9 else 31)
                if self.key in DIRECT and card in (4,5,7):
                    time=max(time,90 if self.key in ('graveyard','mirror') else 42)
                idx=0 if card in (1,3,7) else 1
                yield (*plan,(time,card,*positions[card][idx]))
        if self.key in DIRECT:
            for card in (4,5,7,6):
                if card not in cards:continue
                for t in (24,36,48,62,80,100,130):
                    yield ((t,card,target,4 if card==7 else 7),)
        if 6 in cards:
            for card in (1,3,4,5):
                if card in self.blue[:5]:
                    for i in (0,1):
                        yield ((10,6,self.lane,17),(31,card,*positions[card][i]))

