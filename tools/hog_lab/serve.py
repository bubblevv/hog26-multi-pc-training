"""Local Hog 2.6 replay viewer. Only serve named assets and compute in memory."""
import argparse
import gzip
import hashlib
import json
import threading
import time
import traceback
import webbrowser
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener

# Opening an existing lab should only need the standard library. Import
# simulation and replay modules when this process actually serves a battle.
from .protocol import duel_version, identifier

HERE = Path(__file__).resolve().parent
MOTION = ('hero','cannon','fx','rg','skeleton','ice','archer')
PORT = 8766
DELAY_PICKS = ('shift', 'safe', 'paid')
# The viewer serves a fixed set of files. Avoid loading the Windows file
# association registry when serving the first HTML document.
CONTENT_TYPES = {'.html':'text/html', '.css':'text/css', '.js':'text/javascript',
                 '.webp':'image/webp', '.png':'image/png'}


def delay_line(row, pick, lag):
    from .windows import DELAYS
    window = row.get('window', {})
    info = window.get('paid', {}) if pick == 'paid' else window
    losses = info.get('loss' if pick == 'shift' else 'safe')
    if type(lag) is not int or lag not in DELAYS or not losses or not losses[lag]:
        raise ValueError('没有这组延时对照，请重新选择')
    source = row['p'] if pick == 'shift' else info['plan']
    return [[t+lag,c,x,y] for t,c,x,y in source], losses[lag]


def instructions(doc, data):
    from . import engine as e
    from .replay import delayed, validate
    if not isinstance(data,dict) or data.get('version',doc['version'])!=doc['version']:
        raise ValueError('此记录的规则版本不匹配，无法保证复现')
    key,form,lane,hand,seat,pick=(data.get(v) for v in ('key','form','lane','hand','seat','pick'))
    if ((key,form) not in e.VARIANTS or any(type(i) is not int for i in (lane,hand,seat)) or
            lane not in e.LANES or hand not in range(len(e.HANDS)) or seat not in (0,1)
            or pick not in ('p','a','w','late','custom',*DELAY_PICKS)):
        raise ValueError('无效的卡牌、路线、起手或席位')
    row=doc['rows'][key+':'+form][e.LANES.index(lane)*len(e.HANDS)+hand]
    if pick in DELAY_PICKS:
        plan,_=delay_line(row,pick,data.get('lag'))
    elif pick=='late':
        plan=delayed(row['p'])
    else:
        plan=data.get('plan') if pick=='custom' else [] if pick=='w' else row[pick]
    validate(plan,hand)
    return key,form,lane,hand,seat,pick,row,plan


def timing(doc, data):
    """Recheck one tap at every tick within half a second. No frames are produced."""
    from . import engine as e
    from .refine import try_plan
    from .replay import validate
    key,form,lane,hand,_,_,_,plan=instructions(doc,data)
    index=data.get('index')
    if type(index) is not int or not 0<=index<len(plan):
        raise ValueError('请选择速猪的出牌步骤')
    battle=e.new_battle()
    cases=[e.Case(key,form,lane,hand,seat,battle) for seat in (0,1)]
    if cases[0].deal!=cases[1].deal:
        raise RuntimeError('换边手牌不一致')
    start,card,x,y=plan[index]
    result=[]
    for t in range(start-10,start+11):
        test=list(plan)
        test[index]=[t,card,x,y]
        try:
            validate(test,hand)
        except ValueError:
            result.append([t,None])
            continue
        pair=[try_plan(case,test) for case in cases]
        valid=all(r and not r[4] for r in pair)
        result.append([t,[r[:2] for r in pair] if valid else None])
    return result


def expand(doc, data):
    from . import engine as e
    from .replay import trace, validate
    key,form,lane,hand,seat,pick,row,plan=instructions(doc,data)
    # Avoid sharing a mutable simulator across parallel browser requests.
    battle=e.new_battle()
    case=e.Case(key,form,lane,hand,seat,battle)
    comparison={}
    if pick in DELAY_PICKS:
        # Show counterpush damage alongside the selected delay. Keep all summaries in RAM.
        other=e.Case(key,form,lane,hand,1-seat,battle)
        cases=(other,case) if seat else (case,other)
        if case.deal!=other.deal:
            raise RuntimeError('换边手牌不一致')
        window=row['window']
        for line in DELAY_PICKS:
            if line=='safe' and 'plan' not in window or line=='paid' and 'paid' not in window:
                continue
            moves,expected=delay_line(row,line,data['lag'])
            validate(moves,hand)
            results=[g.run(moves) for g in cases]
            if expected!=[s[0] for s in results] or any(s[4] for s in results):
                raise RuntimeError('延时表与当前推演不一致，请重新核验')
            comparison[line]=[s[:3] for s in results]
            if line==pick:
                pair=results
    elif pick in ('custom','late'):
        try:
            pair=[case.run(plan),e.Case(key,form,lane,hand,1-seat,battle).run(plan)]
        except ValueError as exc:
            raise ValueError('引擎未接受这组指令，请检查落点和圣水，或稍晚出牌') from exc
        if seat:
            pair.reverse()
        if pick=='late' and row.get('late') and row['late']!=[s[:2] for s in pair]:
            raise RuntimeError('延时对照与当前推演不一致，请重新核验')
    else:
        pair=row[{'p':'r','a':'v','w':'w'}[pick]]
    run=trace(case,plan,pair[seat])
    record=dict(version=doc['version'],key=key,form=form,lane=lane,hand=hand,seat=seat,
                pick='custom',plan=plan)
    run.update(record=record,pair=pair)
    if comparison:
        run['comparison']=comparison
    return run


def assets():
    from . import engine as e
    from .check import sprites
    art=json.loads((e.ART/'index.json').read_bytes())
    sheets=json.loads((e.ART/'motion/index.json').read_bytes())
    hero='hero-full' if (e.ART/'motion/hero-full.json').is_file() else 'hero'
    sheets['hero']=json.loads((e.ART/'motion'/f'{hero}.json').read_bytes())
    towers={t[0]:art['sprites'][t[0]] for t in art['maps']['training']['towers']}
    scale=json.loads((e.ART.parent/'audit/bindings/index.json').read_bytes())['scale'][0]
    index=sprites()
    paths={'/arena.png':e.ART/'arena_training.png'}
    hud=None
    if (e.OUT/'hud.json').is_file():
        hud=json.loads((e.OUT/'hud.json').read_bytes())
        paths['/hud.png']=e.OUT/'hud.png'
    for key,v in towers.items():
        paths['/tower/'+key+'.png']=e.ART/v['path']
    for name in MOTION:
        if name=='hero':
            name=hero
        paths['/motion/'+name+'.webp']=e.ART/'motion'/(name+'.webp')
    for ident in index['sheets']:
        paths['/unit/'+ident+'.webp']=e.OUT/'sprites'/(ident+'.webp')
    for key,form in e.VARIANTS:
        name=key+('' if form=='base' else '-'+form)+'.webp'
        paths['/card/'+name]=e.ROOT/'data/card_icons'/name
    for file in paths.values():
        if not file.is_file():
            raise FileNotFoundError(file)
    return paths,dict(arena=art['maps']['training'],towers=towers,
                      motion={k:sheets[k] for k in MOTION},units=index,heroScale=scale,
                      heroFile='/motion/'+hero+'.webp',hud=hud)


def catalog(doc, art):
    from . import engine as e
    from .check import PATH
    cards={}
    ids=e.keys()
    for key,c in e.S.CATALOG.items():
        forms={}
        for form,ref in c['forms'].items():
            ability=ref.get('ability',{})
            forms[form]=dict(ability=ability.get('description',''),
                             evo=ref.get('evolution',{}).get('description',''),
                             radius=ref.get('spell',{}).get('radius_tiles',0))
        cards[key]=dict(zh=c['name_zh'],en=c['name_en'],cost=c['cost'],kind=c['type'],
                        forms=forms,id=ids[key])
    return dict(cards=cards,deck=e.S.ORDER,hands=e.HANDS,lanes=e.LANES,art=art,matches=True,
                bytes=PATH.stat().st_size if PATH.is_file() else 0,pressure=sorted(e.PRESSURE),**doc)


def encode(data):
    return gzip.compress(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode(),
                         compresslevel=2,mtime=0)


class LabServer(ThreadingHTTPServer):
    # A full game needs multiple animation sheets alongside the catalogue.
    request_queue_size = 64
    daemon_threads = False
    renderer = None
    doc = None
    bundle = None
    player = None

    def load_player(self):
        # Only a web battle needs the motion sheets and the full catalogue.
        with self.art_lock:
            if self.player is None:
                paths,art=assets()
                shared=catalog({},art)
                shared['duels']=self.capabilities
                self.files.update(paths)
                self.shared=shared
                self.player=encode(shared)
            return self.player

    def load_recipes(self):
        """Only the full-card viewer needs this separate search and delay table."""
        self.load_player()
        with self.recipe_lock:
            if self.shared is not None:
                try:
                    doc = recipe_book()
                    self.bundle = encode({**self.shared, **doc})
                    self.doc = doc
                except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                    print('全卡解法库不可用，独立对局仍可回放。', exc, flush=True)
                self.shared = None
            return self.doc is not None

    def server_close(self):
        if self.renderer:
            self.renderer.close()
        super().server_close()


class Request(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def send(self, data, mime='application/json', status=200, zipped=False, cache=False):
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','private,max-age=3600' if cache else 'no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        if zipped:
            self.send_header('Content-Encoding','gzip')
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
            pass

    def local(self):
        address=f'127.0.0.1:{self.server.server_port}'
        if self.headers.get('Host')!=address or self.headers.get('Origin','http://'+address)!='http://'+address:
            self.send_error(403)
            return False
        self.server.last=time.monotonic()
        return True

    def do_GET(self):
        if not self.local():
            return
        name=urlsplit(self.path).path
        if name=='/data':
            if not self.server.load_recipes():
                return self.send(encode(dict(error='全卡解法库不可用，请检查版本')),status=503,zipped=True)
            self.send(self.server.bundle,zipped=True)
        elif self.path=='/player-data?matches=1' and self.server.renderer:
            self.send(self.server.brief,zipped=True)
        elif name=='/player-data':
            try:
                player=self.server.load_player()
            except (OSError,RuntimeError,ValueError):
                return self.send(encode(dict(error='网页战场素材不可用，可使用原生存档快速复盘')),status=503,zipped=True)
            self.send(player,zipped=True)
        elif name=='/match-pulse':
            self.send(b'hog26-matches-1','text/plain')
        elif name=='/duel-pulse':
            self.send(self.server.duel_version, 'text/plain')
        elif name=='/matches/status':
            self.send(encode(dict(status=self.server.duels.status)), zipped=True)
        elif name=='/opening-data':
            from . import opening
            self.send(encode(opening.catalog()),zipped=True)
        elif name=='/pulse':
            self.send(b'hog26-lab','text/plain')
        elif name in self.server.files:
            path=self.server.files[name]
            if not path.is_file():
                return self.send_error(404)
            mime=CONTENT_TYPES.get(path.suffix.lower(),'application/octet-stream')
            self.send(path.read_bytes(),mime,cache=path.suffix in ('.png','.webp'))
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.local():
            return
        limit=4096
        if self.path in ('/drills','/defend'):
            from . import drills
            action=drills.index if self.path=='/drills' else drills.play
        elif self.path=='/opening-replay':
            from . import opening
            action=opening.replay
        elif self.path=='/matches/client' and self.server.renderer:
            action=self.server.renderer.handle
            from .matches import LIMIT
            limit=LIMIT+4096
        elif self.path in ('/matches/list','/matches/play','/matches/export','/matches/new'):
            from . import matches
            action={'/matches/list':matches.catalog,'/matches/new':self.server.duels.create,
                    '/matches/play':partial(matches.replay, service=self.server.duels),
                    '/matches/export':matches.export}[self.path]
            if self.path=='/matches/new' and self.server.renderer:
                action=partial(self.server.renderer.simulate,self.server.duels)
            if self.path=='/matches/play':
                limit=matches.LIMIT+4096
        else:
            action={'/replay':expand,'/timing':timing}.get(self.path)
            if action and not self.server.load_recipes():
                return self.send(encode(dict(error='全卡解法库不可用')),status=503,zipped=True)
        if not action or self.headers.get_content_type()!='application/json':
            return self.send_error(400)
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=limit:
                raise ValueError('对局记录过大或为空')
            data=json.loads(self.rfile.read(size))
            with self.server.compute:
                expanded=action(self.server.doc,data)
            self.send(encode(expanded),zipped=True)
        except (ValueError,RecursionError) as exc:
            self.send(encode(dict(error=str(exc)[:120])),status=400,zipped=True)
        except Exception:
            traceback.print_exc()
            self.send(encode(dict(error='回放复核失败，详见启动窗口')),status=500,zipped=True)


def recipe_book():
    from . import engine as e
    from .check import PATH, recipes
    from .windows import INDEX, read_index
    doc=recipes()
    digest=hashlib.sha256(PATH.read_bytes()).hexdigest()
    windows=read_index(digest)
    doc['windowBytes']=INDEX.stat().st_size if windows else 0
    for variant, checks in windows.items():
        for row,window in zip(doc['rows'][variant],checks,strict=True):
            if window:
                row['window']=window
    # The timing index is a tiny derived summary. Never reuse it for a different recipe book.
    report=e.OUT/'verification.json'
    if report.exists():
        audit=json.loads(report.read_bytes())
        if audit.get('sha256')==digest:
            for variant,rows in doc['rows'].items():
                for row,late in zip(rows,audit['variants'][variant].get('late',[])):
                    if late:
                        row['late']=late
    return doc


def start(port=PORT, *, native_mumu=None, render_mumu=None):
    from . import engine as e
    from .duels import Service
    from .mumu import offline, show
    files={}
    for key,form in e.VARIANTS:
        name=key+('' if form=='base' else '-'+form)+'.webp'
        files['/card/'+name]=e.ROOT/'data/card_icons'/name
    for name in ('index.html','lab.css','lab.js','arena.js','defense.html','defense.js','defense.css',
                 'opening.html','opening.js','matches.js','matches.css','client.js'):
        files['/'+name]=HERE/name
    files['/']=HERE/'index.html'
    files['/matches']=HERE/'opening.html'
    http=LabServer(('127.0.0.1',port),Request)
    http.capabilities=dict(native=native_mumu is not None,renderer=render_mumu is not None,nativeLevel=16)
    http.duel_version = duel_version(native_mumu, render_mumu)
    describe = None
    if render_mumu is not None:
        from .renderer import Player, describe
        http.renderer = Player(partial(offline, render_mumu, rendered=True), partial(show, render_mumu))
        http.capabilities.update(warmSeconds=http.renderer.warm_seconds, resumePlayback=True, fullList=True,
                                 nativeLessons=True)
        cards={k:dict(zh=c['name_zh'],cost=c['cost']) for k,c in e.S.CATALOG.items()}
        http.brief=encode(dict(duels=http.capabilities,cards=cards,deck=e.S.ORDER,matches=True))
    http.duels = Service(partial(offline, native_mumu) if native_mumu is not None else None,
                         describe_client=describe)
    http.compute=threading.BoundedSemaphore(2)
    http.art_lock=threading.Lock()
    http.recipe_lock=threading.Lock()
    http.files=files
    if not http.renderer:
        try:
            http.load_player()
        except Exception:
            http.server_close()
            raise
    http.last=time.monotonic()
    return http


# Both launcher probes are loopback requests, even on machines with an HTTP proxy.
urlopen = build_opener(ProxyHandler({})).open


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-browser',action='store_true')
    pages=parser.add_mutually_exclusive_group()
    pages.add_argument('--examples', action='store_true', help='直接打开逐卡防守示范')
    pages.add_argument('--opening', action='store_true', help='直接打开开局解牌回放')
    pages.add_argument('--matches', action='store_true', help='打开对战平台的对局库')
    pages.add_argument('--match', help='直接播放指定对局编号')
    parser.add_argument('--port',type=int,default=PORT)
    parser.add_argument('--idle-minutes',type=int,default=30, help='闲置退出分钟数，0 表示持续运行')
    parser.add_argument('--native-mumu', help='仅为整局启用专用 Hog26-Offline-15 实例编号')
    parser.add_argument('--render-mumu', help='在专用 Hog26-Render-15 实例中显示游戏画面')
    args=parser.parse_args(argv)
    if args.idle_minutes < 0:
        parser.error('闲置退出分钟数不能小于 0')
    root='http://127.0.0.1:'
    page='opening.html' if args.opening else 'defense.html?best=all' if args.examples else ''
    pulse, version = 'match-pulse', b'hog26-matches-1'
    if any(v is not None and not v.isdecimal() for v in (args.native_mumu, args.render_mumu)):
        parser.error('需要一个专用 MuMu 实例编号')
    if args.render_mumu is not None and args.render_mumu == args.native_mumu:
        parser.error('请使用不同的结算实例和画面实例')
    # Older single-wave servers also answer /match-pulse. A full battle needs
    # the current protocol and the same choice of local versus native engine.
    if args.native_mumu is not None or args.render_mumu is not None or args.matches or (args.match or '').startswith('full-'):
        pulse, version = 'duel-pulse', duel_version(args.native_mumu,args.render_mumu)
    def launch(port):
        if args.render_mumu is not None:
            return start(port, native_mumu=args.native_mumu, render_mumu=args.render_mumu)
        return start(port) if args.native_mumu is None else start(port, native_mumu=args.native_mumu)
    if args.matches or args.match:
        page='matches' + ('?id='+identifier(args.match)+'&play=1' if args.match else '')
        url=root+str(args.port)+'/'
        try:
            with urlopen(url+pulse,timeout=1) as res:
                live=res.read(64)
            # Leave older, still-running players and their matches intact.
            while (args.port in (8775,8776) and args.native_mumu=='0' and args.render_mumu=='2'
                    and live in (b'hog26-duels-4-0-render-2',b'hog26-duels-5-0-render-2',b'hog26-duels-6-0-render-2')):
                args.port+=1
                url=root+str(args.port)+'/'
                with urlopen(url+pulse,timeout=1) as res:
                    live=res.read(64)
            if live==version:
                print('复用速猪对战平台',url+page,flush=True)
                if not args.no_browser:
                    webbrowser.open(url+page)
                return
        except OSError:
            pass
    try:
        server=launch(args.port)
    except OSError as exc:
        if not isinstance(exc,FileNotFoundError) and not args.no_browser:
            try:
                url=root+str(args.port)+'/'
                matches=args.matches or args.match
                with urlopen(url+(pulse if matches else 'pulse'),timeout=1) as res:
                    if res.read(64)==(version if matches else b'hog26-lab'):
                        webbrowser.open(url+page)
                        return
            except OSError:
                pass
            server=launch(0)
        else:
            raise
    with server:
        url=root+str(server.server_port)+'/'+page
        title = '2.6 速猪 · 游戏客户端回放' if server.renderer else '2.6 速猪全卡复盘'
        print(title,url,'· 按 Ctrl+C 退出',flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        server.timeout=2
        backoff=(.5, 1, 2, 4, 4)
        failures=0
        try:
            while args.idle_minutes == 0 or time.monotonic()-server.last < 60*args.idle_minutes:
                try:
                    server.handle_request()
                    failures=0
                except OSError as exc:
                    # Windows select() can run out of socket buffers while a VM
                    # starts. Retry the listener only. Already accepted requests
                    # run on their own threads and are never dispatched again.
                    if getattr(exc,'winerror',None)!=10055 or failures==len(backoff):
                        raise
                    time.sleep(backoff[failures])
                    failures+=1
        except KeyboardInterrupt:
            pass


if __name__=='__main__':
    main()
