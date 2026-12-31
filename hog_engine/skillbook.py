"""Guide-derived *options*, not solutions. Each tap is (tick, card, x, y).
Enemy commands are string slugs. Integers always index the defender's deck.
"""
from functools import lru_cache

from .tactics import Course, H, M, I, C, S, E, F, L


@lru_cache(maxsize=1)
def curriculum():
    rows = []
    def add(key, title, tags, cue, plans, mode='guard', duration=600):
        if isinstance(cue,str):
            cue = [(0,cue,3,17)]
        cards = [c for t,c,x,y in cue if isinstance(c,int)]
        plans = tuple(dict.fromkeys(tuple(p) for p in plans))
        hand = tuple(sorted(set(cards+[c for plan in plans for _,c,_,_ in plan])))
        if key=='cycle':
            hand=(H,S,E,I)  # The Log will be the next draw.
        if mode=='finish':
            hand=(H,E,L,F)  # Cycle through the other four to redraw both spells.
        if len(hand)>4:
            raise ValueError((key,hand))
        rows.append(Course(key,title,tags,hand,tuple(cue),plans,mode,duration))

    def singles(card,*points):
        return [[(t,card,x,y)] for t,x,y in points]

    def pairs(a,b,points):
        return [[(t,a,x,y),(t+d,b,u,v)] for t,x,y,d,u,v in points]

    # One public cue, with several competing solutions. Do not mirror a preferred
    # move across seats or lanes until the engine has tested both.
    block = [(0,'hog-rider',1,17)]
    add('block','三费冰人骷髅挡外侧猪','S1 I1',block,
        pairs(S,I,[(21,3,10,1,3,10),(40,3,11,1,3,10),(40,3,11,3,2,10),
                   (21,2,11,1,1,10),(28,2,11,10,1,10),(30,3,10,5,3,10),
                   (39,3,11,5,3,9),(38,3,12,9,1,10),(21,3,12,10,1,9)])+
        pairs(I,S,[(40,1,10,1,3,11),(25,3,10,5,3,10),(21,3,10,1,3,10)]))
    cannon = singles(C,(21,6,10),(25,7,10),(30,6,11),(35,7,11),(25,6,12),(22,5,11),(20,8,11))
    musk = singles(M,(21,3,10),(23,5,8),(22,6,7),(30,1,9))
    freeze = pairs(C,E,[(22,6,10,26,4,9),(21,6,12,20,4,10),(21,7,11,15,5,10)])
    double = pairs(C,M,[(21,6,10,23,1,8),(21,7,11,24,3,8),(30,6,12,22,5,6),(21,6,11,27,9,7)])
    air = pairs(M,E,[(21,3,10,25,3,9),(21,6,9,24,4,10)])
    pull = pairs(I,S,[(24,10,13,28,4,10),(32,9,12,28,5,10),(43,10,13,24,4,10),
                      (35,9,10,31,6,11),(27,8,11,35,4,10)])
    kite = singles(I,(22,10,13),(30,9,12),(41,10,13),(46,9,14),(30,8,10),(36,8,12))
    distract = singles(S,(21,5,11),(32,5,10),(38,6,11),(43,6,10),(47,7,10),(53,6,9))
    spirit = singles(E,(22,3,10),(32,4,10),(38,5,10),(46,5,9))
    log = singles(L,(21,3,7),(27,3,8),(34,3,8),(44,3,6))
    ball = singles(F,(21,3,15),(25,3,13),(32,3,12),(28,3,10))
    add('hog','中置炮拉桥头猪','C1','hog-rider',cannon+freeze+distract[:2])
    add('ram','攻城槌破盾再清人','C1 L1','battle-ram',cannon+freeze+
        pairs(C,L,[(23,6,11,46,5,7),(24,7,10,60,5,7)])+distract[:2])
    add('ride','羊骑跳桥控冲锋','E1 C1','ram-rider',cannon+freeze+spirit[:2])
    add('rg','皇家巨人锁塔前架炮','C1 M2','royal-giant',cannon+double+freeze+
        pairs(C,S,[(21,6,12,12,3,14),(21,5,13,14,3,14),(8,5,12,1,3,14),
                   (8,6,12,1,3,14),(8,4,14,1,4,14),(8,4,14,1,3,14)]))
    add('giant','巨人拉中双塔集火','C1 S1','giant',cannon+distract+double)
    add('pigs','皇家野猪拉扯与击退','F1 L1 C1','royal-hogs',ball+cannon+freeze+
        pairs(C,L,[(21,6,11,19,4,8),(22,6,12,28,4,8),(12,7,11,15,5,9),
                   (18,5,10,15,5,9),(18,7,11,15,4,9),(12,5,10,30,4,7)]))
    add('loon','气球避开死亡伤害','C1 M1 E1','balloon',musk+cannon+freeze+air+double)
    add('side-loon','外侧气球拉中','M1 C1 E1',[(0,'balloon',1,17)],cannon+freeze+musk+double+air)
    add('barrel','滚木解正桶','L1 L2',[(0,'goblin-barrel',3,6)],
        singles(L,(21,3,4),(25,3,4),(30,3,4),(36,3,4),(42,3,4))+
        pairs(S,E,[(23,3,6,4,3,9),(28,3,6,6,3,4)]))
    add('trick','识别外侧心机桶','L1 L2',[(0,'goblin-barrel',1,4)],
        singles(L,(21,3,6),(24,2,2),(27,1,2),(32,2,2),(37,1,2),(42,2,2)))
    add('drill','钻机出兵后清场','L1 S1',[(0,'goblin-drill',3,8)],
        log+pairs(S,L,[(35,3,9,42,3,5),(48,3,8,54,3,5)])+
        pairs(I,L,[(30,3,9,45,3,5),(35,3,9,80,3,5)])+
        [[(a,I,3,9),(b,S,4,8),(b+25,E,3,10)] for a in (16,28,36) for b in (48,65,82)]+
        pairs(I,L,[(21,3,9,d,3,4) for d in (80,90,100,110,120,130)]))
    add('miner','预判矿工落地围堵','S1 I1',[(0,'miner',3,8)],
        singles(S,(21,3,8),(26,3,8),(30,3,8),(35,3,9))+
        singles(I,(21,3,8),(25,3,9),(32,3,8))+pairs(S,E,[(21,3,8,6,3,10)]))
    add('wall','拦截炸弹人','E1 S1','wall-breakers',spirit+distract+log+cannon[:1])
    add('horde','冰灵冻群与火球解空','E1 F1','minion-horde',spirit+ball+musk+air)
    add('skelbar','骷髅气球破桶控时','M1 E1 L1','skeleton-barrel',musk+cannon+freeze+
        singles(L,(75,3,6),(85,3,6),(95,3,5),(105,3,5)))
    add('pekka','冰人反路风筝皮卡','I1 S1','pekka',kite+distract+pull+
        pairs(I,M,[(30,10,13,25,5,7),(38,9,12,20,6,7)])+
        pairs(I,S,[(120,9,11,120,8,9),(120,9,12,120,7,10),(120,9,11,120,7,10),
                   (120,9,11,120,5,10),(105,9,12,120,7,10),(90,9,12,120,8,9)]),duration=900)
    add('mini','一费围小皮卡','S1','mini-pekka',distract+spirit+pull)
    add('prince','骷髅断冲锋','S1 E1','prince',distract+pull+spirit+
        pairs(E,S,[(21,4,11,12,5,10),(30,5,10,18,5,8)]))
    add('ghost','皇家幽灵破隐分摊','I1 M2','royal-ghost',kite+pull+double+musk)
    add('bandit','断刺客突袭','S1 E1','bandit',distract+spirit+pull)
    add('ebarbs','双精锐分路拉扯','I1 M2','elite-barbarians',kite+pull+double+
        pairs(I,M,[(25,10,13,12,5,7),(31,9,12,19,6,6)])+
        pairs(C,M,[(12,6,10,10,4,9),(12,7,10,20,4,9),(22,6,10,10,4,9)]))
    add('king','超骑引跳开王','E3 S1','mega-knight',
        pairs(E,S,[(t,x,y,d,u,v) for t,x,y in ((27,7,11),(35,7,11),(40,7,10),(22,7,11))
                   for d,u,v in ((26,8,5),(33,8,5),(42,8,5),(50,8,5),(56,8,5))])+
        pairs(S,E,[(27,7,11,45,8,5),(35,7,11,48,8,5)])+
        pairs(E,S,[(90,8,11,75,8,5),(90,8,11,60,8,5),(90,7,10,60,8,5)])+pull,'activate',850)
    add('cracker','烟花炮手溅射开王','S1 E3','firecracker',
        [[(t,c,x,y)] for t in (22,40,55,70,85) for c in (I,S) for x,y in ((6,8),(6,9),(7,9))]+log,'activate')
    add('xbow','弩前截火与火枪拆弩','M2 C1',[(0,'x-bow',4,18)],
        pairs(I,M,[(21,4,12,16,2,13),(23,4,13,19,6,14)])+
        pairs(C,M,[(21,4,14,23,6,14),(21,5,14,25,2,13)])+
        singles(M,(21,3,14),(21,5,13),(24,4,14))+singles(F,(21,4,19)),'guard',900)
    add('mortar','迫击炮盲区拆炮','M2 C1',[(0,'mortar',4,18)],
        singles(M,(21,3,14),(21,5,14),(22,5,13))+pairs(I,M,[(21,4,9,15,3,14)])+
        pairs(C,M,[(21,5,11,16,4,14)])+singles(H,(22,1,14)))
    # Both cards in each combined threat are already visible. Earlier friendly
    # taps are fixed context. Enemy spending still has to be legal in the client.
    add('yard','骑士墓园分离清场','L4 M2 I1',[(0,'knight',3,17),(26,'graveyard',3,7)],
        pairs(I,L,[(18,4,10,d,3,4) for d in (40,60,80,100)])+
        pairs(M,L,[(20,5,7,d,3,4) for d in (42,75,100)])+
        pairs(I,M,[(18,5,11,12,5,6)])+singles(L,(86,3,4),(102,3,4))+
        [[(12,I,6,11),(25,M,x,y),(a,L,3,3)] for x,y in ((5,6),(3,4),(2,8)) for a in (78,106,133,157)]+
        [[(a,M,5,6),(b,L,3,4)] for a in (9,15) for b in (91,112,136,158)])
    add('combo','冰猪拉扯留小牌','C1 E1 S2',[(0,'ice-golem',3,17),(18,'hog-rider',3,17)],
        cannon+freeze+double+pairs(S,C,[(20,3,11,10,6,11)]))
    add('lava','天狗沉底反路抢攻','H2 M1',[(0,'lava-hound',3,27)],
        singles(H,(23,1,14),(23,16,14))+singles(M,(110,3,8),(150,5,9))+
        pairs(H,M,[(21,16,14,110,4,8),(21,1,14,120,4,8),(31,16,14,180,5,8)])+
        pairs(M,E,[(113,4,8,99,4,9)]),'trade',800)
    add('hunter','皇家巨人加猎人分散炮枪','C2 M2',[(0,'royal-giant',3,25),(140,'hunter',3,17)],
        double+cannon+freeze+pairs(M,C,[(20,5,8,12,6,12),(21,1,9,12,7,11),(12,1,10,60,6,11)])+
        [[(a,M,1,10),(a+8,C,x,y),(a+38,E,4,13)] for a in (9,18,26)
            for x,y in ((6,11),(6,13),(5,13),(5,14),(4,13))])
    add('lumber','樵夫球拉地防空','M1 I1 C1',[(0,'lumberjack',3,21),(83,'balloon',3,17)],
        double+freeze+musk+air+pairs(I,M,[(18,8,11,9,4,8),(20,9,10,12,5,7)])+
        [[(a,I,x,y),(a+6,C,7,11),(a+d,M,1,10)] for a in (9,16,23)
            for x,y in ((8,11),(9,12),(7,10)) for d in (12,23)]+
        [[(a,E,6,11),(a+5,C,7,11),(a+10,M,1,10)] for a in (10,15,20)])
    add('balloon-bats','蝙蝠球防空','E1 M1',[(0,'balloon',3,17),(20,'bats',3,17)],
        double+air+musk+freeze+ball+pairs(M,E,[(10,4,10,35,5,13),(10,2,10,9,3,13),
                                              (10,3,11,35,3,12),(20,2,10,9,4,12)])+
        [[(a,M,3,10),(a+6,C,x,y),(a+d,E,3,12)] for a in (9,18)
            for x,y in ((7,11),(6,12),(7,12)) for d in (17,28,42)])
    add('cluster','巨人后排火球兼顾塔','F1 M2',[(0,'giant',3,27),(81,'musketeer',3,27)],
        pairs(F,C,[(21,3,25,95,6,11),(25,3,24,105,7,11)])+
        pairs(C,M,[(40,7,11,34,2,9),(50,6,11,18,9,7)])+
        singles(F,(21,3,25),(33,3,23))+cannon[:3]+
        [[(a,F,3,25),(80,C,x,11),(110,M,1,9)] for a in (9,20,30) for x in (6,7)]+
        [[(a,M,1,10),(a+23,C,x,11),(116,F,3,17)] for a in (24,46,69) for x in (6,7)],'trade',750)
    add('gang','滚木打团伙留法术','L1 L2','goblin-gang',log+spirit+distract+
        pairs(E,S,[(22,3,10,22,3,9)]))
    # Offence. Always compare the extra spend to a naked Hog in the same lane.
    hog = singles(H,(21,1,14),(21,3,14),(21,16,14),(21,14,14))
    tank = pairs(I,H,[(21,1,14,5,1,14),(21,3,14,10,3,14),(21,16,14,6,16,14),(21,14,14,12,14,14)])
    push = pairs(S,H,[(21,2,14,2,1,14),(21,1,14,3,2,14),(21,3,14,5,1,14)])+pairs(E,H,[(21,2,14,5,1,14),(21,1,14,5,2,14)])
    add('bypass','贴边猪绕中置炮','H3 S3 E3',[(0,'cannon',7,21)],hog+tank+push,'attack',760)
    add('inferno','冰灵跟猪打地狱塔','E2 H3',[(0,'inferno-tower',6,21)],hog+
        pairs(H,E,[(21,1,14,d,2,14) for d in (3,8,15,20)])+push+tank,'attack',760)
    add('snipe','火枪隔河点建筑','M2 H1',[(0,'tesla',6,18)],hog+
        singles(M,(21,6,14),(22,4,14))+pairs(M,H,[(21,6,14,48,1,14),(22,4,14,54,16,14)]),'attack',760)
    add('golem','石头人沉底反路压费','H2 I2 I3',[(26,'golem',3,28)],
        hog+tank+pairs(H,M,[(21,16,14,155,4,8),(21,1,14,141,5,8)])+
        [[(21,H,16,14),(115,C,7,11),(216,M,4,8)]],'trade',850)
    add('hog-kite','野猪拉走追兵','H4',[(0,'mini-pekka',4,17)],hog+
        singles(H,(39,8,11),(43,9,11),(48,8,10),(36,7,12))+distract,'trade')
    add('log-push','猪后滚木解骷髅海','L3 S2',[(0,H,1,14),(40,'skeleton-army',3,21)],
        singles(L,(15,3,14),(21,3,14),(24,2,14),(27,3,14),(34,3,14))+singles(F,(21,3,23)),'attack')
    add('fire-push','火球打守猪野蛮人','F1 F2',[(0,H,1,14),(37,'barbarians',3,23)],
        singles(F,(15,3,24),(21,3,24),(25,3,25),(31,3,23))+singles(L,(21,3,14)),'attack')
    add('convert','火枪守后接猪反打','M3 I2',[(0,'minions',3,17),(21,M,3,9),(80,'skeletons',15,26)],
        hog+tank+pairs(H,E,[(21,1,14,4,2,14),(32,3,14,15,3,14)]),'trade')
    add('kite-loon','冰人护枪过桥','I2 M3',[(0,'balloon',3,17),(21,M,4,10),(113,'ice-spirit',4,26)],
        hog+tank+singles(I,(21,3,14),(26,4,14)),'trade')
    # The first Hog draws the building. Four cheap cards are actually played
    # before offering another Hog. None of the opponent's queue is a feature.
    add('cycle','抢在第二座炮前转猪','H1 C3 S2',
        [(0,H,1,14),(21,'cannon',6,21),(45,S,8,6),(75,E,3,14),(110,I,3,14),(158,L,3,14),
         (343,'knight',3,27)],hog,'attack',940)
    # Append new topics to preserve all previous deal IDs. Keep same-lane tests
    # separate from open decisions where opposite-lane pressure is desirable.
    for name,x,y in [('push-deep',7,22),('push-high',7,20),('push-mid',8,21)]:
        add(name,f'同路猪推检验 · 炮位 {x+1} 列 {y+1} 行','H3 S3 E3',[(0,'cannon',x,y)],
            hog[:2]+push+pairs(S,H,[(20,2,14,d,1,14) for d in (1,4,6,10)])+
            pairs(E,H,[(20,2,14,d,1,14) for d in (1,4,6,10)]),'push',640)
    add('no-log','无滚木解后桶','S1 E1',[(0,'goblin-barrel',3,4)],
        pairs(S,E,[(a,3,4,d,3,8) for a in (20,27,34,41) for d in (4,11)])+
        pairs(I,S,[(a,3,4,6,3,4) for a in (16,24,32)])+singles(F,(21,3,5),(28,3,5),(36,3,5)))
    add('no-cannon','无炮接内侧猪','S1 I1 E1',[(0,'hog-rider',4,17)],
        pairs(S,I,[(a,3,11,d,3,10) for a in (23,30,36,40) for d in (1,5)])+
        pairs(S,E,[(a,4,11,6,3,9) for a in (20,28,36)])+
        pairs(M,E,[(a,4,10,10,3,9) for a in (10,18,25)]))
    add('save-log','冰灵挡团伙后留滚木解桶','L2 E1',[(0,'goblin-gang',3,17),(23,E,3,10),
        (84,'goblin-barrel',3,6)],singles(L,(21,3,4),(28,3,4),(35,3,4),(42,3,4))+
        pairs(S,L,[(9,3,9,d,3,4) for d in (15,24,33)])+singles(S,(25,3,6),(33,3,7)))
    add('pull-hog','野猪中路拉小皮卡','H4',[(0,'mini-pekka',3,18)],
        singles(H,*[(a,x,y) for x,y in ((8,11),(9,11),(7,10),(8,9),(6,11))
                     for a in (36,46,56,66,76)]),'trade')
    add('musk-snipe','火枪隔河配同路猪','M2 H1',[(0,'tesla',5,18)],
        hog[:2]+pairs(M,H,[(21,x,14,d,1,14) for x in (3,5,7) for d in (26,47,74,95)]),'attack',760)
    add('double-lane','中置炮接猪再滚木防另路桶','C1 L2',
        [(0,'hog-rider',3,17),(21,C,7,11),(42,'goblin-barrel',14,6)],
        singles(L,(21,14,4),(28,14,4),(35,14,4),(42,14,4))+
        pairs(E,L,[(10,4,9,d,14,4) for d in (14,21,28)])+singles(E,(20,14,7),(32,14,7)))
    add('finish','法术回手后斩杀残塔','F3 L3',
        [(0,H,1,14),(1,E,1,14),(135,L,3,14),(222,F,3,25),(300,S,14,1),
         (425,C,8,8),(550,I,14,1),(940,M,14,1),(1140,'knight',14,30)],
        singles(F,(15,3,25))+singles(L,(15,3,14))+
        pairs(F,L,[(15,3,25,7,3,14)])+pairs(L,F,[(15,3,14,8,3,25)]),'finish',1260)
    return tuple(rows)


# IDs are permanent. Keep the original 54 topics reproducible, including their hands.
EXTRA_IDS={'barrel-free':100,'push-edge':101,'drill-back':102,'outer-ice':103,
           'back-block':104,'back-king':105,'back-pekka':106,'back-rg':107}

# Paired level-16 placement probes. The outermost tile at the river is
# unavailable in both seats. The same file one row further back is playable.
BRIDGE_CELLS=tuple((x,y) for y in range(17,23) for x in range(6) if (x,y)!=(0,17))
BRIDGE_ANCHORS=tuple((x,y) for x,y in BRIDGE_CELLS if y in (17,18,20) or (y==19 and x<2))
EXTRA_IDS.update({f'block-{x}-{y}':120+(y-17)*6+x for x,y in BRIDGE_CELLS})
EXTRA_IDS.update({f'rg-{y}':160+y-18 for y in range(19,23)})
EXTRA_IDS['push-tech']=165
EXTRA_IDS['rotate']=166
EXTRA_IDS.update({f'pressure-{i}':170+i for i in range(5)})
EXTRA_IDS.update({f'series-{i}':180+i for i in range(8)})
EXTRA_IDS.update({key:190+i for i,key in enumerate((
    'gang-cheap','drill-save','drill-deep-save','king-spirit','king-dragon',
    'king-barrel','king-loon','king-mortar','king-wizard','king-bowler'))})
EXTRA_IDS.update({key:200+i for i,key in enumerate((
    'king-bandit','king-magic','king-miner','king-baby','king-loon-center',
    'king-dragon-chain','king-spirit-chain'))})
EXTRA_IDS.update({f'hand-{key}':210+i for i,key in enumerate((
    'hog','loon','barrel','trick','rg'))})
EXTRA_IDS['hand-royal']=215
for batch in range(4):
    suffix=f'-{batch}' if batch else ''
    EXTRA_IDS.update({f'hand-{key}{suffix}':216+5*batch+i for i,key in enumerate((
        'siege','mirror','air','bait','offset'))})
EXTRA_IDS.update({f'hand-reveal-{i}':236+i for i in range(4)})
EXTRA_IDS.update({f'hand-control-{i}':240+i for i in range(4)})
EXTRA_IDS.update({f'hand-cycle-{i}':244+i for i in range(4)})
for batch in range(12):
    suffix='' if batch==0 else f'-{batch}'
    EXTRA_IDS.update({f'hand-{key}{suffix}':250+4*batch+i for i,key in enumerate((
        'guard','block','catch','cover'))})


def bridge_course(x,y,plans,when=0):
    if (x,y) not in BRIDGE_CELLS:
        raise ValueError('该位置没有通过双席下猪检查')
    return Course(f'block-{x}-{y}',f'三费挡猪 · 距边{x}格 · 后移{y-17}格','S1 I1',(I,S),
                  ((when,'hog-rider',x,y),),tuple(dict.fromkeys(plans)),duration=600+when+10*(y-17))


@lru_cache(maxsize=2)
def bridge_courses(complete=False):
    """Development suggestions only. The six fields are tick, x and y for
    Skeletons then Ice Golem. Actual order follows the two timestamps.
    """
    import json
    from pathlib import Path
    candidates=json.loads(Path(__file__).with_name('bridge_options.json').read_bytes())
    if complete:
        extra=json.loads(Path(__file__).with_name('bridge_extra.json').read_bytes())
        if candidates.keys() & extra.keys():
            raise ValueError('新旧训练点重复')
        candidates.update(extra)
    courses=[]
    for x,y in (BRIDGE_CELLS if complete else BRIDGE_ANCHORS):
        plans=list(curriculum()[0].plans)
        if (x,y)!=(1,17):
            plans.extend(tuple(sorted(((a,S,u,v),(b,I,i,j))))
                         for a,u,v,b,i,j in candidates[f'{x}-{y}'])
        courses.append(bridge_course(x,y,plans))
    return tuple(courses)


@lru_cache(maxsize=1)
def refined():
    """Expanded native candidates. Coordinates are from the defender's left."""
    from dataclasses import replace
    book={c.key:c for c in curriculum()}

    def extend(key,plans,**changes):
        c=book[key]
        book[key]=replace(c,plans=tuple(dict.fromkeys((*c.plans,*plans))),**changes)

    extend('hunter',[
        ((a,M,1,10),(b,C,x,y),(d,k,u,v))
        for a,b,x,y,d,k,u,v in ((17,77,6,12,94,E,4,13),(17,77,6,11,87,S,3,14),
          (12,72,6,12,89,S,4,14),(17,65,5,12,82,S,4,14),(17,85,6,12,86,E,3,12))
    ],hand=(M,C,E,S))
    extend('lumber',[
        ((a,E,x,y),(a+6,C,8,cy),(a+12,M,mx,my))
        for a,x,y,cy,mx,my in ((7,7,11,11,3,11),(20,6,11,12,1,10),(7,6,12,11,3,11),
                                (10,7,11,11,3,11),(20,7,11,11,4,10))])
    extend('drill',[
        ((a,I,x,y),(b,S,u,v),(d,L,3,4))
        for a,x,y,b,u,v,d in ((16,4,8,40,3,7,85),(16,4,8,48,3,8,93),
                              (24,3,8,48,3,7,93),(24,2,8,48,4,8,93),(24,3,9,48,3,7,93))])
    extend('drill',[((a,k,3,y),(b,L,3,4)) for k in (S,E) for a in (44,51,58,65)
                    for y in (7,8) for b in (85,95,105)])
    bait=(((30,E,3,11),(62,I,4,11)),((40,E,4,12),(72,I,3,12)),((40,E,3,13),(72,I,4,11)))
    extend('gang',bait,hand=(E,S,I,L))
    extend('save-log',[],hand=(E,I,L,S),title='团伙后接桶 · 冰灵冰人留滚木',
           cue=((0,'goblin-gang',3,17),*bait[0],(84,'goblin-barrel',3,6)))
    for key in ('push-deep','push-mid','push-high'):
        extend(key,[((21,H,x,y),) for x,y in ((0,14),(0,13),(1,13),(1,12))]+
                   [((20,k,x,14),(20+dt,H,h,14)) for k in (E,S)
                    for x,h in ((1,0),(2,0),(3,1)) for dt in (2,7)])
    for key,original,title,cue in (
        ('barrel-free','no-log','无滚木解偏后桶',((0,'goblin-barrel',3,5),)),
        ('push-edge','push-mid','远置炮 · 同路贴边猪',((0,'cannon',8,24),)),
        ('drill-back','drill','后移一格的钻机',((0,'goblin-drill',3,9),)),
        ('outer-ice','combo','冰人接外侧猪',((0,'ice-golem',3,17),(18,'hog-rider',1,17)))):
        book[key]=replace(book[original],key=key,title=title,cue=cue)
    for original,delays in (('block',(8,9,10,11,12)),('king',(14,17,20,23)),
                            ('pekka',(20,24,27,30)),('rg',(20,24,27,30))):
        c=book[original]
        key='back-'+original
        tick,k,x,y=c.cue[0]
        plans=tuple(tuple((a+d,card,u,v) for a,card,u,v in p) for p in c.plans for d in delays)
        book[key]=replace(c,key=key,title='后移一格 · '+c.title,cue=((tick,k,x,y+1),),plans=plans)
    return tuple(book.values())


@lru_cache(maxsize=1)
def advanced():
    """Fourth set. Preserve the original two-seat tests and their seed IDs."""
    from dataclasses import replace
    from pathlib import Path
    import json
    topics={c.key:c for c in refined()}
    options=json.loads(Path(__file__).with_name('advanced_options.json').read_bytes())

    def extend(course,plans):
        extra=(tuple(map(tuple,p)) for p in plans)
        topics[course.key]=replace(course,plans=tuple(dict.fromkeys((*course.plans,*extra))))

    for key in ('drill','drill-back'):
        extend(topics[key],options[key])
    extend(topics['back-block'],next(c.plans for c in bridge_courses() if c.key=='block-1-18'))
    for y in range(18,23):
        base=topics['back-rg']
        if y>18:
            base=replace(base,key=f'rg-{y}',title=f'皇家巨人后移{y-17}格 · 炮位与围堵',
                         cue=((0,'royal-giant',3,y),),plans=topics['rg'].plans,duration=780)
        extend(base,options[f'rg-{y}'])
    hog=(30,H,0,12)
    plans=[(hog,)]+[((tick,k,x,y),hog) for tick in (21,23,24,25,27)
                    for k in (S,E) for x,y in ((2,12),(1,13))]
    topics['push-tech']=replace(topics['push-mid'],key='push-tech',title='骷髅兵猪推 · 贴边后移两格',
                                cue=((0,'cannon',8,23),),plans=tuple(plans))
    return tuple(topics.values())


def series():
    """Enemy scripts only. No friendly plays, including before the second tap."""
    cases=[]
    for unit,label,hand in (('goblin-gang','团伙',(E,I,S,L)),('hog-rider','野猪',(C,E,S,L))):
        for other in (False,True):
            for x,y,kind in ((3,6,'正桶'),(1,4,'偏桶')):
                name=label+'接'+('另路' if other else '同路')+kind
                cue=((0,unit,3,17),(84,'goblin-barrel',17-x if other else x,y))
                cases.append(Course(f'series-{len(cases)}','两波选招 · '+name,'L2',hand,cue,(),duration=684))
    return tuple(cases)


def rotation_and_push():
    """Choose the four intermediate taps and the second Hog after a visible Cannon."""
    from dataclasses import replace
    base=next(c for c in advanced() if c.key=='push-tech')
    tank=[((tick,I,2,13),(30,H,0,12)) for tick in (21,22,23,24,25,26,27)]
    push=replace(base,title='同路绕炮 · 冰人或小牌推猪',plans=base.plans+tuple(tank),hand=(H,I,E,S))
    # Offsets are relative to the observed Cannon at tick 21. No future taps
    # by the opponent are available here. The hog is redrawn after card four.
    plans=[]
    for lane in (1,16):
        for at in (342,358,383):
            for start in (24,35):
                for order in ((S,E),(E,S)):
                    placements={S:(8,6),E:(3,14)}
                    plans.append(((start,order[0],*placements[order[0]]),
                                  (start+30,order[1],*placements[order[1]]),
                                  (89,I,3,14),(137,L,3,14),(at,H,lane,14)))
    rotation=Course('rotate','见炮后四卡过牌 · 第二轮野猪','H1 C3 S2',(H,S,E,I),
                    ((0,H,1,14),(21,'cannon',6,21)),tuple(plans),'attack',940)
    return rotation,push


def pressure():
    """Unrestricted lane choice, distinct from the assisted-bypass exam."""
    plans=[]
    for right in (False,True):
        for x,y in ((1,14),(3,14),(0,12)):
            plans.append(((30,H,17-x if right else x,y),))
        for k,x,y,hx,hy in ((I,2,13,0,12),(S,2,12,0,12),(E,2,14,1,14),
                            (S,3,14,1,14),(I,3,14,1,14)):
            plans.append(((24,k,17-x if right else x,y),(30,H,17-hx if right else hx,hy)))
    return tuple(Course(f'pressure-{i}',f'见炮选路 · 炮位 ({x},{y})','H1 H3',
                        (H,S,E,I),((0,'cannon',x,y),),tuple(plans),'attack',640)
                 for i,(x,y) in enumerate(((7,20),(7,22),(8,21),(8,23),(8,24))))
