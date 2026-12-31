"""Expand a compact recipe in memory. All coordinates use Hog's viewpoint."""
from . import engine as e


def delayed(plan):
    """Move the whole Hog response ten ticks later. Keep the enemy script untouched."""
    if not plan:
        raise ValueError('留费方案没有可以延后的出牌')
    return [[t+10,c,x,y] for t,c,x,y in plan]


def validate(plan, hand):
    if not isinstance(plan, (tuple, list)) or len(plan) > 8:
        raise ValueError('每次最多试出八张牌')
    available = list(e.HANDS[hand])
    last = -10
    for play in plan:
        if (not isinstance(play, (tuple, list)) or len(play) != 4 or
                not all(type(n) is int for n in play)):
            raise ValueError('每步需要整数刻、卡号和格子坐标')
        t, card, x, y = play
        if not last + 20 <= t <= 480:
            raise ValueError('首手最早 0.50 秒，出牌至少间隔 1 秒，末手不晚于 24 秒')
        if card not in available[:4]:
            raise ValueError('该牌尚未转到手里，请检查出牌次序')
        if not 0 <= x <= 17 or not 0 <= y <= 31:
            raise ValueError('落点超出战场')
        slot = available.index(card)
        available[slot] = available.pop(4)
        available.append(card)
        last = t


def tile(n):
    return round(n/e.TILE, 3)


def levels(s, seat):
    """Use the starting towers, in the same Hog-first order as frame()."""
    towers = {(u[1]^seat, u[4]): u[21] for u in s['entities'] if u[4]>=0}
    return dict(unit_levels=[16]*2, tower_levels=[towers[i,1] for i in (0,1)],
                king_levels=[towers[i,0] for i in (0,1)])


def frame(s, seat, deck):
    """Compact transfer only. ID fields refer to the local simulator catalogue."""
    def y(n):
        return tile(32*e.TILE-n if seat else n)

    me, foe = s['players'][seat], s['players'][1-seat]
    return dict(
        hp=me['tower_hp']+foe['tower_hp'],
        mana=[me['elixir_milli'],foe['elixir_milli']],
        # A second tap before the draw cooldown ends leaves a temporary empty slot.
        hand=[None if i == -1 else deck[i] for i in me['hand']], draw=deck.get(me['next_card']),
        units=[[u[0],u[1]^seat,u[27],u[3],tile(u[5]),y(u[6]),u[7],u[8],
                u[11],*u[17][:1],u[17][1]*(-1 if seat else 1),u[16],
                int(u[10]),u[18],tile(u[9]),u[21]]
               for u in s['entities'] if u[4]<0 and u[7]>0],
        shots=[[p[0]^seat,tile(p[1]),y(p[2]),tile(p[3]),y(p[4]),p[7],p[8],p[9],p[5]]
               for p in s['projectiles']],
        spells=[[p[0]^seat,p[1],p[2],tile(p[3]),y(p[4]),tile(p[5]),y(p[6]),tile(p[18])]
                for p in s['spells']],
        areas=[[a[2]^seat,a[0],tile(a[4]),y(a[5]),tile(a[8])] for a in s['areas']])


def trace(case, plan, expected=None):
    """Step every tick. Check against the independent batched outcome before displaying it."""
    validate(plan,case.hand)
    if expected is None:
        expected=case.run(plan)
    case.b.load(case.snapshot)
    schedule=case.schedule(plan)
    deck={case.ids[key]:i for i,key in enumerate(e.S.ORDER)}
    labels={(t,0):e.S.ORDER[c] for t,c,x,y in plan}
    labels.update({(t,1):k for t,k,x,y in case.red})
    frames, events, hits = [], [], []
    seat, cast, live = case.seat, 0, max(t for t,_ in labels)+1
    for t in range(expected[3]+1):
        s=case.state()
        if t==0:
            ranks=levels(s,seat)
        if s['tick']!=e.START+t:
            raise RuntimeError('引擎时钟与对局指令不同步')
        f=frame(s,seat,deck)
        if t:
            for i,(before,after) in enumerate(zip(frames[-1]['hp'],f['hp'])):
                if before!=after:
                    hits.append([t,i,before-after])
                    live=t
        if f['units'] or f['shots'] or f['spells'] or f['areas']:
            live=t
        frames.append(f)
        if t==expected[3] or s['game_over']:
            break
        cmds=case.commands(schedule.get(t,[]),cast)
        for cmd,receipt in zip(cmds,case.b.step(cmds,1),strict=True):
            team,slot,x,y=cmd
            card,error,tick,px,py=receipt
            if error or tick!=e.START+t:
                raise ValueError(f'第 {t} 刻出牌失败，请检查圣水、时间和落点')
            side=team^seat
            skill=slot==4
            if skill:
                cast=t
                key,cost=case.key,case.skill['cost']
            else:
                key=labels[t,side]
                if case.ids[key]!=card:
                    raise RuntimeError(f'第 {t} 刻出现意外轮转')
                cost=s['players'][team]['hand_costs'][slot]
            tap=None if skill else [x//e.TILE,(32*e.TILE-y if seat else y)//e.TILE]
            at=[tile(px),tile(32*e.TILE-py if seat else py)]
            events.append(dict(t=t,key=key,side=side,cost=cost,skill=skill,tap=tap,at=at))
    result=[e.HP-sum(f['hp'][:3]),e.HP-sum(f['hp'][3:]),
            sum(v['cost'] for v in events if not v['side']),t,
            int(not s['game_over'] and (e.active(s,0) or e.active(s,1))),f['mana'][0],cast]
    if result!=expected:
        raise RuntimeError(f'逐刻回放与快速计算不符 {result} / {expected}')
    # Discard idle tails after the last counterattack, keeping a short visual hold.
    return dict(frames=frames[:live+16], events=events, hits=hits, result=result,
                ended=s['game_over'], acted=case.acting, **ranks)
