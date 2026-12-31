"""Native opening defence with no required cards in the evaluation hand."""
from dataclasses import replace
from itertools import combinations
import json
import random

from . import duel, native_lesson, tactic_review as review, tactic_train as tr, tactics as t
from . import tactic_specialist as specialist, tactic_redraw as redraw
from .tactics import C, E, F, H, I, L, M, S, Course


HANDS = tuple(combinations(range(8),4))


def courses():
    """Supply actions, never outcomes. Train both physical seats for every candidate."""
    def topic(key,title,card,x,y,plans):
        return Course('hand-'+key,title,'S1 E1 C1 L1 M1 F1',(),((0,card,x,y),),
                      tuple(dict.fromkeys(plans)),duration=600)
    cycle=((S,3,11),(E,3,10),(I,3,11),(L,3,9),(H,14,14),(M,4,10),(F,3,12))
    hog=[((a,C,x,y),) for a,x,y in ((21,6,10),(25,7,10),(25,6,12))]
    hog+=[((10,k,x,y),(32,C,6,10)) for k,x,y in cycle]
    hog+=[((a,k,x,y),) for a in (12,26,36) for k,x,y in cycle[:4]+cycle[5:]]
    hog+=[((a,k,3,y),(b,j,3,v))
          for k,j in ((S,I),(S,E),(E,S),(M,S),(M,E),(S,L),(E,L),(I,E),(M,L),(S,F),(E,F))
          for a,y,b,v in ((15,11,36,10),(21,11,47,9),(27,12,53,9),(34,12,46,11))]
    yield topic('hog','任意起手 · 桥头野猪','hog-rider',3,17,hog)

    air=[((a,C,x,y),) for a in (10,25,44) for x,y in ((7,9),(7,10),(7,11),(8,11),(8,12))]
    air+=[((a,M,x,y),) for a in (10,20,32) for x,y in ((3,10),(5,9),(1,9),(6,10))]
    air+=[((a,F,3,y),) for a,y in ((65,12),(83,11),(94,10),(101,9),(113,9))]
    air+=[((10,k,x,y),(36,C,7,10)) for k,x,y in cycle]
    air+=[((12,k,x,y),(34,M,3,10)) for k,x,y in cycle if k!=M]
    air+=[((a,k,3,y),(b,j,3,v)) for k,j in ((M,E),(E,F),(F,E),(M,F),(I,E),(S,E),(E,M))
          for a,y,b,v in ((15,10,54,10),(35,10,74,11),(60,10,100,9),(76,10,112,9))]
    yield topic('loon','任意起手 · 桥头气球','balloon',3,17,air)

    for key,label,x,y in (('barrel','正桶',3,6),('trick','偏桶',1,4)):
        lx,ly=(3,4) if key=='barrel' else (2,2)
        bucket=[((a,L,lx,ly),) for a in (21,31,42,48)]
        bucket+=[((a,F,x,y),) for a in range(12,51,4)]
        bucket+=[((10,k,u,v),(36,L,lx,ly)) for k,u,v in (*cycle,(C,7,10)) if k!=L]
        bucket+=[((a,k,u,v),) for k in (E,S,I,M) for a in (25,34,42,50)
                 for u,v in ((x,y+2),(x,max(0,y-2)))]
        bucket+=[((a,k,x,y+2),(a+d,j,x,y-2)) for a in (22,32,39,44)
                 for d in (4,12) for k,j in ((S,E),(E,S),(I,E),(E,I),(I,S),(S,I))]
        yield topic(key,'任意起手 · '+label,'goblin-barrel',x,y,bucket)

    rg=[((a,C,x,y),) for a in (8,21) for x,y in ((5,12),(6,12),(4,14))]
    rg+=[((a,C,x,y),(a+d,k,u,v)) for k,u,v in ((S,3,14),(E,3,13),(M,4,10))
         for a,x,y,d in ((8,4,14,1),(8,6,12,2),(12,5,12,6),(21,6,12,12))]
    rg+=[((a,k,3,y),(b,j,3,v)) for k,j in ((S,C),(E,C),(S,M),(M,S),(E,M),(M,E),
                                              (S,E),(S,F),(M,L),(F,E),(S,L),(E,L))
         for a,y,b,v in ((6,13,14,12),(12,14,25,12),(20,13,38,12),(30,14,55,12))]
    rg+=[((a,k,3,y),) for k in (M,S,F,E,L) for a,y in ((10,13),(22,12))]
    yield topic('rg','任意起手 · 皇家巨人','royal-giant',3,17,rg)


def test_deal(course,right,index):
    """One deal per unordered hand, with the same visible cards on opposite lanes."""
    d=t.deal(course,right,'test',index)
    rng=random.Random(t.deal(course,False,'test',index).seed)
    head=list(HANDS[index])
    tail=sorted(set(range(8))-set(head))
    rng.shuffle(head)
    rng.shuffle(tail)
    return t.Deal(d.seed,[head+tail,d.order[1]])


def refine(course):
    """Second training round. Concentrate on hands missing the usual answer."""
    _,card,x,y=course.cue[0]
    if card=='goblin-barrel':
        # The first round showed that a Log at 36 ticks can pass the spawn
        # too early. Cycle first, then aim at the actual landing position.
        lx,ly=(3,4) if x==3 else (2,2)
        plans=[((12,k,7,10),(a,j,u,v)) for k in (S,E,I,C)
               for a,j,u,v in ((42,L,lx,ly),(48,F,x,y),(52,F,x,y))]
        plans+=[((a,k,x+dx,y+2),(b,j,x-dx,y-2))
                for k,j in ((S,E),(E,S),(S,I),(I,S))
                for dx in (-1,0,1) for a,b in ((26,44),(34,48),(41,50))]
    elif card=='balloon':
        plans=[((a,C,x,y),) for x,y in ((8,10),(8,13),(9,11),(9,12),(9,13),(9,14))
               for a in (8,25,40)]
        plans+=[((a,M,x,y),) for x,y in ((2,13),(3,14),(1,12),(4,12)) for a in (5,12)]
        plans+=[((a,C,x,y),(a+delay,E,4,10)) for x,y in ((7,11),(7,12),(8,11),(8,12))
                for a,delay in ((12,28),(20,43),(24,58))]
        plans+=[((a,C,x,y),(b,F,5,12)) for x,y in ((7,10),(7,12),(8,11))
                for a,b in ((12,64),(18,81),(24,96))]
        plans+=[((a,E,3,y),(b,F,3,10)) for a,y,b in ((43,10,91),(54,9,104),(66,10,120))]
    elif card=='hog-rider':
        plans=[((a,k,3,y),(a+d,j,3,v)) for k,j in ((S,E),(E,S),(M,E),(S,L),(M,L))
               for a,y,d,v in ((7,13,23,12),(16,13,6,12),(21,12,2,11),
                               (25,11,6,10),(30,12,2,11),(34,11,5,10))]
        plans+=[((a,S,3,12),(a+4,I,3,10)) for a in (20,25,30,35)]
    else:
        plans=[((a,k,3,14),(b,j,u,v)) for k,j in ((S,C),(E,C),(S,M),(M,S),(M,E),(E,M),
                                                   (S,L),(E,L),(M,L),(M,F),(S,F))
               for a,b,u,v in ((6,8,4,14),(8,12,5,12),(10,23,3,14),(8,36,3,12))]
    return replace(course,plans=tuple(p for p in dict.fromkeys(plans) if p not in course.plans))


def combined(path,conn=None):
    """Use separate training seeds for refinement and reject stale first-round data."""
    base={}
    policy={}
    for course in courses():
        first=fit(path,course)
        second=fit(path,refine(course),conn,start=40)
        for key,rows in first.items():
            duel.check(key not in base,'任意起手局面重复')
            policy[key]=sorted(rows+[entry for entry in second[key] if entry[1]])
        base.update(first)
    duel.check(json.loads((path/'policy.json').read_bytes())==base,'任意起手初轮策略不可复现')
    return policy


def groups(course):
    """Pack actions into legal four-card hands before native training."""
    todo=list(course.plans)
    while todo:
        hand=max(HANDS,key=lambda h:sum(all(m[1] in h for m in p) for p in todo))
        batch=tuple(p for p in todo if all(m[1] in hand for m in p))
        duel.check(batch,'没有适合这套动作的四张手牌')
        yield replace(course,hand=hand,plans=batch)
        todo=[p for p in todo if p not in batch]


def royal_course():
    """Retain the original late Cannon placements, alongside early cycle options."""
    from .skillbook import advanced
    previous=next(c for c in courses() if c.key=='hand-rg')
    known=set(previous.plans+refine(previous).plans)
    choices=list(next(c for c in advanced() if c.key=='rg').plans)
    for x,y in ((7,10),(6,10),(6,11),(7,11),(6,12),(7,12),(8,11)):
        choices.extend(((a,C,x,y),) for a in (10,25,37))
        for k,u,v in ((M,3,11),(S,3,13),(E,3,12),(L,3,10),(F,3,14)):
            choices.extend([((10,k,u,v),(25,C,x,y)),((25,C,x,y),(40,k,u,v))])
    for k,u,v in ((S,3,14),(E,3,13),(L,3,11),(F,3,14)):
        choices.extend(((a,M,3,y),(b,k,u,v)) for a,y,b in ((5,11,21),(7,14,27),(14,12,45)))
    plans=tuple(p for p in dict.fromkeys(choices) if p not in known)
    return replace(previous,key='hand-royal',title='任意起手 · 皇家巨人再练',plans=plans)


def rank(outcomes,plan):
    # The weaker seat matters more than counterpush. Never trade a princess
    # tower hit for surplus elixir or chip in an isolated defence drill.
    damage=[s[0] for scores,alive in outcomes for s in scores]
    return (any(ids for _,alive in outcomes for ids in alive),max(damage),sum(damage)/len(damage),
            sum(t.COST[m[2]] for m in plan),len(plan))


def fit(path,course,conn=None,*,start=0):
    """Two independent training orders per batch. No evaluation data required."""
    folder=path/'samples'
    if conn is not None:
        folder.mkdir(exist_ok=True,parents=True)
    result={}
    for right in (False,True):
        actions={}
        for n,group in enumerate(groups(course)):
            for i in range(2):
                d=t.deal(group,right,'train',start+2*n+i)
                f=folder/f'{d.seed}.json'
                stamp=duel.digest([tr.signature(group),d])
                choices=group.choices(right)
                if conn is not None and not f.exists():
                    trial=tr.Trial(group,right,d,conn)
                    rows=[]
                    for plan in choices:
                        try:
                            pair=trial.pair(plan)
                            rows.append([list(map(tr.score,pair)),tr.threats(trial)])
                        except tr.Illegal:
                            if not plan:
                                raise
                            rows.append(None)
                    tr.save(f,dict(stamp=stamp,rows=rows))
                sample=json.loads(f.read_bytes())
                duel.check(sample['stamp']==stamp,'任意起手训练版本不符')
                for plan,entry in zip(choices,sample['rows'],strict=True):
                    if entry is not None:
                        pair,alive=entry
                        duel.check(len(pair)==len(alive)==2 and all(len(s)==3 for s in pair),
                                   '任意起手训练缺少席位')
                        actions.setdefault(plan,[]).append(entry)
        ordered=sorted((rank(outcomes,p),p) for p,outcomes in actions.items() if len(outcomes)>=2)
        duel.check(any(not p for _,p in ordered),'没有空放对照')
        key=t.visible(course.public(right))
        result[key]=json.loads(json.dumps(ordered))
        print('fit',course.key,int(right),len(ordered),ordered[0],flush=True)
    return result


def decisions(models,cue,hand,raw,draw):
    return {name:specialist.respond(model,cue,hand,raw,next_card=draw)
            for name,model in models.items()}


def play(course,right,d,conn,models,stamp):
    """Read the real hand and next card at the tap. Check redraws before issuing."""
    trial=tr.Trial(course,right,d,conn)
    result={}
    for seat in (0,1):
        game=trial.begin(seat)
        player=game.state['players'][seat]
        draw=tr.nb.HOG.index(player['cycle'][0]['cardId'])
        actions=decisions(models,trial.cue,trial.state[0],player['elixirRaw']-178,draw)
        results={}
        for name,action in actions.items():
            pending=isinstance(action,redraw.Pending)
            if action not in results:
                if results:
                    game=trial.begin(seat)
                reveal=None
                plan=action or ()
                if pending:
                    tr.play(game,[action.first])
                    player=game.state['players'][seat]
                    live=sorted(tr.nb.HOG.index(o['cardId']) for o in player['hand'])
                    next_card=tr.nb.HOG.index(player['cycle'][0]['cardId'])
                    reveal=dict(hand=live,draw=next_card,raw=player['elixirRaw'])
                    suffix=action.continue_with(**reveal)
                    duel.check(suffix is not None,'过牌后实际手牌、下一张或费用与计划不符')
                    plan=(action.first,*suffix)
                    game_result=trial.finish(game,suffix)
                else:
                    game_result=trial.finish(game,plan)
                results[action]=(plan,reveal,game_result,tr.remaining(game.state['objects'],seat))
            plan,reveal,pair,alive=results[action]
            entry=result.setdefault(name,dict(plan=plan,recognized=action is not None,pair=[],remaining=[]))
            if pending:
                duel.check(entry.setdefault('reveal',reveal)==reveal,'过牌后两席可见信息不同')
            duel.check(entry['plan']==plan and entry['recognized']==(action is not None),
                       '实际选招随席位变化')
            entry['pair'].append(pair)
            entry['remaining'].append(alive)
    return dict(seed=d.seed,order=d.order,permutation=trial.perm,observed=trial.cue,
                version=stamp,results=result)


def validate(course,right,d,row,models,stamp):
    cue=course.public(right)
    duel.check(row['version']==stamp and row['order']==d.order and row['seed']==d.seed
               and row['observed']==list(map(list,cue)) and set(row['results'])==set(models),
               '任意起手版本、公开事件或固定牌序不符')
    hand=d.order[0][:4]
    draw=d.order[0][4]
    expected=decisions(models,cue,hand,76020,draw)
    metrics={}
    for name,action in expected.items():
        entry=row['results'][name]
        plan=action or ()
        if isinstance(action,redraw.Pending):
            # Only the auditor can read the sixth card from the original order.
            at,_,used,_,_=action.first
            reveal=dict(hand=sorted((set(hand)-{used})|{draw}),draw=d.order[0][5],
                        raw=min(100000,76020+178*at)-10000*t.COST[used]+178)
            duel.check(entry.get('reveal')==reveal,'过牌后的可见状态未复现')
            suffix=action.continue_with(**reveal)
            duel.check(suffix is not None,'过牌后选招无法复现')
            plan=(action.first,*suffix)
        else:
            duel.check('reveal' not in entry,'固定计划不应读取第二次预览')
        duel.check(entry['recognized'] is (action is not None) and
                   entry['plan']==list(map(list,plan)) and len(entry['remaining'])==2,
                   '任意起手模型选招无法复现')
        native_lesson.pack(course,dict(row,**entry))
        duel.check(all(g['end']==course.duration for g in entry['pair']),'任意起手提前截断')
        damage=[tr.score(g)[0] for g in entry['pair']]
        metrics[name]=dict(loss=damage,passed=max(damage)==0 and entry['remaining']==[[],[]],
                           cost=sum(t.COST[m[2]] for m in plan),played=bool(plan),
                           drew=any(m[2]==draw for m in plan))
    if row['results']['old']['plan']==row['results']['new']['plan']:
        for field in ('pair','remaining'):
            duel.check(row['results']['old'][field]==row['results']['new'][field],
                       '相同指令结算不一致')
    return dict(seed=d.seed,right=right,hand=sorted(hand),draw=draw,**metrics)


def summary(rows):
    result=dict(pairs=len(rows))
    for key in ('old','new'):
        entries=[r[key] for r in rows]
        result[key]=dict(passed=sum(e['passed'] for e in entries),
                         played=sum(e['played'] for e in entries),
                         loss=sum(sum(e['loss']) for e in entries),
                         cost=sum(e['cost'] for e in entries),
                         drew=sum(e['drew'] for e in entries))
    for name,a,b in (('regressed','old','new'),('improved','new','old')):
        result[name]=[r['seed'] for r in rows if r[a]['passed'] and not r[b]['passed']]
    result['worse_damage']=[r['seed'] for r in rows if sum(r['new']['loss'])>sum(r['old']['loss'])]
    return result


def evaluate(path,course,models,conn=None,*,make_deal=test_deal):
    """Same deal for both policies. Freeze the policy hash in every resumable receipt."""
    folder=path/'test'
    if conn is not None:
        folder.mkdir(exist_ok=True,parents=True)
    stamp=duel.digest([tr.signature(course),models])
    results=[]
    for right in (False,True):
        for index in range(len(HANDS)):
            d=make_deal(course,right,index)
            f=folder/f'{d.seed}.json'
            if conn is not None and not f.exists():
                row=play(course,right,d,conn,models,stamp)
                validate(course,right,d,json.loads(json.dumps(row)),models,stamp)
                tr.save(f,row)
            results.append(validate(course,right,d,json.loads(f.read_bytes()),models,stamp))
        part=summary([r for r in results if r['right']==right])
        print(course.key,int(right),part['old'],part['new'],'worse',len(part['worse_damage']),flush=True)
    duel.check(len({r['seed'] for r in results})==2*len(HANDS)
               and all({tuple(r['hand']) for r in results if r['right']==side}==set(HANDS)
                       for side in (False,True)),'验收手牌覆盖不全')
    return results


def publish(path,course,models,seed,conn,*,deal=None,display=None):
    """Publish only after an independent per-seat replay of the solution and idle."""
    row=json.loads((path/'test'/f'{seed}.json').read_bytes())
    right=bool(seed//1000%10)
    d=deal if deal is not None else test_deal(course,right,seed%100)
    validate(course,right,d,row,models,duel.digest([tr.signature(course),models]))
    trial=tr.Trial(course,right,d,conn)
    duel.check(row['permutation']==trial.perm,'示范起手映射不符')
    wait=trial.pair(())
    ids={}
    if display is not None:
        duel.check(display.public(right)==course.public(right) and display.enemy==course.enemy
                   and display.duration==course.duration,'展示题改变了敌方脚本或时长')
        course=display
    for tag in ('new','old'):
        c=replace(course,key=course.key+('-recheck' if tag=='new' else '-before'),
                  title=course.title+('' if tag=='new' else ' · 旧策略'))
        ids[tag]=review.publish(c,dict(row,**row['results'][tag],wait=wait),conn)
    return ids


def check_library(path,topics=None):
    """Verify every linked example against both policies and the common idle control."""
    from tools.hog_lab import matches
    ids=[]
    for c in courses() if topics is None else topics:
        index=json.loads((path/(c.key+'-published.json')).read_bytes())
        for seed,links in index.items():
            row=json.loads((path/'test'/f'{seed}.json').read_bytes())
            idle=None
            for tag in ('new','old'):
                key=c.key+('-recheck' if tag=='new' else '-before')
                label=c.title+('' if tag=='new' else ' · 旧策略')
                lesson=replace(c,key=key,title=label)
                stem=f'full-native-16-skill-{key}-{seed}'
                duel.check(links[tag]==[stem,stem+'-wait'],'任意起手对局编号异常')
                pair,wait=map(matches.read,links[tag])
                if idle is None:
                    idle=wait['games']
                entry=dict(row,**row['results'][tag],wait=idle)
                duel.check(pair==native_lesson.pack(lesson,entry) and
                           wait==native_lesson.pack(lesson,entry,wait=True),'入库指令或空放对照不同')
                ids.extend(links[tag])
    duel.check(len(ids)==len(set(ids)),'重复入库')
    return ids


def run(path,baseline,conn=None,*,examples=False):
    """Freeze both models before examining the 70 hands. With no connection, audit only."""
    from .tactic_certify import checked_export
    if conn is not None and not (path/'policy.json').exists():
        table={key:rows for c in courses() for key,rows in fit(path,c,conn).items()}
        checked_export(path/'policy.json',table)
    current=dict(baseline,hands=combined(path,conn))
    models={'old':baseline,'new':current}
    if conn is not None:
        checked_export(path/'specialist.json',current)
    duel.check(json.loads((path/'specialist.json').read_bytes())==current,'任意起手策略不可复现')
    report=dict(models={k:duel.digest(m) for k,m in models.items()},courses={})
    print('freeze hands',report['models'],flush=True)
    all_rows=[]
    for c in courses():
        rows=evaluate(path,c,models,conn)
        all_rows.extend(rows)
        report['courses'][c.key]=dict(summary(rows),rows=rows)
        if conn is not None and examples:
            index={}
            for right in (False,True):
                choices=[r for r in rows if r['right']==right and r['new']['passed']]
                if not choices:
                    continue
                # Show one inexpensive answer and one real redraw if available.
                selected=min(choices,key=lambda r:(r['old']['passed'],r['new']['drew']!=right,
                                                   r['new']['cost'],-sum(r['old']['loss']),r['seed']))
                index[str(selected['seed'])]=publish(path,c,models,selected['seed'],conn)
            checked_export(path/(c.key+'-published.json'),index)
    duel.check(len({r['seed'] for r in all_rows})==len(all_rows),'重复计入同一组')
    report['total']=summary(all_rows)
    if conn is not None:
        checked_export(path/'checked.json',report)
    else:
        duel.check(json.loads((path/'checked.json').read_bytes())==report,'任意起手汇总无法重建')
    return report
