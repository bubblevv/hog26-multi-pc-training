"""Local four-card exercises. No device dependencies or game client."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from dataclasses import dataclass, asdict, replace
from functools import lru_cache
from itertools import combinations
from pathlib import Path
import json
import math
import os
import random
import subprocess
import threading
import time

import dec_arena as a
from build_coach import EXE, ROOT, verify
from dec_eval import BEST, locked

OUT = ROOT / "output" / "defense"
DECK = tuple(a.FORMS[0])
CORE = (19, 45, 109, 15, 52)
PRIORITY = CORE + (84, 82, 91, 92, 87, 110, 89, 13, 18, 48, 98)
PASSIVE = {25, 26, 27, 28, 99}
DIRECT = {3, 7, 29, 30, 31, 32, 33, 100, 102, 103, 104, 105, 106}
POCKET = {52, 98, 109, 110}
AIR = {41, 42, 43, 44, 45, 56, 57, 59, 65, 67, 78, 89, 91, 165}
BRIDGE = {15, 19, 45, 81, 82, 83, 84, 87, 88, 89, 90, 91}
DEFENSIVE = (25, 6, 72, 24)
SEED = 518073

@dataclass(frozen=True)
class Task:
    tag: str
    key: str
    wave: tuple
    order: tuple
    start: int = 6
    react: int = 5
    limit: int = 420
    zone: str = 'bridge'
    side: int = 0

    def check(self):
        if len(self.order)!=8 or set(self.order)!=set(DECK) or not 0<=self.start<=10:
            raise ValueError("Invalid initial state")
        if not (1<=self.react<self.limit<=850 and 1<=len(self.wave)<=4 and self.wave[0][0]==0):
            raise ValueError("Invalid timing")
        if self.side not in (0,1) or a.BASE[self.key] not in (m[1] for m in self.wave):
            raise ValueError("Bad subject")
        for t,c,x,y in self.wave:
            if not (0<=t<self.limit and c in a.INTERNAL and 0<=x<=17 and 0<=y<=33):
                raise ValueError("Invalid attack")
        if any(x[0]+10>y[0] for x,y in zip(self.wave,self.wave[1:])):
            raise ValueError("Attacks too close")

def opening(cards):
    result=tuple(cards)
    if len(set(result))!=len(result) or not set(result)<=set(DECK):
        raise ValueError("Not a 2.6 opening")
    return result+tuple(i for i in DECK if i not in result)

def problem(cid, *, zone=None, side=0, order=None, start=6, react=5, tag=None, wave=None):
    slug=a.name(cid)
    if zone is None:
        zone=('back' if cid in {19, 91, 80} else 'center' if cid in {109,110}
              else 'outer' if cid in {52,98} else 'direct' if cid in DIRECT
              else 'structure' if cid in PASSIVE|{94,95,96,97} else 'bridge')
    if order is None:
        order=( (33,24,40,72) if cid in (109,164,12,112,4,23) else
                (24,40,72,6) if cid==52 else (25,6,7,72) if cid in AIR else
                (40,7,15,24) if cid in {92,93} else (25,6,24,72) if cid in BRIDGE else
                (7,24,33,6) if cid in {98,110} else (33,6,24,40) if cid in DIRECT|PASSIVE else
                (25,33,6,72) if cid in {77,94,95,96,97} else (24,6,40,33))
    if wave is None:
        if cid in {52,98,109,110}:
            pos={'outer':(0.5,6),'inner':(5.5,6),'front':(3,8.5),'rear':(3,3.5),
                 'center':(3,6),'deep':(3,3),'corner':(1,8)}[zone]
        elif cid in DIRECT:
            pos=(3,16.5) if cid==33 else (3,6)
        elif cid in PASSIVE|{94,95,96,97}: pos=(7,22)
        elif cid in {92,93}: pos=(4,19)
        elif zone=='back': pos=(5.5,30)
        elif zone=='wide': pos=(1,18)
        elif zone=='split': pos=(8.5,19)
        elif cid==77: pos=(8.5,19)
        else: pos=(3,18.5)
        wave=((0,cid,*pos),)
        if cid==107: wave=((0,45,2,18),(32,107,3,7))
        if cid==108: wave=((0,8,3,18.5),(15,108,3,15))
        if cid==114: wave=((0,89,3,18.5),(13,114,3,16.5))
        if cid==164: wave=((0,109,3,6),(27,164,3,4))
        if cid==101: wave=((0,101,3,18),)
        if cid==111: wave=((0,111,3,18),)
        if cid==74: wave=((0,82,3,18.5),(12,74,3,18.5))
    if side: wave=tuple((t,c,17-x,y) for t,c,x,y in wave)
    limit=620 if cid in {19,91,94,95,96,97,98,90,92,93,70} or zone=='back' else 420
    task=Task(tag or f"{slug}-{zone}-{side}",slug,tuple(wave),opening(order),start,react,limit,zone,side)
    task.check()
    return task

@lru_cache(maxsize=1)
def syllabus():
    cases=[problem(c) for c in (*PRIORITY,*sorted(set(a.BASE.values())-set(PRIORITY)))]
    for c, zones in [(19,('bridge',)),(45,('wide','back')),(109,('rear','outer','front','deep')),
                     (52,('rear','front','inner','corner')),(15,('wide',)),(84,('back',)),
                     (82,('split',)),(98,('inner','rear'))]:
        for i,z in enumerate(zones):
            cases.append(problem(c,zone=z,side=(i+1)%2))
    for c,hand,zone in [(45,(25,7,72,24),'wide'),(109,(24,6,72,40),'center'),
                        (52,(25,6,7,72),'rear'),(15,(6,24,40,72),'bridge'),
                        (19,(24,25,7,40),'back'),(84,(6,24,40,72),'bridge')]:
        cases.append(problem(c,tag=f'backup-{c}',order=hand,zone=zone,start=5))
    combos=[
        # y=26 is an invalid river cell for the enemy Night Witch in the
        # patched engine.  Keep this as a backline follow-up on a legal tile.
        (19,'night',((0,19,5.5,30),(60,58,3,22)),(25,6,72,7),8),
        (45,'freeze',((0,45,1,18),(36,107,3,7)),(25,6,7,72),7),
        (15,'quake',((0,15,1,18),(18,103,6,10)),(25,24,72,40),6),
        (52,'breakers',((0,83,3,18),(11,52,.5,6)),(33,24,72,40),5),
        (109,'tank',((0,0,3,18),(24,109,3,6)),(25,33,40,24),5),
        (84,'tornado',((0,84,3,18.5),(35,106,5,10)),(6,25,24,72),7),
        (91,'loon',((0,91,5.5,30),(63,45,2,18)),(25,6,7,72),8),
        (82,'quake',((0,82,3,18.5),(17,103,7,10)),(6,25,33,72),7),
        (92,'tesla',((0,92,4,19),(16,26,7,20)),(15,40,7,24),7),
        (13,'ram',((0,13,5.5,30),(31,81,14,18.5)),(25,24,6,40),8),
        (2,'grave',((0,2,3,18.5),(29,110,3,6)),(25,6,24,33),8),
        (21,'balloon',((0,21,3,18),(10,45,2,18)),(25,6,24,72),7)]
    for c,label,wave,hand,start in combos:
        cases.append(problem(c,tag=f'combo-{c}-{label}',wave=wave,order=hand,start=start,zone='combo'))
    return cases

def zones(cid):
    if cid==109:return ('center','rear','outer','deep','front')
    if cid in (52,98):return ('outer','rear','inner','corner','front')
    if cid in (19,84,91):return ('back','bridge')
    if cid==82:return ('bridge','split')
    if cid in BRIDGE:return ('bridge','wide')
    return (None,)

def exam(cid, replicate=0):
    rng=random.Random(SEED+cid+replicate*1000)
    groups=list(combinations(DECK,4))
    rng.shuffle(groups)
    items=[]
    for i,hand in enumerate(groups):
        order=list(hand)
        rng.shuffle(order)
        unseen=[j for j in DECK if j not in order]
        rng.shuffle(unseen)
        items.append(problem(cid,tag=f'blind-{replicate}-{cid}-{i}',order=order+unseen,
                             side=(i//3+replicate)%2,start=(3,4,5,6,7,8,9)[i%7],
                             zone=zones(cid)[i%len(zones(cid))],react=(4,6,8,10)[i%4]))
    return items

def packed(seq):
    return [len(seq), *(i for row in seq for i in row)]

@lru_cache(maxsize=1)
def warmup():
    return a.teacher_data()+a.serial(locked(BEST)["weights"])+"\n"

def header(s):
    nums=list(map(float,s.split()[1:]))
    if len(nums)<10 or (len(nums)-10)%4:
        raise ValueError("bad worker result")
    result=dict(zip(("damage","spent","leak","left","remaining","end","first","hostileHP","friendlyHP","tested"), map(int,nums[:10])))
    for field in ('leak','left'): result[field]/=100
    result["plan"]=[[int(t),int(c),x,y] for t,c,x,y in zip(*[nums[i::4] for i in range(10,14)])]
    return result

def trace_frame(s):
    ns=list(map(int,s.split()[1:]))
    if len(ns)<17 or (len(ns)-17)%7: raise ValueError("bad frame")
    bodies=[[i,team,card,x/100,y/100,hp,kind] for i,team,card,x,y,hp,kind in zip(*[ns[i::7] for i in range(17,24)])]
    return [ns[0],ns[1]/100,ns[2]/100,*ns[3:9],ns[9:13],ns[13:17],bodies]

def event(s):
    t,team,c,x,y,cost,before=map(float,s.split()[1:])
    return dict(t=int(t),team=int(team),card=int(c),x=x,y=y,cost=int(cost),before=before/100)

class Lab(AbstractContextManager):
    def __init__(self, workers=4):
        verify()
        self.local=threading.local()
        self.processes=[]
        self.pool=ThreadPoolExecutor(workers)
        self.payload=warmup()
    def worker(self):
        if not hasattr(self.local,"proc"):
            flags=subprocess.CREATE_NO_WINDOW|subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name=="nt" else 0
            p=subprocess.Popen([str(EXE)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                               text=True,encoding="ascii",creationflags=flags)
            self.processes.append(p)
            p.stdin.write(self.payload)
            p.stdin.flush()
            if p.stdout.readline().strip()!="ready":raise RuntimeError("failed to load policy")
            self.local.proc=p
        return self.local.proc
    def run(self,q,mode="manual",plan=(),*,width=5,trace=False):
        q.check()
        code={"manual":71,"search":72,"base":73}[mode]
        if len(plan)>25 or width<1 or width>18:raise ValueError("bad request")
        args=[code,int(trace),width,q.start,q.react,q.limit,*q.order,*packed(q.wave),*packed(plan)]
        p=self.worker()
        p.stdin.write(' '.join(map(str,args))+'\n')
        p.stdin.flush()
        events=[];frames=[]
        while True:
            line=p.stdout.readline()
            if line.startswith('E '):events.append(event(line))
            elif line.startswith('F '):frames.append(trace_frame(line))
            elif line.startswith('R '):
                r=header(line)
                if trace: r.update(events=events,frames=frames)
                return r
            else:raise RuntimeError(f'worker offline at {q.tag}: {line}')
    def map(self,func,items):
        return list(self.pool.map(func,items))
    def __exit__(self,*args):
        self.pool.shutdown(wait=True,cancel_futures=True)
        for p in self.processes:
            try:p.communicate(timeout=3)
            except subprocess.TimeoutExpired:p.kill();p.communicate()

def audit(q,r):
    frames=r['frames']
    if frames[0][:9]!=[0,q.start,10,6144,3584,3584,6144,3584,3584] or frames[0][9]!=list(q.order[:4]):
        raise ValueError("opening mismatch")
    if frames[-1][0]!=r['end'] or r['damage']!=13312-sum(frames[-1][3:6]) or r['left']!=frames[-1][1]:
        raise ValueError("result mismatch")
    if r['spent']!=sum(e['cost'] for e in r['events'] if e['team']==0):
        raise ValueError("spent mismatch")
    if [tuple(e[k] for k in ('t','card','x','y')) for e in r['events'] if e['team']==1]!=list(q.wave):
        raise ValueError("wave mismatch")
    hands=[list(frames[0][9]),list(frames[0][10])]
    last=[-100,-100]
    for e in r['events']:
        team=e['team']; t=e['t']
        if t<last[team]+10 or (not team and t<q.react) or e['before']<e['cost']:
            raise ValueError("illegal timing or cost")
        if e['card'] not in frames[t//2][9+team]:
            raise ValueError("undealt card")
        last[team]=t
    for a0,b0 in zip(frames,frames[1:]):
        if not 0<b0[0]-a0[0]<=2 or any(x<y for x,y in zip(a0[3:9],b0[3:9])):
            raise ValueError("nonmonotone replay")
        if not all(0<=v<=10 for v in b0[1:3]):
            raise ValueError("resource bounds")
    return True

