"""Two seats of a short native exercise. Stop at the measured boundary, not a verdict."""
from . import duel, native_battle as nb
from .duel import check, integer
from .native_duel import TOWERS_16, reference


def pack(course,row,*,wait=False):
    moves=[]
    for t,side,c,x,y in [*row['observed'],*([] if wait else row['plan'])]:
        moves.append([t,side,course.enemy.index(c) if side else c,x,y])
    lesson=dict(title=course.title,enemy=list(course.enemy),moves=moves,permutation=row['permutation'],
                response=len(row['observed']),wait=wait)
    r=dict(format=duel.FORMAT,engine=duel.NATIVE,profile=duel.PROFILES[duel.NATIVE],opponent='practice',
           order=row['order'],level=16,seed=row['seed'],games=row['wait' if wait else 'pair'],lesson=lesson)
    return validate(dict(r,checksum=duel.checksum(r)))


def validate(r):
    check(set(r)=={'format','engine','profile','opponent','order','level','seed','games','lesson','checksum'}
          and r['engine']==duel.NATIVE and r['format']==duel.FORMAT and r['opponent']=='practice'
          and r['profile']==duel.PROFILES[duel.NATIVE] and type(r['level']) is int and r['level']==16
          and integer(r['seed'],2**31-1),'原生专项引擎或版本不正确')
    a=r['lesson']
    check(isinstance(a,dict) and set(a)=={'enemy','title','moves','response','permutation','wait'}
          and isinstance(a['title'],str) and 0<len(a['title'])<=46 and a['title'].isprintable()
          and type(a['wait']) is bool,'专项字段有误')
    duel.check_order(r['order'])
    duel.check_order(a['permutation'])
    cards=reference()['cards']
    enemy=a['enemy']
    check(isinstance(enemy,list) and len(enemy)==8 and all(
        isinstance(k,str) and k in cards and 26000000<=cards[k]['id']<28000020
        and not 26000089<=cards[k]['id']<27000000 for k in enemy)
        and len(set(enemy))==8,'陪练卡组不正确')
    check(isinstance(r['games'],list) and len(r['games'])==2,'需要两个席位')
    for g in r['games']:
        check(isinstance(g,dict) and set(g)=={'end','hp','raw','trace'}
              and integer(g['end'],2000) and g['end']>0 and isinstance(g['trace'],str)
              and len(g['trace'])==64 and all(i in '0123456789abcdef' for i in g['trace'])
              and isinstance(g['hp'],list) and len(g['hp'])==6
              and all(integer(n,cap) for n,cap in zip(g['hp'],TOWERS_16*2))
              and isinstance(g['raw'],list) and len(g['raw'])==2
              and all(integer(n,100000) for n in g['raw']),'专项结算字段有误')
    end=r['games'][0]['end']
    check(end==r['games'][1]['end'],'练习时长不同')
    moves=a['moves']
    check(isinstance(moves,list) and 1<=len(moves)<=40 and integer(a['response'],len(moves))
          and a['response']>0 and (not a['wait'] or a['response']==len(moves)),'专项指令数有误')
    last=-1
    decks=[row.copy() for row in r['order']]
    for j,move in enumerate(moves):
        check(isinstance(move,list) and len(move)==5 and all(type(n) is int for n in move),'专项指令格式有误')
        tick,side,card,x,y=move
        check(last<tick<end and side in (0,1) and 0<=x<18 and 0<=y<32
              and card in decks[side][:4] and (not side or j<a['response']),'专项手牌、落点或时刻不符')
        hand=decks[side]
        hand[hand.index(card)]=hand.pop(4)
        hand.append(card)
        last=tick
    check(moves[a['response']-1][1]==1 and r['checksum']==duel.checksum(r),'专项出题或校验失败')
    return r


def summary(r):
    a=r['lesson']
    attack=a['moves'][a['response']-1]
    return dict(title='专项 · '+('右' if attack[3]>=9 else '左')+'路 · '+a['title']+
                (' · 不补牌' if a['wait'] else ' · 模型'),
                enemy=a['enemy'][attack[2]],losses=[sum(TOWERS_16)-sum(g['hp'][:3]) for g in r['games']],
                gains=[sum(TOWERS_16)-sum(g['hp'][3:]) for g in r['games']])


def replay(r,seat,connection):
    from .tactic_train import practice_game,play,advance_to,readout
    validate(r)
    check(integer(seat,1),'席位错误')
    a=r['lesson']
    g=practice_game(r['seed'],a['enemy'],seat,connection)
    g.reset(r['order'])
    check(g.permutation==a['permutation'],'专项洗牌变化')
    play(g,a['moves'])
    advance_to(g,r['games'][seat]['end'])
    check(readout(g)==r['games'][seat],'专项复算失败')
    return g.hp()
