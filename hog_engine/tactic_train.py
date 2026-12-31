"""Collect and evaluate guide options in the installed 16-level offline engine.

No held-out response is used as a teacher. Inference sees confirmed friendly
and enemy taps, our current four cards and actual elixir. Playback needs no model.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from time import monotonic

from . import duel, native_battle as nb, tactics as t
from .native_duel import NativeGame, TOWERS_16, reference

OUT=Path(__file__).resolve().parents[1]/'output/hog_engine/hog26_tactics_1230'


def practice_game(seed,enemy,seat,connection):
    game=NativeGame(seed,'mirror',seat,connection,level=16)
    catalog=reference()['cards']
    game.decks=(nb.HOG,tuple(catalog[key]['id'] for key in enemy))
    game.names=(game.names[0],tuple(enemy))
    return game


class Illegal(ValueError):
    pass


def advance_to(g, tick):
    while g.tick-nb.START<tick:
        if g.done:
            raise Illegal('提前结算')
        g.state=nb.advance(g.engine,g.generation,g.tick,min(90,nb.START+tick-g.tick))


def play(g, moves):
    for tick,side,index,x,y in moves:
        advance_to(g,tick)
        card=g.names[side].index(index) if isinstance(index,str) else index
        player=g.state['players'][g.seat^side]
        held={o['cardId']:o['cost'] for o in player['hand']}
        key=g.decks[side][card]
        if key not in held:
            raise Illegal(f'{tick} {index} 未回手，当前手牌数 {len(held)}')
        if player['elixirRaw']<10000*held[key]:
            raise Illegal(f"{tick} {index} 费用不足，当前 {player['elixirRaw']}，需要 {10000*held[key]}")
        if len(g.step([(side,card,x,y)]))!=1:
            raise Illegal(f'{tick} {index} 落点未生效')


def readout(g):
    hp=g.hp()
    raw=[p['elixirRaw'] for p in g.state['players'][::1-2*g.seat]]
    return dict(hp=hp,raw=raw,end=g.tick-nb.START,trace=duel.digest(g.observation().decode()))


def remaining(objects, seat):
    """Living enemy troops and buildings at the cutoff. Never used for inference."""
    return sorted(o['cardId'] for o in objects if o['owner']==1-seat
                  and o['cardId']>0 and (o['maxHp'] or 0)>0 and (o['hp'] or 0)>0)


def threats(trial):
    return [remaining(g.state['objects'],g.seat) for g in trial.games]


def bypassed(objects, seat, right, hp, previous=None):
    """One level-16 Hog hit while both the Hog and the defending Cannon exist."""
    lane=4+int(right)
    before=TOWERS_16[1] if previous is None else previous[lane]
    return (before-hp[lane]==507 and nb.HOG[t.H] in remaining(objects,1-seat)
            and nb.HOG[t.C] in remaining(objects,seat))


def score(row):
    hp=row['hp']
    clean_activation=0<hp[0]<TOWERS_16[0] and hp[1:3]==TOWERS_16[1:]
    return (sum(TOWERS_16)-sum(hp[:3]),sum(TOWERS_16)-sum(hp[3:]),int(clean_activation))


class Trial:
    def __init__(self,course,right,deal,conn):
        self.course,self.right,self.deal=course,right,deal
        self.games=[practice_game(deal.seed,course.enemy,seat,conn) for seat in (0,1)]
        self.games[0].reset(deal.order)
        self.perm=self.games[0].permutation
        self.cue=course.public(right)
        self.key=t.visible(self.cue)
        self.state=None
        self.bypass=[False,False]

    def begin(self,seat):
        g=self.games[seat]
        g.history.clear()
        g._start(g.arranged_decks(self.deal.order,self.perm))
        g.check_order(self.deal.order)
        play(g,self.cue)
        player=g.state['players'][seat]
        live=tuple(nb.HOG.index(o['cardId']) for o in player['hand']),player['elixirRaw']
        if self.state is not None:
            duel.check(live==self.state,'两席已亮牌后手牌或费用不一致')
        self.state=live
        return g

    def finish(self,g,plan):
        play(g,plan)
        if self.course.mode=='push':
            self.bypass[g.seat]=False
            if plan:
                previous=g.hp()
                for tick in range(plan[-1][0]+6,self.course.duration,6):
                    advance_to(g,tick)
                    objects=g.state['objects']
                    if bypassed(objects,g.seat,self.right,g.hp(),previous):
                        self.bypass[g.seat]=True
                        break
                    if nb.HOG[t.C] not in remaining(objects,g.seat):
                        break
                    previous=g.hp()
        advance_to(g,self.course.duration)
        return readout(g)

    def pair(self,plan):
        return [self.finish(self.begin(seat),plan) for seat in (0,1)]

    def infer(self,model):
        chosen=None
        pair=[]
        for seat in (0,1):
            game=self.begin(seat)
            hand,raw=self.state
            rotate=self.course.key=='rotate'
            if self.course.key=='king-loon':
                next_card=nb.HOG.index(game.state['players'][seat]['cycle'][0]['cardId'])
                shifted=t.cannon_cycle(model,self.cue,hand,next_card,raw-178)
            else:
                choose=t.rotation_response if rotate else t.respond
                shifted=choose(model,self.cue,hand,raw-178)
            duel.check(shifted is not None,'当前手牌无可用策略')
            duel.check(chosen is None or chosen==shifted,'换边选招不同')
            chosen=shifted
            if self.course.key=='king-loon' and chosen:
                # Check the actual redraw after four accepted plays. The cue
                # and the visible fifth card are all the planner was given.
                play(game,chosen[:-1])
                advance_to(game,chosen[-1][0])
                player=game.state['players'][seat]
                duel.check(nb.HOG[t.C] in [o['cardId'] for o in player['hand']]
                           and player['elixirRaw']>=t.COST[t.C]*10000,'第二座加农炮未回手或费用不足')
                pair.append(self.finish(game,chosen[-1:]))
            elif rotate and chosen:
                play(game,chosen[:4])
                advance_to(game,chosen[4][0])
                player=game.state['players'][seat]
                live=[nb.HOG.index(o['cardId']) for o in player['hand']]
                duel.check(t.can_outcycle([*self.cue,*chosen[:4]],live,player['elixirRaw'],'cannon'),
                           '第二只野猪没有实际回手或轮转窗口已关闭')
                pair.append(self.finish(game,chosen[4:]))
            else:
                pair.append(self.finish(game,chosen))
        return chosen,pair

    def sample(self):
        results=[]
        for plan in self.course.choices(self.right):
            try:
                outcomes=self.pair(plan)
                pair=list(map(score,outcomes))
            except Illegal:
                if not plan: raise
                continue
            cost=sum(t.COST[m[2]] for m in plan)
            relative=[(a-self.cue[-1][0],s,c,x,y) for a,s,c,x,y in plan]
            value=t.loss(self.course,pair,cost)
            if self.course.mode=='finish':
                # The other lane may have been chipped during the setup.
                target=4+int(self.right)
                focused=[(s[0],TOWERS_16[1]-row['hp'][target],s[2]) for row,s in zip(outcomes,pair)]
                value=t.loss(self.course,focused,cost)
            if self.course.mode=='push' and all(self.bypass):
                value-=10000
            results.append((round(value,4),relative,pair))
        return dict(state=self.key,seed=self.deal.seed,actions=results)


def save(path,obj):
    tmp=path.with_suffix('.part')
    tmp.write_text(json.dumps(obj,separators=(',',':'),ensure_ascii=False,allow_nan=False),encoding='utf8')
    tmp.replace(path)


def signature(c):
    parts=[duel.PROFILES[duel.NATIVE],nb.HOG,repr(c),[reference()['cards'][k]['id'] for k in c.enemy]]
    if c.mode=='activate':
        parts.append('intact-princess-towers')
    return duel.digest(parts)


def train(conn,path,rounds,course_list):
    start=monotonic()
    pool=[]
    trials=0
    for i in range(rounds):
        for c in course_list:
            for right in (False,True):
                deal=t.deal(c,right,'train',i)
                target=path/'samples'/f'{c.key}-{deal.seed}.json'
                if target.exists() and (sample:=json.loads(target.read_bytes()))['version']==signature(c):
                    duel.check(sample['seed']==deal.seed and sample['state']==t.visible(c.public(right)),'训练分区不匹配')
                else:
                    try:
                        sample=Trial(c,right,deal,conn).sample()
                    except Illegal as exc:
                        print('reject',c.key,right,i,exc,flush=True)
                        continue
                    sample.update(version=signature(c))
                    save(target,sample)
                rows=sample['actions']
                trials+=len(rows)*2
                pool.append((sample['state'],[(s,p) for s,p,_ in rows]))
                best=min(rows,key=lambda x:x[0])
                print('learn',c.key,int(right),i,len(rows),best[1],best[2],trials,round(monotonic()-start),flush=True)
    model=t.fit(pool)
    if len(model)!=2*len(course_list) or len(pool)!=rounds*len(model):
        raise ValueError('部分题目缺少训练回执，未发布模型')
    return model


def validate_result(c,right,deal,model,row):
    """Independently derive the legal hand and mana at the last public event."""
    from . import native_lesson
    cue=c.public(right)
    key=t.visible(cue)
    duel.check(row['key']==c.key and row['seed']==deal.seed and row['order']==deal.order
               and row['right']==bool(right) and row['observed']==list(map(list,cue))
               and row['version']==duel.digest([signature(c),model[key]]),'专项验收牌序、题目或版本不一致')
    deck=deal.order[0].copy()
    mana=76020
    prev=0
    for tick,side,card,x,y in cue:
        mana=min(100000,mana+178*(tick-prev))
        prev=tick
        if side==0:
            mana-=t.COST[card]*10000
            duel.check(card in deck[:4] and mana>=0,'出题手牌或费用无效')
            deck[deck.index(card)]=deck.pop(4)
            deck.append(card)
    if c.key=='king-loon':
        selected=t.cannon_cycle(model,cue,deck[:4],deck[4],mana)
    elif c.key=='rotate':
        selected=t.rotation_response(model,cue,deck[:4],mana)
    else:
        selected=t.reserved_response(model,cue,deck[:4],mana)
    duel.check(selected is not None and row['plan']==list(map(list,selected))
               and tuple(map(tuple,row['plan'])) in c.choices(right),'验收指令不是策略选招')
    for wait in (False,True):
        record=native_lesson.pack(c,row,wait=wait)
        duel.check(record['games'][0]['end']==c.duration,'验收时长不符')
    if 'remaining' in row:
        enemies=row['remaining']
        duel.check(isinstance(enemies,list) and len(enemies)==2 and all(
            isinstance(ids,list) and all(type(n) is int and n>0 for n in ids)
            for ids in enemies),'验收存活对象格式不符')
    if c.mode=='push':
        for k in ('bypass','bare'):
            duel.check(isinstance(row.get(k),list) and len(row[k])==2 and
                       all(type(v) is bool for v in row[k]),'缺少同路绕炮读数')


def evaluate(conn,path,model,rounds,course_list,start=0):
    for i in range(start,start+rounds):
        for c in course_list:
            for right in (False,True):
                deal=t.deal(c,right,'test',i)
                file=path/'test'/f'{c.key}-{deal.seed}.json'
                version=duel.digest([signature(c),model[t.visible(c.public(right))]])
                if file.exists() and (cached:=json.loads(file.read_bytes()))['version']==version and 'remaining' in cached:
                    validate_result(c,right,deal,model,cached)
                    continue
                tr=Trial(c,right,deal,conn)
                plan,pair=tr.infer(model)
                enemies=threats(tr)
                extra={}
                if c.mode=='push':
                    extra['bypass']=tr.bypass.copy()
                    if len(plan)>1:
                        tr.pair(plan[-1:])
                    extra['bare']=tr.bypass.copy()
                wait=tr.pair(()) if plan else pair
                row=dict(key=c.key,right=right,seed=deal.seed,order=deal.order,permutation=tr.perm,
                         plan=plan,observed=tr.cue,pair=pair,wait=wait,version=version,remaining=enemies,**extra)
                validate_result(c,right,deal,model,json.loads(json.dumps(row)))
                save(file,row)
                print('test',c.key,int(right),i,plan,list(map(score,pair)),flush=True)


def main():
    from tools.hog_lab import mumu
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,default=OUT)
    p.add_argument('--mumu',required=True)
    p.add_argument('--train',type=int,default=2)
    p.add_argument('--test',type=int,default=3)
    p.add_argument('--start',type=int,default=0,help='验收起手首个序号')
    p.add_argument('--only',nargs='+')
    args=p.parse_args()
    courses=[c for c in t.courses() if not args.only or c.key in args.only]
    duel.check(courses and (not args.only or len(courses)==len(args.only)), '未知专项')
    duel.check(1<=args.train<=100 and 0<=args.start<=args.start+args.test<=100,'组数越界')
    for name in ('samples','test'):
        (args.out/name).mkdir(parents=True,exist_ok=True)
    with mumu.offline(args.mumu,rendered=False,background=True) as conn:
        model=train(conn,args.out,args.train,courses)
        target=args.out/('policy.json' if not args.only else 'subset.json')
        save(target,model)
        evaluate(conn,args.out,json.loads(target.read_bytes()),args.test,courses,args.start)
    print('finished',len(model),'states',args.out,flush=True)


if __name__=='__main__':
    main()
