"""Aggregate recent international match summaries. No player data is persisted."""
from collections import Counter, defaultdict
from functools import lru_cache
import gzip
import hashlib
import io
import json
import re
import time
from urllib.request import Request, urlopen

from fetch import ROOT

REPO = "Gleidisonjr/royale-analytics-data"
REF = "f71e78a6fa7520616dc95596e7551ed0661bacc5"
HOG = set(json.loads((ROOT / 'deck.json').read_text('utf8'))['cards'])
OUT = ROOT / 'output' / 'dec25'


def download(url, size, *, sha=None, blob=None):
    for i in range(4):
        try:
            with urlopen(Request(url, headers={"User-Agent":"hog26-research/1"}), timeout=40) as f:
                data = f.read(size+1)
            if (len(data) > size or (sha and hashlib.sha256(data).hexdigest()!=sha)
                    or (blob and hashlib.sha1(b"blob %d\0"%len(data)+data).hexdigest()!=blob)):
                raise ValueError(f"Size or checksum mismatch: {url}")
            return data
        except (ValueError,OSError):
            if i==3:
                raise
            time.sleep(2**i)


def archive(files):
    tree = json.loads(download(f'https://api.github.com/repos/{REPO}/git/trees/{REF}?recursive=1',2_000_000))
    if tree['truncated'] or tree['sha']!=REF:
        raise ValueError('Invalid tree')
    for f in tree['tree']:
        name = f['path']
        if not re.fullmatch(r'data/battles/2026/12/(1[7-9]|2[0-5])/[A-Za-z0-9_-]+\.ndjson\.gz', name):
            continue
        data = download(f'https://raw.githubusercontent.com/{REPO}/{REF}/{name}',
                        min(15_000_000,f['size']),blob=f['sha'])
        files[name] = f['sha']
        print(name, len(data), flush=True)
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as fp:
            for line in fp:
                yield json.loads(line)


@lru_cache(maxsize=512)
def key(name):
    return re.sub('[^a-z0-9]+','-',name.lower().replace('.','')).strip('-')


def summarize(rows):
    def init():
        return dict(games=0, hog_views=0, hog_wins=0, modes=Counter(), dates=Counter(),
                    cards=Counter(), opponents=defaultdict(lambda:[0,0]))
    splits = {s:init() for s in ('train','validation','test')}
    counts = Counter()
    seen = set()
    for r in rows:
        counts['rows']+=1
        clock=r['battle_time']
        day=clock[:8]
        if not '20261217'<=day<='20261225':
            counts['outside']+=1
            continue
        mode=r['game_mode']
        if mode!='Ranked1v1_NewArena' and not (mode=='Ladder' and min(
                r.get(p+'_starting_trophies') or 0 for p in ('winner','loser'))>=12000):
            counts['other_mode_or_lower']+=1
            continue
        decks=[sorted(key(n) for n in r[p+'_deck_names']) for p in ('winner','loser')]
        if any(len(d)!=8 or len(set(d))!=8 or '' in d for d in decks):
            counts['malformed']+=1
            continue
        identity = json.dumps([clock, *sorted((r['winner_tag'],r['loser_tag']))])
        token = hashlib.blake2b(identity.encode(),digest_size=16).digest()
        if token in seen:
            counts['duplicates']+=1
            continue
        seen.add(token)
        s=splits['train' if day<='20261222' else 'validation' if day=='20261223' else 'test']
        s['games']+=1
        s['modes'][mode]+=1
        s['dates'][day]+=1
        for i,deck in enumerate(decks):
            s['cards'].update(deck)
            if set(deck)==HOG:
                s['hog_views']+=1
                s['hog_wins']+=1-i
                opponent=s['opponents'][','.join(decks[1-i])]
                opponent[0]+=1
                opponent[1]+=1-i
    return dict(repo=REPO, revision=REF, splits=splits, **counts)


def save(name,data):
    OUT.mkdir(exist_ok=True,parents=True)
    path=OUT/name
    tmp=path.with_suffix('.partial')
    tmp.write_text(json.dumps(data,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False),'utf8')
    tmp.replace(path)


if __name__=='__main__':
    files={}
    result=summarize(archive(files))
    result['blobs']=files
    for k,s in result['splits'].items():
        print(k,s['games'],s['hog_views'],len(s['cards']),s['dates'])
        if not s['hog_views']:
            raise ValueError('incomplete archive')
    if len(files)!=33:
        raise ValueError(f'Check file count {len(files)}')
    save('international.json',result)
