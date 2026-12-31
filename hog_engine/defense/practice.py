"""用本地两阶段模型试解一波进攻。所有坐标均按速猪一方在下方。"""
import argparse
from pathlib import Path

from . import archive, audit, data, policy, rank, transition, waves as w

NAMES = {key: card['name_zh'] for key, card in w.CAT.items()}
SLUG = {v: k for k, v in NAMES.items()}
FORMS = {'base': '', 'ev1': '觉醒', 'hero': '精英'}


def scenario(deal, attacks, mana, seed):
    def index(c):
        c = c.strip()
        return int(c) if c.isdigit() else w.ORDER.index(SLUG.get(c, c))

    blue = tuple(index(c) for c in deal.replace('，', ',').split(','))
    if sorted(blue) != list(range(8)):
        raise ValueError('请按起手和轮转顺序各填一次速猪八张牌')
    if not 0 <= mana <= 10000 or not 0 <= seed < 2**31:
        raise ValueError('圣水用千分之一费表示，范围 0～10000，种子应为非负 31 位整数')
    if not 1 <= len(attacks) <= 3:
        raise ValueError('每波可指定一至三张敌牌')
    red = []
    for raw in attacks:
        parts = raw.split(':')
        if len(parts) == 4:
            parts.insert(2, 'base')
        tick, key, form, x, y = parts
        tick, x, y = map(int, (tick, x, y))
        key = SLUG.get(key, key)
        if (key, form) not in w.e.VARIANTS or not (0 <= x < 18 and 0 <= y < 32):
            raise ValueError(f'未知敌牌、形态或地图格越界 {raw}')
        if (not red and (tick != 0 or key in ('mirror', 'clone', 'elixir-collector'))
                or red and not 20 <= tick-red[-1][0] <= 300):
            raise ValueError('第一张在第 0 刻且须能起手打出，相邻敌牌间隔 20～300 刻')
        red.append((tick, key, form, x, y))
    return w.Wave(seed, blue, mana, tuple(red))


def phases(turns):
    """Only the taps executed before a new reveal belong to the current decision."""
    steps = []
    for i, turn in enumerate(turns):
        end = turns[i+1]['tick'] if i+1 < len(turns) else None
        played = tuple(m for m in turn['plan'] if end is None or m[0] < end)
        steps.append(dict(tick=turn['tick'], hand=turn['hand'], mana=turn['mana'],
                          options=turn['options'], played=played))
    return steps


def solve(wave, single, combo, budget):
    if not single or (len(wave.red) > 1 and not combo):
        raise ValueError('需要与本阶段配套的完整权重')
    if budget < 2:
        raise ValueError('至少要能对比留费与一套解牌')
    decision = policy.decide(wave, single, combo, budget, follow=True)
    pair = tuple(audit.replay(wave, decision.plan, seat, decision.push) for seat in (0, 1))
    if any(a[:3] != b[:3] for a, b in zip(pair, decision.results)):
        raise RuntimeError('逐刻结算与候选不一致')
    alternative = transition.alternative(wave, decision.plan, pair,
                                         single if len(wave.red) == 1 else combo, budget)
    return dict(wave=wave, phases=phases(decision.turns), plan=decision.plan, pair=pair, push=decision.push,
                alternative=alternative)


def describe(result):
    def label(i):
        return NAMES[w.ORDER[i]]

    wave = result['wave']
    lines = ['2.6 速猪解场  |  每刻 0.05 秒，坐标为点按格，己方在下']
    for (t, key, form, x, y), phase in zip(wave.red, result['phases'], strict=True):
        hand = '、'.join(label(i) for i in phase['hand'])
        lines.append(f"\n{t/20:.2f} 秒  对手下{FORMS[form]}{NAMES[key]} ({x}, {y})")
        lines.append(f"{phase['tick']/20:.2f} 秒  手牌 {hand}  现有 {phase['mana']/1000:.3f} 费"
                     f"  比较 {phase['options']} 套")
        if not phase['played']:
            lines.append('  先留费')
        for at, c, px, py in phase['played']:
            lines.append(f'  {at/20:.2f} 秒  {label(c)} ({px}, {py})  {w.COST[c]} 费')
    for name, r in zip(('原席', '换边'), result['pair']):
        survivors = '、'.join(f'{label(c)} {hp}/{cap}' for c, hp, cap, *_ in r.defenders) or '无'
        lines.append(f'\n{name}  我方塔损 {r.loss}  防守 {r.cost} 费  清场后反打 {r.counter}')
        lines.append(f'  {r.clear/20:.2f} 秒清场  余 {r.mana/1000:.3f} 费  参防残兵 {survivors}')
    other = result['alternative']
    if other:
        push = other['push']
        lines.append('\n反打对照  |  沿用最后一次亮牌前已打出的牌')
        if other['plan'] != result['plan']:
            lines.append('改用下列防守')
            for t, c, x, y in other['plan']:
                if t >= result['phases'][-1]['tick']:
                    lines.append(f'  {t/20:.2f} 秒  {label(c)} ({x}, {y})  {w.COST[c]} 费')
            if other['plan'] == tuple(m for m in result['plan'] if m[0] < result['phases'][-1]['tick']):
                lines.append('  不再补牌')
            for name, r in zip(('原席', '换边'), other['pair']):
                lines.append(f'  {name}  塔损 {r.loss}  防守 {r.cost} 费  参防残兵 {r.hp} 血')
        t, _, x, y = push['move']
        lines.append(f"试接野猪骑士  {t/20:.2f} 秒 ({x}, {y})  再花 4 费"
                     f"  至少留 {min(push['reserve'])/1000:.3f} 费")
        challenge = other['challenge']
        for i, name in enumerate(('原席', '换边')):
            lines.append(f"  {name}  对手不再出牌  留猪打塔 {other['pair'][i].gain}"
                         f"  接猪打塔 {push['after'][i][1]}")
        if challenge:
            t, k, x, y = challenge['reply']
            lines.append(f'对手两种情况下都在 {t/20:.2f} 秒下{NAMES[k]} ({x}, {y})')
            for i, name in enumerate(('原席', '换边')):
                a, b = challenge['hold'][i], challenge['hog'][i]
                lines.append(f'  {name}  留猪打塔 {a[1]}、我方塔损 {a[0]}'
                             f'  接猪打塔 {b[1]}、我方塔损 {b[0]}')
            if not challenge['safe']:
                lines.append('  这次拦截下，补猪未能在两席都保塔并增加输出')
        else:
            lines.append('未能在两席完成同一拦截，仅供查看无人补防时的结果')
    else:
        lines.append('\n暂不建议补猪')
    return '\n'.join(lines)


def load(out, need_combo):
    path = out/'single.npz'
    expected = archive.model_version(out)
    single, meta = rank.load(path, expected)
    if meta['stage'] != 1 or meta['blocks'] != 6:
        raise ValueError('需要全量单牌权重')
    combo = None
    if need_combo:
        combo, meta = rank.load(out/'combo.npz', expected)
        if meta['stage'] != 2 or meta['blocks'] != 6 or meta['base'] != data.sha(path):
            raise ValueError('组合权重与单牌权重不配套')
    return single, combo


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out', type=Path, default=w.OUT)
    ap.add_argument('--deal', default='3,1,2,4,5,0,6,7', help='四张起手、下一张、后三张，用逗号分隔')
    ap.add_argument('--mana', type=int, default=7607, help='初始圣水 × 1000')
    ap.add_argument('--seed', type=int, default=2026125101)
    ap.add_argument('--play', action='append', help='刻:牌名[:形态]:x:y，按次序添加')
    ap.add_argument('--budget', type=int, default=8, help='每次亮牌最多双席推演几套，包括不出牌')
    opts = ap.parse_args()
    try:
        scene = scenario(opts.deal, opts.play or ['0:royal-giant:3:17'], opts.mana, opts.seed)
        print(describe(solve(scene, *load(opts.out, len(scene.red) > 1), opts.budget)))
    except (ValueError, FileNotFoundError) as exc:
        ap.error(str(exc))
