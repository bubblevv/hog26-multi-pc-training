"""Score an opening before the second draw is visible. Resolve it after tap one."""
from dataclasses import dataclass

from . import tactics as t


@dataclass(frozen=True)
class Pending:
    first: tuple
    expected: frozenset
    branches: tuple

    def continue_with(self,hand,draw,raw):
        """Input after tap one: current hand, visible next and current balance.

        Raw is measured at the beginning of the tick immediately after that tap.
        A mismatch or an unpayable suffix means stop and replan.
        """
        if (len(hand)!=4 or frozenset(hand)!=self.expected or type(draw)!=int
                or not 0<=raw<=100000):
            return None
        for card,suffix in self.branches:
            if draw!=card:
                continue
            last=self.first[0]+1
            for at,_,k,_,_ in suffix:
                raw=min(100000,raw+178*(at-last))-10000*t.COST[k]
                if raw<0:
                    return None
                last=at
            return suffix
        return None


def start(table,event,hand,draw,raw,*,refill=20,depth=3,added=()):
    """One action per possible reveal, all sharing the exact same first tap.

    Every eligible first tap must have a legal measured response for all three
    unseen cards. Rank the worst branch, then mean loss and elixir. The first
    tap never receives the order of the three unseen cards.
    """
    if (event[1]!=1 or len(hand)!=4 or len(set(hand))!=4 or draw in hand
            or any(type(k)!=int or k not in range(8) for k in hand)
            or type(draw)!=int or draw not in range(8) or not 0<=raw<=100000
            or depth not in (3,4) or type(refill)!=int or refill<0):
        return None
    visible=set(hand)|{draw}
    unseen=sorted(set(range(8))-visible)
    if len(unseen)!=3:
        return None
    groups={}
    incumbent={}
    added=set(added)
    for index,(rank,plan) in enumerate(table.get(t.visible([event]),())):
        if len(plan)>depth:
            continue
        last,balance=0,raw
        known=set(hand)
        required=None
        for i,(at,side,k,x,y) in enumerate(plan):
            if side or at<=last or k not in range(8):
                break
            if k not in known:
                # The first refill is visible one tick after the first tap.
                # A second empty slot can remain empty despite having elixir.
                # A fourth tap may use the sixth card or an unspent visible
                # card. It must never assume another hidden draw or reuse it.
                if (i<2 or k not in unseen or required is not None
                        or at<plan[0][0]+1+refill):
                    break
                required=k
            else:
                known.remove(k)
            if not i:
                known.add(draw)
            balance=min(100000,balance+178*(at-last))-10000*t.COST[k]
            if balance<0:
                break
            last=at
        else:
            taps=tuple((event[0]+a,*m) for a,*m in plan)
            targets=(groups,incumbent) if added and index not in added else (groups,)
            score=(tuple(rank),taps)
            for store in targets:
                group=store.setdefault(taps[:1],{})
                for candidate in unseen if required is None else [required]:
                    if candidate not in group or score<group[candidate]:
                        group[candidate]=score
    def cost(option):
        prefix,group=option
        ranks=[r for r,_ in group.values()]
        return (any(r[0] for r in ranks),max(r[1] for r in ranks),
                sum(r[2] for r in ranks),sum(r[3] for r in ranks),
                sum(r[4] for r in ranks),prefix)

    valid=[(p,g) for p,g in groups.items() if len(g)==len(unseen)]
    if not valid:
        return None
    prior=[(p,g) for p,g in incumbent.items() if len(g)==len(unseen)]
    if prior:
        # Compare all possible sixth cards separately. A better average must
        # not turn a clean branch into one that concedes a tower hit.
        previous,baseline=min(prior,key=cost)
        def safe(group):
            return all(group[k][0][0]<=baseline[k][0][0] and
                       group[k][0][1]<=baseline[k][0][1] for k in unseen)
        valid=[(p,g) for p,g in valid if safe(g)]
        valid.append((previous,baseline))
    prefix,group=min(valid,key=cost)
    plans={moves for _,moves in group.values()}
    if len(plans)==1:
        return plans.pop()
    first,=prefix
    return Pending(first,frozenset(visible-{first[2]}),
                   tuple((k,group[k][1][1:]) for k in unseen))
