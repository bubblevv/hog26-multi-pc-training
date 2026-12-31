"""Single native 2.6 specialist for isolated public waves.

Build only from training and development receipts. No exam identifier, seed,
seat, hidden queue, or future command is an input to an action decision.
"""
import argparse
import json
from pathlib import Path

from . import duel, skillbook, tactic_review as review, tactic_scout as scout
from . import tactic_series as series, tactic_train as train, tactics as t


def build(root):
    """Reconstruct the frozen tables, keeping incompatible objectives apart."""
    advanced=root/'v4/advanced'
    base=review.refit(advanced,skillbook.advanced(),2)
    bridge=review.refit(root/'v4/complete',skillbook.bridge_courses(complete=True),2)
    attack=review.refit(root/'v4/pressure',skillbook.pressure(),2)
    cycle=review.refit(root/'v4/next',skillbook.rotation_and_push(),2)
    extras={}
    for name in ('gang-cheap','drill-save','drill-deep-save','king-barrel'):
        courses=scout.shortlist(root/'v6/dev',only=[name])
        path=root/'v6'/('gang' if name=='gang-cheap' else name)
        extras[name]=review.refit(path,courses,2)
    cheap=extras.pop('gang-cheap')
    follow=series.fit_openers(root/'v6/openers',base,extra=cheap)
    for key,ranked in cheap.items():
        cost,plan=ranked[0]
        duel.check(cost==180 and len(plan)==2 and {m[2] for m in plan}=={t.S,t.E},
                   '单独两费防团伙未通过训练检查')
        # Prefer the least expensive clean option, keeping the other plans
        # when the current hand cannot play both cycle cards.
        follow[key]=[ranked[0]]+[p for p in follow[key] if p[1]!=plan]
    follow.update(series.fit_follow(root/'v4/next/follow',base))
    logs=series.fit_gang_follow(root/'v7/logs',base,follow)
    follow.update(series.prefer_log_margin(logs))
    spell_groups=[json.loads(f.read_bytes())['actions'] for f in sorted((advanced/'samples').glob('finish-*.json'))]
    duel.check(len(spell_groups)==4,'需要四组法术训练回执')
    return dict(base=base,bridge=bridge,attack=attack,cycle=cycle,follow=follow,
                extra={k:v for tab in extras.values() for k,v in tab.items()},
                spells=t.measure_spells(spell_groups))


def respond(model,history,hand,raw,*,save_log=True,same_lane=False,activate=False,next_card=None):
    """Input is one wave through the current enemy tap, in defender coordinates.

    Return absolute actions, () for an observed pass, or None for an unknown
    situation. A model with redraw enabled can also return Pending. Play its
    first tap, then pass the newly visible cards and balance to continue_with.
    Replan on an intervening tap. same_lane constrains an attack
    on a visible Cannon. Use activate=True only for a requested King pull.
    The optional visible next card enables opening defences with a draw,
    and is required for a double-Cannon cycle.
    """
    if not history:
        return None
    history=tuple(map(tuple,history))
    if (history[-1][1]!=1 or len(hand)!=4 or len(set(hand))!=4
            or not set(hand).issubset(range(8)) or not 0<=raw<=100000):
        return None
    if any(a[0]>=b[0] for a,b in zip(history,history[1:])):
        return None
    key=t.visible(history)
    event=history[-1]
    card=event[2]
    if activate:
        table=model.get('activation',{})
        if len(history)!=1 or key not in table:
            return None
        if card=='balloon' and len(table[key][0][1])==6:
            return t.cannon_cycle(table,history,hand,next_card,raw)
        return t.reserved_response(table,history,hand,raw)
    if len(history)==1:
        if card=='cannon':
            if same_lane:
                return t.reserved_response(model['cycle'],history,hand,raw)
            if key in model['attack']:
                return t.reserved_response(model['attack'],history,hand,raw)
        if card=='hog-rider':
            block=t.block_hog(model['bridge'],history,hand,raw)
            if block:
                return block
            # Preserve the three-elixir opener learned for the following Barrel.
            if t.C in hand and save_log:
                cannon=t.reserved_response(model['base'],history,hand,raw)
                if cannon and len(cannon)==1 and cannon[0][2]==t.C:
                    return cannon
        if next_card is not None and key in model.get('hands',{}):
            if model.get('redraw'):
                from .tactic_redraw import start
                return start(model['hands'],event,hand,next_card,raw,
                             refill=model.get('refill_ticks',20),depth=model.get('opening_depth',3),
                             added=model.get('added_openings',{}).get(key,()))
            return t.opening_response(model['hands'],event,hand,next_card,raw)
        if card=='goblin-gang' and save_log and t.L in hand:
            opener=t.wave_response(model['follow'],event,hand,raw,save_log=True)
            if opener:
                return opener
            return t.wave_response(model['base'],event,hand,raw,save_log=True)
        if key in model['extra'] and (card!='goblin-drill' or save_log):
            extra=t.reserved_response(model['extra'],history,hand,raw)
            if extra:
                return extra
    elif card=='cannon':
        return t.rotation_response(model['cycle'],history,hand,raw)
    elif card=='goblin-barrel' and save_log:
        # Only allow a single-Barrel fallback after a known first response.
        # Do not strip context off unsupported multi-unit attacks.
        first=history[0]
        gap=event[0]-first[0]
        if (first[1]==1 and first[2] in ('goblin-gang','hog-rider') and 75<=gap<=145
                and t.visible([event]) in model['base']):
            initial=model['follow'] if first[2]=='goblin-gang' else model['base']
            prior=tuple((at-first[0],*p) for at,*p in history[1:-1])
            if prior and any(prior==tuple(map(tuple,p)) and all(m[2]!=t.L for m in p)
                             for _,p in initial.get(t.visible([first]),())):
                return series.decide(model['base'],history,hand,raw,True,model['follow'])
    return t.reserved_response(model['base'],history,hand,raw)


def finish(model,enemy_hp,hand,raw,reserve=()):
    """Minimum affordable lethal from the measured spell damage, or no claim."""
    return t.finisher(model['spells'],enemy_hp,hand,raw,reserve)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=train.OUT)
    parser.add_argument('--export',type=Path,required=True)
    args=parser.parse_args()
    model=build(args.root)
    if args.export.exists():
        duel.check(json.loads(args.export.read_bytes())==model,'目标文件已有不同策略，另选导出文件')
    else:
        args.export.parent.mkdir(parents=True,exist_ok=True)
        train.save(args.export,model)
    print('specialist',duel.digest(model),'waves',duel.digest([model['base'],model['follow']]))


if __name__=='__main__':
    main()
