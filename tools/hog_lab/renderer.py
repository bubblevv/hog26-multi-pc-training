"""One local controller for the visible MuMu battle. No frame recording or streaming."""
from dataclasses import dataclass, field
import secrets
import re
import threading
from time import monotonic

from hog_engine import duel
from hog_engine.duel import check
from hog_engine.rendered_duel import RATES, RenderedGame
from . import duels, matches


def describe(record, seat):
    """Only return the small command list and library information to the browser."""
    game = RenderedGame(record, seat, (None, None))
    events = [dict(t=t, side=s, key=game.names[s][i], tap=[x, y]) for t, s, i, x, y in game.moves]
    return dict(full=duels.entry('', record), match=record, route='full', client=True, clear=game.end,
                events=events, record=dict(form='base', seat=seat))


@dataclass
class Job:
    record: dict
    seat: int
    target: int
    playing: bool
    rate: float
    token: str = field(default_factory=lambda: secrets.token_hex(16))
    touched: float = field(default_factory=monotonic)
    phase: str = 'starting'
    frame: dict | None = None
    error: str = ''
    background: bool = False
    show: bool = True
    retried: bool = False
    revision: int = 0
    parked_until: float = 0


class Player:
    """All device I/O belongs to a single thread, including startup and cleanup."""

    warm_seconds = 45

    def __init__(self, connection, show_window):
        self.connection = connection
        self.show_window = show_window
        self.changed = threading.Condition()
        self.job = self.worker = None
        self.closed = False
        self.busy = False
        self.simulating = False

    @staticmethod
    def _validate(data, end):
        if 'tick' in data:
            check(duel.integer(data['tick'], end), '播放位置超出本席时长')
        if 'playing' in data:
            check(type(data['playing']) is bool, '播放状态无效')
        if 'rate' in data:
            check(type(data['rate']) in (float, int) and data['rate'] in RATES, '播放速度无效')

    def handle(self, _doc, data):
        check(isinstance(data, dict), '客户端请求无效')
        action = data.get('op')
        run = None
        if action == 'open':
            check(('id' in data) != ('match' in data) and data.keys() <=
                  {'op', 'id', 'match', 'seat', 'tick', 'rate', 'playing', 'background', 'resume'}, '客户端对局参数无效')
            background = data.get('background', False)
            resume = data.get('resume', False)
            check(type(background) is bool, '后台播放参数无效')
            check(type(resume) is bool, '续播参数无效')
            record = matches.read(data['id']) if 'id' in data else data['match']
            seat = data.get('seat', 0)
            run = describe(record, seat)
            self._validate(data, run['clear'])
        with self.changed:
            check(not self.closed, '播放服务已关闭')
            if run:
                check(not self.simulating, '正在推演新局，请等复核结束后再播放')
                old = self._active()
                job = Job(record, seat, data.get('tick', 0), data.get('playing', True),
                          data.get('rate', 1), background=background, show=not background)
                # The window mode can change when a viewer goes back to the
                # command list and preloads a later tick of the same battle.
                # Keep the scene, but give control only to the new tab.
                if old and old.seat == seat and old.record['checksum'] == record['checksum']:
                    old.token, old.touched = job.token, job.touched
                    # A playing tab's URL records its last seek, not the live tick.
                    # Only reloads may continue in place. A direct link must seek.
                    if not resume:
                        old.target = job.target
                    old.playing, old.rate = job.playing, job.rate
                    if old.frame is not None and old.phase != 'loading':
                        old.phase = 'seeking' if old.target is not None else 'playing' if old.playing else 'paused'
                    old.parked_until = 0
                    if old.frame is None or old.background != background:
                        old.show = job.show
                    old.background = background
                    old.revision += 1
                    job = old
                self.job = job
                if not self.worker:
                    self.worker = threading.Thread(target=self._worker, name='hog26-client')
                    self.worker.start()
            else:
                job = self.job
                options = data.keys() - {'op', 'session'}
                token = data.get('session')
                check(isinstance(token, str) and re.fullmatch('[0-9a-f]{32}', token), '客户端会话无效')
                wait = action == 'close' and options == {'wait'} and data['wait'] is True
                if wait:
                    options = set()
                # An in-flight poll or pagehide beacon can arrive just after a
                # new tab takes ownership. Never let it close the new battle.
                if not job or token != job.token or (job.parked_until and action != 'close'):
                    check(not options and action in ('status', 'close', 'park'), '客户端已关闭或已切换对局，请重新打开')
                    return (dict(closed=True) if action in ('close', 'park') else
                            dict(phase='closed', error='客户端已关闭或已切换对局，请重新打开'))
                if action == 'set':
                    check(options and options <= {'tick', 'playing', 'rate'}, '播放选项无效')
                    self._validate(data, job.record['games'][job.seat]['end'])
                    if 'tick' in options:
                        job.target = data['tick']
                        if job.frame is not None:
                            job.phase = 'seeking'
                    job.playing = data.get('playing', job.playing)
                    job.rate = data.get('rate', job.rate)
                    job.revision += 1
                else:
                    check(not options and action in ('status', 'close', 'park', 'show'), '未知的客户端操作')
                    if action == 'park' and not job.error and self.warm_seconds:
                        job.playing = job.show = False
                        job.parked_until = monotonic() + self.warm_seconds
                        job.revision += 1
                        self.changed.notify_all()
                        return {'parked': True}
                    if action in ('close','park'):
                        self.job = None
                        self.changed.notify_all()
                        if wait:
                            # A new native simulation needs its own VM. Do not
                            # overlap startup with the visible player's shutdown.
                            self.changed.wait_for(lambda: not self.busy or self.job, timeout=180)
                            check(not self.busy and not self.job, '游戏窗口仍在使用，请稍后重试')
                        return {'closed': True}
                    if action == 'show':
                        # A hidden preload explicitly opened for normal viewing
                        # must still match the tab after a reload.
                        job.background = False
                        job.show = True
                job.touched = monotonic()
            if action != 'status':
                self.changed.notify_all()
            reply = dict(session=job.token, phase=job.phase, frame=job.frame, target=job.target,
                         rate=job.rate, playing=job.playing, revision=job.revision, error=job.error)
            if run:
                reply['run'] = run
            return reply

    def release_parked(self):
        """Free the render VM before starting the separate simulation VM."""
        with self.changed:
            if self.job and (self.job.parked_until or self.job.error):
                self.job = None
                self.changed.notify_all()
            check(not self.job, '请先结束正在播放的原生对局')
            check(self.changed.wait_for(lambda: not self.busy, timeout=180), '正在释放游戏窗口，请稍后重试')

    def simulate(self, service, doc, data):
        if not isinstance(data, dict) or data.get('engine') != duel.NATIVE:
            return service.create(doc, data)
        with self.changed:
            check(not self.simulating, '已有原生对局正在推演')
            self.simulating = True
        try:
            self.release_parked()
            return service.create(doc, data)
        finally:
            with self.changed:
                self.simulating = False

    def close(self):
        with self.changed:
            self.closed = True
            self.job = None
            self.changed.notify_all()
        if self.worker:
            self.worker.join()

    def _active(self):
        # Hidden browser tabs can throttle polling to once a minute.
        if self.job and monotonic() >= (self.job.parked_until or self.job.touched + 120):
            self.job = None
        return self.job if self.job and not self.job.error else None

    def _worker(self):
        while True:
            with self.changed:
                self.changed.wait_for(lambda: self.closed or self._active())
                if self.closed:
                    return
                job = self.job
                self.busy = True
            try:
                with self.connection(background=job.background) as connection:
                    while True:
                        with self.changed:
                            job = self._active()
                            if not job:
                                break
                            job.phase = 'loading'
                        self._play(job, connection)
            except Exception as exc:
                with self.changed:
                    if job and job is self.job:
                        # The app can exit during scene creation. Reopen from the
                        # file only after the old connection has fully unwound.
                        # Never resend individual commands or retry a mismatch.
                        if (isinstance(exc, ConnectionError) and job.frame is None
                                and job.phase == 'loading' and not job.retried):
                            job.retried = True
                            job.show = job.show or not job.background
                            job.phase = 'retrying'
                            continue
                        job.phase, job.playing = 'error', False
                        job.error = f'客户端播放失败。{exc}'[:180]
            finally:
                with self.changed:
                    self.busy = False
                    self.changed.notify_all()

    def _play(self, job, connection):
        game = RenderedGame(job.record, job.seat, connection)
        game.load()
        rate, result = 1, False
        while True:
            with self.changed:
                if self._active() is not job:
                    return
                if job.parked_until:
                    self.changed.wait(max(0, job.parked_until-monotonic()))
                    continue
                target, play, requested = job.target, job.playing, job.rate
                revision = job.revision
                show, job.show = job.show, False
            if show:
                self.show_window()
            if target is not None and target < game.elapsed:
                # Seeking backwards means a new replay of the same tiny command file.
                with self.changed:
                    job.phase = 'loading'
                game.load()
                rate, result = 1, False

            seeking = target is not None and target > game.elapsed
            want = 4 if seeking else requested
            if not result and want != rate:
                game.speed(want)
                rate = want
            if seeking:
                game.advance(min(target, game.elapsed + 80))
            elif target is None and play and not game.verified:
                # advance-native renders at the selected speed. Only read a
                # stable tick boundary: observe during resume can return a
                # partial object list while the engine is mutating it.
                game.advance(min(game.end, game.elapsed + max(1, int(rate*5))))
            if game.verified and not result:
                if rate != 1:
                    game.speed(1)
                    rate = 1
                # Short practice rounds end at a paused observation, without
                # asking the client to keep fighting past the measured wave.
                if 'lesson' not in job.record:
                    game.request('resume')
                result = True
            with self.changed:
                if self._active() is not job or revision != job.revision:
                    continue
                job.frame = game.view()
                if target == game.elapsed:
                    job.target = None
                if result:
                    job.playing = False
                job.phase = ('ended' if result else 'seeking' if job.target is not None
                             else 'playing' if play else 'paused')
                if job.target is None and not job.playing:
                    self.changed.notify_all()
                    self.changed.wait(1)
