"""Describe November training placements. Estimate resources from confirmed events."""
from bisect import bisect_right
from collections import Counter, defaultdict
from itertools import groupby
from statistics import median
import math

import arena
from dec_arena import CARDS, OUT
import teacher
from prepare import base

HZ=20
MAX=10.
DEFENCES={"cannon","tesla","bomb-tower","inferno-tower","goblin-cage","tombstone","mortar","x-bow"}


def gain(start,end):
    if not (0<=start<=end and int(start)==start and int(end)==end):
        raise ValueError("Expected monotone 20 Hz ticks")
    def scaled(t):
        return t+max(0,t-120*HZ)+max(0,t-240*HZ)
    return (scaled(end)-scaled(start))/(HZ*2.8)


class Tracker:
    """Bounds under the configured 6/10 elixir, 2.8s and 4-card rotation assumptions.

    Input is a sequence of confirmed plays, never repeated detections of bodies.
    An inconsistency flags incomplete observations. Hidden elixir gains, champion
    effects and missed plays can all break the assumptions.
    """
    def __init__(self):
        self.low=self.high=6.
        self.tick=self.errors=self.plays=0
        self.recent={}
        self.last_cost=None
        self.unreliable=0

    def bounds(self,tick):
        added=gain(self.tick,tick)
        self.tick=tick
        self.low=min(MAX,self.low+added)
        self.high=min(MAX,self.high+added)
        return self.low,self.high

    def until(self,card):
        key=base(card)
        if self.unreliable or key not in self.recent:
            return None
        return max(0,4-(self.plays-self.recent[key]))

    def lose_track(self,tick):
        self.bounds(tick)
        self.low,self.high=0.,MAX
        self.recent.clear()
        self.unreliable=4
        self.last_cost=None
        self.errors+=1

    def _spend(self,tick,lo,hi):
        self.bounds(tick)
        if not 0<=lo<=hi<=MAX:
            raise ValueError("Invalid expenditure")
        if self.high+1e-6<lo:
            self.lose_track(tick)
        self.low=max(0.,self.low-hi)
        self.high=max(0.,self.high-lo)

    def ability(self,tick,cost=None):
        self._spend(tick,*( (0.,MAX) if cost is None else (cost,cost) ))

    def play(self,tick,card):
        self.bounds(tick)
        key=base(card)
        if key not in CARDS:
            self.lose_track(tick)
            return
        if self.until(key):
            self.lose_track(tick)
        lo=hi=CARDS[key]["cost"]
        if key=="mirror":
            previous=self.last_cost
            lo,hi=(0,MAX) if previous is None else tuple(min(MAX,x+1) for x in previous)
        elif key=="spirit-empress":
            lo=6 if self.low>=6 else 3
            hi=6 if self.high>=6 else 3
        self._spend(tick,lo,hi)
        if key!="mirror":
            self.last_cost=(lo,hi)
        self.plays+=1
        self.recent[key]=self.plays
        self.unreliable=max(0,self.unreliable-1)


def cell(x,y,flipped):
    if x is None or y is None or not (0<=x<18000 and 0<=y<32000):
        return None
    a,b=int(x//1000),int(y//1000)
    return (17-a,31-b) if flipped else (a,b)


def oriented(row):
    if row["split"]!="train":
        raise ValueError("Use only historical training games for the playbook")
    events=[(t,o,base(card),x,y) for t,o,kind,card,x,y in row["actions"]
            if kind=="play_card" and card]
    orientation=Counter(y>=16000 for _,o,c,x,y in events if o
                        and c not in ("fireball","the-log") and cell(x,y,False) is not None)
    if orientation[True]==orientation[False] or max(orientation.values())<.6*sum(orientation.values()):
        return events,None
    return events,orientation[True]>orientation[False]


def patterns(rows):
    """Placement and rotation proxies. Neither intent nor pathing is observable."""
    counters={k:dict(windows=0,placed=0,central=0) for k in ("hog-rider","royal-hogs","balloon")}
    replies=before_four=0
    for row in rows:
        events,flipped=oriented(row)
        if flipped is None:
            continue
        end=row["actions"][-1][0]
        cannons=[(t,cell(x,y,flipped)) for t,o,c,x,y in events if o and c=="cannon"]
        hog=[t for t,o,c,_,_ in events if o and c=="hog-rider"]
        enemy=[(t,c) for t,o,c,_,_ in events if not o]
        for t,card in enemy:
            if card not in counters or end-t<5*HZ:
                continue
            counts=counters[card]
            counts["windows"]+=1
            for at,point in cannons:
                if t<at<=t+5*HZ:
                    counts["placed"]+=1
                    if point and 7<=point[0]<=10 and 8<=point[1]<=12:
                        counts["central"]+=1
                    break
        ticks=[t for t,_ in enemy]
        for t,next_hog in zip(hog,hog[1:]):
            j=bisect_right(ticks,t)
            if j==len(enemy) or ticks[j]>t+5*HZ or ticks[j]>=next_hog:
                continue
            if enemy[j][1] not in DEFENCES or (j+1<len(enemy) and ticks[j+1]==ticks[j]):
                continue
            replies+=1
            # The attack does not see an opposing deployment on the same tick.
            before_four+=j+4>=len(ticks) or ticks[j+4]>=next_hog
    return dict(cannon=counters,return_hog=dict(replies=replies,before_four=before_four))


def spatial(rows):
    # Historical descriptions only. Infer orientation from the majority of our
    # non-spell placements, never from top/bottom labels or from game outcome.
    location=defaultdict(Counter)
    lanes=Counter()
    first=defaultdict(Counter)
    times=defaultdict(list)
    full=Counter()
    same_tie=flips=ambiguous=views=0
    openers=Counter()
    for row in rows:
        events,flipped=oriented(row)
        views+=1
        if flipped is None:
            ambiguous+=1
            continue
        flips+=int(flipped)
        end=row["actions"][-1][0]
        ours=[(t,c) for t,o,c,x,y in events if o]
        own_ticks=[t for t,c in ours]
        if ours:
            openers[ours[0][1]]+=1
        last_hog=defence=None
        for t,group in groupby(events,lambda r:r[0]):
            batch=list(group)
            for _,own,c,x,y in batch:
                pt=cell(x,y,flipped)
                if not own:
                    if end-t>=5*HZ:
                        full[c]+=1
                        j=bisect_right(own_ticks,t)
                        if j<len(ours) and ours[j][0]<=t+5*HZ:
                            if j+1<len(ours) and ours[j+1][0]==ours[j][0]:
                                same_tie+=1
                                continue
                            first[c][ours[j][1]]+=1
                            times[c].append((ours[j][0]-t)/HZ)
                    continue
                if pt is None:
                    continue
                location[c][pt]+=1
                if c=="hog-rider":
                    side=pt[0]>=9
                    lanes["placements"]+=1
                    lanes["bridge"]+=int(pt[1]==14)
                    lanes["wide_bridge"]+=int(pt in ((1,14),(16,14)))
                    if last_hog is not None:
                        lanes["consecutive"]+=1
                        lanes["switch"]+=int(last_hog!=side)
                    if defence is not None and 0<t-defence[0]<=10*HZ:
                        lanes["after_building"]+=1
                        lanes["other_lane"]+=int(side!=defence[1])
                    last_hog=side
            for _,own,c,x,y in batch:
                pt=cell(x,y,flipped)
                if not own and c in DEFENCES and pt is not None:
                    defence=(t,pt[0]>=9)
    places={c:dict(n=sum(counter.values()),
                  cells=[[x,y,n] for (x,y),n in counter.most_common()]) for c,counter in location.items()}
    answers={c:dict(windows=n,first=first[c],seconds=median(times[c]) if times[c] else None)
             for c,n in full.items()}
    return dict(views=views,flipped=flips,ambiguous=ambiguous,openers=openers,
                grid=[18,32],cards=places,hog=lanes,answers=answers,simultaneous_excluded=same_tie)


if __name__=="__main__":
    result=spatial(teacher.samples("train"))
    arena.save(OUT/"playbook.json",result)
    arena.save(OUT/"patterns.json",patterns(teacher.samples("train")))
    print(result["views"],result["ambiguous"],result["hog"])
    for card in ("cannon","hog-rider","musketeer"):
        print(card,result["cards"][card]["cells"][:3])
    for card in ("balloon","hog-rider","ronin","minion-giant"):
        print(card,result["answers"].get(card))
