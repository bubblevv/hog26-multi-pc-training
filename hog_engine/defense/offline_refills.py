"""Fit the last-draw opening policy using only PC training labels.

No starting deal, random seed, seat or future queue is passed to the player.
Each fork is scheduled at the actual refilling of an empty slot. Empty slots
are possible after rapid plays, even when the next card is already visible.
"""
from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path

from . import data, offline_collect as pc, offline_exam as exam, offline_last_draw as train
from . import offline_policy as policy, offline_repair as repair, offline_windows as win
from . import offline_options as op, waves as w
from .offline_review import check

OUT = train.OUT
OLD = win.OUT/'policy.json'


def stamp():
    return data.signature(Path(__file__), *(Path(m.__file__) for m in (pc,exam,train,policy,repair,win,op)),
                          OLD,OUT/'labels.json.gz',win.OUT/'labels.json')


def fills(plan):
    times = []
    for at,_,_,_ in plan:
        times.append(max(at+1,times[-1]+20 if times else 0))
    return times


def valid(plan, deal, times):
    for j,(at,k,_,_) in enumerate(plan):
        pos = deal.index(k)
        if pos>=4 and (pos-4>=j or times[pos-4]>at):
            return False
    return True


def split(plan,n):
    """All taps earlier than the nth refill must be shared across its possible previews."""
    if len(plan)<n:
        return plan
    at = fills(plan)[n-1]
    return tuple(m for m in plan if m[0]<at)


def improve(old, rows, head):
    if all(not any(v) for _,v in old.values()):
        return old
    groups = defaultdict(lambda:defaultdict(lambda:defaultdict(dict)))
    worst = max(max(hp) for _,hp in old.values())
    # The complete queue is used to generate training labels only.
    deals = {k:head+k+tuple(policy.CARDS-set(head)-set(k)) for k in old}
    for (plan,hp),times,common in rows:
        if plan[0][1] not in head[:4] or max(hp)>worst:
            continue
        item = (plan,hp)
        for key,ref in old.items():
            if not valid(plan,deals[key],times) or not policy.safe(item,ref):
                continue
            group = groups[plan[0]][key[0]][common]
            if key not in group or policy.score(item)<policy.score(group[key]):
                group[key] = item
    best = old
    for branches in groups.values():
        if len(branches)!=3:
            continue
        leaves = {}
        for options in branches.values():
            pairs = [g for g in options.values() if len(g)==2]
            if not pairs:
                break
            leaves.update(min(pairs,key=policy.branch_score))
        if len(leaves)==6 and policy.branch_score(leaves)[:4]<policy.branch_score(best)[:4]:
            best = leaves
    return best


def compile_tree(head,leaves,n=1,offset=0):
    """Store one continuation per observed card, even the last one."""
    plans = {row[0] for row in leaves.values()}
    visible = set(head)
    if len(plans)==1 and all(m[1] in visible for m in next(iter(plans))):
        return (next(iter(plans))[offset:],{})
    prefixes = {split(p,n) for p in plans}
    check(n<=3 and len(prefixes)==1,'出现未看牌先出牌的分支')
    prefix, = prefixes
    check(len(prefix)>=n and all(m[1] in visible for m in prefix),'轮转时间错误')
    branches = {}
    for key,row in leaves.items():
        draw = key[n-1] if n<3 else next(iter(policy.CARDS-visible))
        branches.setdefault(draw,{})[key]=row
    return prefix[offset:],{str(k):compile_tree((*head,k),child,n+1,len(prefix))
                            for k,child in sorted(branches.items())}


def training_rows(topic,side,labels):
    source = win.old_rows(topic,side)+data.tuples(data.read(win.OUT/'labels.json')['labels'][topic][side])
    table = dict(source)
    for p,hp in data.tuples(labels[topic][side]):
        check(table.setdefault(p,hp)==hp,'同一动作在两轮训练间结算变化')
    return table


def fit():
    old = data.read(OLD)['model']
    extra = data.read(OUT/'labels.json.gz',train.stamp())['labels']
    model = {}
    for topic in win.TOPICS:
        model[topic]=[{},{}]
        for side in pc.SIDES:
            scores = training_rows(topic,side,extra)
            rows = [(item,fills(item[0]),split(item[0],2)) for item in scores.items()
                    if item[0] and max(item[1])<=980]
            before = after = 0
            for key,entry in old[topic][side].items():
                head = tuple(map(int,key))
                hidden = sorted(policy.CARDS-set(head))
                base = repair.previous(entry[2],hidden,scores)
                picks = improve(base,rows,head)
                before += sum(bool(max(hp)) for _,hp in base.values())
                after += sum(bool(max(hp)) for _,hp in picks.values())
                if picks!=base:
                    check(all(policy.safe(picks[k],v) for k,v in base.items()),'训练时出现单席退步')
                    model[topic][side][key] = compile_tree(head,picks)
            print(topic,int(side),'misses',before,after,'changed',len(model[topic][side]),flush=True)
    path = OUT/'policy.json'
    if path.exists():
        check(json.loads(json.dumps(model))==data.read(path,stamp())['model'],
              '策略重建失败')
    else:
        data.write(path,dict(id=stamp(),model=model))
    return model


@dataclass(frozen=True)
class Step:
    actions: tuple
    children: dict
    played: tuple
    visible: frozenset

    @property
    def observe_at(self):
        return fills(self.played)[len(self.visible)-5] if self.children else None

    def resume(self,tick,hand,draw,mana):
        if (tick!=self.observe_at or type(draw)!=int or draw not in policy.CARDS-self.visible
                or str(draw) not in self.children or not all(type(k)==int for k in hand)
                or len(hand)!=len(set(hand)) or set(hand)!=self.visible-{m[1] for m in self.played}):
            return None
        return make_step(self.children[str(draw)],self.played,self.visible|{draw},tick,mana)


def make_step(tree,prior,visible,tick,mana):
    step = policy.decision(tree,prior,visible,tick,mana)
    if step is None:
        return None
    return Step(step.actions,step.branches,step.played,step.visible)


def respond(model,baseline,v):
    first = policy.respond(baseline,v)
    if first is None:
        return None
    for topic,lanes in model.items():
        for side in pc.SIDES:
            if v.seen!=op.wave(topic,side,(),0).red:
                continue
            tree = lanes[side].get(policy.opening_key(v.hand,v.next_card))
            if tree is None:
                return first
            if not tree[0] or tree[0][0][1] not in v.hand:
                return None
            return make_step(tree,(),frozenset((*v.hand,v.next_card)),v.tick,v.mana)
    return first


if __name__=='__main__':
    fit()
