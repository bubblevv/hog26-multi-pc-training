"""Tests for the visible replay adapter and controller. No device or model required."""
from contextlib import contextmanager, nullcontext, redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import subprocess
import threading
import time
import unittest
from unittest.mock import patch

import daybreak_check
from hog_engine import duel, native_battle as n, native_duel, native_train
from hog_engine.native_duel import cards
from hog_engine.rendered_duel import RenderedGame
from tools.hog_lab import duels, matches, mumu, renderer, serve, verify_client


ORDER = [[7, 4, 5, 1, 2, 6, 0, 3], [3, 6, 0, 7, 2, 5, 1, 4]]


def record():
    actions = duel.encode([(0, 0, 7, 3, 14), (0, 1, 0, 3, 17)])
    game = dict(actions=actions, end=10, hp=[0, 0, 0, 2400, 1512, 1512], winner=1, trace='0'*64)
    pair = dict(format=duel.FORMAT, engine=duel.NATIVE, seed=20261229, opponent='royal-giant',
                profile=duel.PROFILES[duel.NATIVE], order=deepcopy(ORDER), games=[game, dict(game)])
    return dict(pair, checksum=duel.checksum(pair))


class Client:
    def __init__(self):
        self.calls = []
        self.time = 0
        self.generation = 3
        self.spec = {'battle': {'deck0': {}, 'deck1': {}, 'avatar0': {}, 'avatar1': {}}}
        self.execute_delay = 0

    def request(self, command):
        op, *args = command.split()
        self.calls.append(command)
        msg = dict(ok=True, mode='native-render', generation=self.generation)
        if op == 'configure-native':
            self.time = 1
            self.config = json.loads(command.split(' ', 1)[1])
            return dict(msg, accepted=True, sequence=2)
        if op == 'status':
            return dict(msg, nativeRenderReady=True, nativeRenderLoaded=2, renderSuppressed=False)
        if op == 'pause':
            return dict(msg, tick=self.time)
        if op == 'advance-native':
            self.time += int(args[0])
            return dict(msg, tick=self.time, paused=True)
        if op == 'observe':
            players = []
            for owner, order in enumerate(ORDER):
                deck = self.config['battle'][f'deck{owner}']['sp']
                ordered = [dict(cardId=deck[i]['d']) for i in order]
                players.append(dict(owner=owner, hand=ordered[:4], cycle=ordered[4:],
                                    nextCard=ordered[4], elixirRaw=76020))
            return dict(msg, tick=self.time, players=players, objects=[], finalized=False, truncated=False,
                        winner=None, crownsRaw=[0, 0])
        if op == 'replay-schedule-card':
            return dict(msg, registeredAtTick=90, executeTick=int(args[4])+self.execute_delay)
        if op == 'speed':
            return dict(msg, speed=float(args[0]))
        raise AssertionError(command)


class VisibleMatch(unittest.TestCase):
    def test_only_accelerates_the_countdown_before_the_first_playable_tick(self):
        client = Client()
        game = RenderedGame(record(), 0, (client,client.spec))
        game.load()
        index = client.calls.index('advance-native 89')
        self.assertEqual(client.calls[index-1:index+2], ['speed 4','advance-native 89','speed 1'])
        self.assertEqual(game.elapsed, 0)
        self.assertTrue(all(client.calls.index(s)>index+1 for s in client.calls if s.startswith('replay-')))

    def test_native_library_needs_no_web_battle_art_or_device(self):
        import gzip
        from urllib.request import build_opener, ProxyHandler
        with patch.object(serve,'assets',side_effect=AssertionError('loaded web battle')), \
                patch.object(mumu,'offline',side_effect=AssertionError('opened device')), \
                serve.start(0,native_mumu='0',render_mumu='2') as server:
            thread=threading.Thread(target=server.serve_forever,args=(.02,))
            thread.start()
            try:
                root='http://127.0.0.1:'+str(server.server_port)
                with patch('mimetypes.guess_type',side_effect=AssertionError('queried OS registry')):
                    for path, mime in [('/matches','text/html'),('/matches.css','text/css'),('/matches.js','text/javascript')]:
                        with build_opener(ProxyHandler({})).open(root+path,timeout=3) as response:
                            self.assertEqual(response.headers.get_content_type(),mime)
                with build_opener(ProxyHandler({})).open(root+'/player-data?matches=1',timeout=3) as reply:
                    small=reply.read()
                data=json.loads(gzip.decompress(small))
                self.assertNotIn('art',data)
                self.assertTrue(data['duels']['renderer'])
                self.assertTrue(data['duels']['fullList'])
                self.assertGreater(data['duels']['warmSeconds'],0)
                self.assertLess(len(small),15000)
                self.assertEqual(data['cards']['ice-golem']['cost'],2)
                self.assertIsNone(server.renderer.worker)
            finally:
                server.shutdown()
                thread.join(3)

    def test_all_native_levels_include_each_card_and_both_towers_without_mutating_template(self):
        from copy import deepcopy
        template = {'battle': {'hbd': [{'kt': 1}, {'kt': 1}]}}
        for i in (0, 1):
            template['battle'][f'deck{i}'] = {'sc': [{'d': 159000000, 'l': 1}]}
            template['battle'][f'avatar{i}'] = {'expLevel': 1}
        original = deepcopy(template)
        for enemy in n.DECKS:
            game = native_duel.NativeGame(41, enemy, 0, (None, template))
            battle = game.specification(game.decks)['battle']
            self.assertEqual((battle['lvlcap'], battle['cardlvlmin']), (16, 16))
            for i in (0, 1):
                deck = battle[f'deck{i}']
                self.assertEqual([v['d'] for v in deck['sp']], list(game.decks[i]))
                self.assertEqual([card['l'] for card in deck['sc']], [15])
                self.assertEqual(battle['hbd'][i]['kt'], 16)
                self.assertEqual(battle[f'avatar{i}']['expLevel'], 16)
                self.assertTrue(all('l' in item for item in deck['sp']))
            self.assertEqual([v['l'] for v in battle['deck0']['sp']], [13, 13, 13, 15, 15, 15, 13, 7])
            with patch.object(game, 'hp', return_value=[2400, 1512, 1512]*2), self.assertRaisesRegex(ValueError, '塔血'):
                game.check_level()
        old = RenderedGame(record(), 0, (None, template))
        old_spec = old.specification(old.decks)['battle']
        self.assertNotIn('cardlvlmin', old_spec)
        self.assertEqual(old_spec['deck0']['sp'][0], {'d': 26000021})
        self.assertEqual(template, original)

    def bridge_pair(self, lane='right'):
        opts = duels.native_bridge(lane)
        pair = dict(record(), opponent='mirror', order=opts['order'], level=16,
                    bridge=dict(permutation=deepcopy(ORDER), moves=opts['opening'], until=600))
        for g in pair['games']:
            g.update(wave=[507, 1702], end=1100,
                     actions=duel.encode([(600, 0, 0, 3, 14), (600, 1, 0, 3, 17)]))
        pair['checksum'] = duel.checksum(pair)
        return pair

    def test_bridge_keeps_subsecond_taps_and_queue_in_native_window(self):
        for lane, times, cards in [('right', [0, 40, 41], [0, 2, 4]), ('left', [0, 21, 22], [0, 4, 2])]:
            pair = self.bridge_pair(lane)
            self.assertIn('16-bridge-'+lane, duels.library_id(pair))
            for seat in (0, 1):
                client = Client()
                client.spec['battle']['hbd'] = [{}, {}]
                for i in (0, 1):
                    client.spec['battle'][f'deck{i}']['sc'] = [{'d': 159000000}]
                g = RenderedGame(pair, seat, (client, client.spec))
                with patch.object(g, 'hp', return_value=[7728, 4858, 4858]*2):
                    g.load()
                    self.assertEqual(g.view()['startHp'], 17444)
                    with self.assertRaisesRegex(ValueError, '桥头阶段'):
                        g.advance(600)
                self.assertEqual(g.view()['hand'], pair['order'][0][:4])
                taps = [s.split() for s in client.calls if s.startswith('replay-schedule-card')][:3]
                self.assertEqual([int(t[1]) for t in taps], [1-seat, seat, seat])
                self.assertEqual([int(t[2]) for t in taps], [n.HOG[i] for i in cards])
                self.assertEqual([int(t[-1])-91 for t in taps], times)
                self.assertEqual([int(t[4]) for t in taps],
                                 [(31500-y*1000 if seat else y*1000+500) for *_,y in pair['bridge']['moves']])
                run = renderer.describe(pair, seat)
                self.assertEqual([e['t'] for e in run['events']], times+[600, 600])
                self.assertNotIn('frames', run)

    def test_bridge_rejects_bad_levels_shuffles_commands_and_overlap(self):
        for mutate in (lambda r: r.update(level=15), lambda r: r.update(level=16.0),
                       lambda r: r['bridge'].update(permutation=[[0]*8]*2),
                       lambda r: r['bridge'].update(until=200),
                       lambda r: r['bridge']['moves'][1].__setitem__(2, 3),
                       lambda r: r['bridge']['moves'][2].__setitem__(0, 40),
                       lambda r: r['games'][1].update(wave=[0, -1]),
                       lambda r: r['games'][1].update(actions=record()['games'][0]['actions'])):
            pair = self.bridge_pair()
            mutate(pair)
            pair['checksum'] = duel.checksum(pair)
            with self.assertRaises(ValueError):
                renderer.describe(pair, 1)
        old = record()
        self.assertNotEqual(duels.library_id(old), duels.library_id(dict(old, level=16)))

    def test_rg_verification_uses_real_unit_owners_and_first_live_tick_after_swapping(self):
        pair = record()
        for game in pair['games']:
            game.update(end=40, actions=duel.encode([
                (0, 0, 3, 6, 10), (0, 1, 0, 3, 17), (10, 0, 0, 16, 14)]))
        pair['checksum'] = duel.checksum(pair)
        wrong_owner = False
        missing_hog = False

        def trace(game, visit):
            players = []
            for deck, order in zip(game.decks, game.order, strict=True):
                slots = [dict(cardId=deck[i]) for i in order]
                players.append(dict(hand=slots[:4], cycle=slots[4:]))
            objects = []
            game.state = dict(players=players[::1-2*game.seat], objects=objects)
            for tick in range(41):
                for when, side, cid, hp in [(1, 1, 26000024, 4200), (3, 0, 27000000, 1400),
                                             (11, 0, 26000021, 0), (12, 0, 26000021, 2711)]:
                    if tick == when and not (missing_hog and cid == 26000021):
                        owner = side ^ game.seat
                        if wrong_owner and game.seat and cid == 27000000:
                            owner = 0
                        objects.append(dict(cardId=cid, owner=owner, maxHp=hp, hp=hp,
                                            nativeObjectId=5000010+tick))
                visit(game, tick)
            return dict(seat=game.seat)

        with patch.object(RenderedGame, 'verify_trace', trace), \
                patch.object(RenderedGame, 'view', return_value={'raw': [0, 0]}):
            report = verify_client.verify(pair, (None, None))
            for seat, game in enumerate(report['games']):
                self.assertIn('firstUnits', game)
                self.assertEqual(game['firstUnits'], {
                    'cannon': dict(tick=3, owner=seat, maxHp=1400),
                    'royal-giant': dict(tick=1, owner=1-seat, maxHp=4200),
                    'hog-rider': dict(tick=12, owner=seat, maxHp=2711)})
            wrong_owner = True
            with self.assertRaisesRegex(ValueError, 'cannon'):
                verify_client.verify(pair, (None, None))
            wrong_owner, missing_hog = False, True
            with self.assertRaisesRegex(ValueError, 'hog-rider'):
                verify_client.verify(pair, (None, None))

    def test_visible_wave_counts_unique_units_and_checks_each_skeleton(self):
        pair = self.bridge_pair()
        for game in pair['games']:
            game['wave'] = [0, 0]
        pair['checksum'] = duel.checksum(pair)
        wrong_owner = stays_alive = False

        def run_trace(game, visit):
            players = []
            for deck, order in zip(game.decks, game.order, strict=True):
                ordered = [{'cardId': deck[i]} for i in order]
                players.append(dict(hand=ordered[:4], cycle=ordered[4:]))
            game.state = dict(players=players[::1-2*game.seat])
            for tick in (0, 1, 40, 41, 42, 109, 110, 600):
                game.state['objects'] = []
                for i, item in enumerate(objects):
                    if tick < (1 if i == 0 else 41 if i == 1 else 42):
                        continue
                    owner = game.seat ^ int(i == 0)
                    if wrong_owner and game.seat and i == 4:
                        owner ^= 1
                    hp = 0 if not i and tick >= 110 and not stays_alive else item['maxHp']
                    game.state['objects'].append(dict(item, hp=hp, owner=owner))
                visit(game, tick)
            return dict(seat=game.seat)

        objects = [dict(cardId=cid, maxHp=hp, nativeObjectId=i) for i, (cid, hp) in enumerate(
            [(26000021, 2711), (26000038, 2102)] + [(26000010, 130)] * 3)]
        with patch.object(RenderedGame, 'verify_trace', run_trace), \
                patch.object(RenderedGame, 'hp', return_value=[7728, 4858, 4858]*2), \
                patch.object(RenderedGame, 'view', return_value={'raw': [0, 0]}):
            report = verify_client.verify(pair, (None, None))
            self.assertEqual(report['level'], 16)
            self.assertEqual([game['unitCounts']['26000010'] for game in report['games']], [3, 3])
            for game in report['games']:
                self.assertEqual(game['defense'], dict(hogFirst=1, hogGone=110, hpAtClear=[7728, 4858, 4858],
                                                       towerHits=0))
            wrong_owner = True
            with self.assertRaisesRegex(ValueError, '归属'):
                verify_client.verify(pair, (None, None))
            wrong_owner, stays_alive = False, True
            with self.assertRaisesRegex(ValueError, '退场'):
                verify_client.verify(pair, (None, None))
            stays_alive = False
            objects[-1]['maxHp'] = 129
            with self.assertRaisesRegex(ValueError, '生命上限'):
                verify_client.verify(pair, (None, None))
            objects.pop()
            with self.assertRaisesRegex(ValueError, '三只骷髅兵'):
                verify_client.verify(pair, (None, None))

    def test_verify_pairs_share_one_visible_client_and_keep_single_output_compatible(self):
        for names in (['right'], ['left', 'right']):
            args = ['verify_client', '--render-mumu', '2']
            for name in names:
                args.extend(['--match', name])
            with patch('sys.argv', args), patch.object(matches, 'read', return_value=self.bridge_pair()), \
                    patch.object(mumu, 'offline', return_value=nullcontext('client')) as offline, \
                    patch.object(verify_client, 'verify', return_value={'level': 16}) as verify, \
                    redirect_stdout(StringIO()) as captured, redirect_stderr(StringIO()):
                verify_client.main()
            offline.assert_called_once_with('2', rendered=True, background=True)
            self.assertEqual([c.args[1] for c in verify.call_args_list], ['client'] * len(names))
            self.assertEqual(json.loads(captured.getvalue()),
                             {'level': 16} if len(names) == 1 else {k: {'level': 16} for k in names})

    def test_visible_and_training_profiles_only_accept_their_own_component(self):
        from test_daybreak_check import Device
        original = daybreak_check.PROBE
        for start, expected, other in [
            (native_duel.render_port(), native_duel.RENDER_PROBE, original),
            (daybreak_check.offline_port, original, native_duel.RENDER_PROBE),
        ]:
            device = Device()
            device.probe = other
            with self.assertRaises(RuntimeError), start(device):
                self.fail('wrong profile')
            self.assertEqual(device.starts, 0)
            device.probe = expected
            with start(device):
                self.assertTrue(device.running)
                self.assertEqual(daybreak_check.PROBE, original)
                self.assertEqual(device.rules, {'-4','-6'})
            self.assertFalse(device.running or device.rules or device.port)

    @unittest.skipUnless((native_train.ck.OUT/'mumu_native_20261226'/'latest.npz').is_file(),
                         'requires local native champion')
    def test_frozen_training_checkpoint_still_loads_after_player_import(self):
        native_duel.render_port()
        meta, models = native_train.read(native_train.ck.OUT/'mumu_native_20261226')
        self.assertEqual((meta['best'], meta['update']), (1, 4))
        self.assertEqual(set(native_duel.NativeGame.actor()), set(models['champion']))

    def test_actual_hands_queues_and_physical_order(self):
        client = Client()
        for seat in (0, 1):
            client.calls.clear()
            game = RenderedGame(record(), seat, (client, client.spec))
            game.load()
            for side in (0, 1):
                player = game.state['players'][side ^ seat]
                self.assertEqual(cards(player), [game.decks[side][i] for i in ORDER[side]])
            self.assertEqual(client.config['battle'][f'avatar{seat}']['name'], 'Hog 2.6')
            self.assertEqual(client.spec['battle']['avatar0'], {})
            self.assertEqual(game.view()['hand'], ORDER[0][:4])
            actual = [cmd for cmd in client.calls if cmd.startswith('replay-schedule-card')]
            self.assertEqual(actual, [
                'replay-schedule-card 0 %d 3500 14500 91' % (26000024 if seat else 28000011),
                'replay-schedule-card 1 %d 3500 17500 91' % (28000011 if seat else 26000024)])
            game.advance(1)
            self.assertEqual(game.elapsed, 1)
            with self.assertRaises(ValueError):
                game.advance(0)
            with self.assertRaisesRegex(ValueError, '终局时刻'):
                game.advance(game.end)

    def test_changed_queue_or_unconfirmed_play_stops_before_resume(self):
        client = Client()
        pair = record()
        pair['order'][0][4:] = reversed(pair['order'][0][4:])
        pair['checksum'] = duel.checksum(pair)
        with self.assertRaisesRegex(ValueError, '队列'):
            RenderedGame(pair, 0, (client, client.spec)).load()
        self.assertFalse(any(c.startswith('replay-schedule') for c in client.calls))
        client.execute_delay = 1
        with self.assertRaisesRegex(ValueError, '未确认'):
            RenderedGame(record(), 1, (client, client.spec)).load()
        self.assertNotIn('resume', client.calls)

    def test_cannot_use_the_simulation_vm_or_reuse_a_legacy_server(self):
        with patch.object(mumu, 'manager', return_value=dict(index='2', name=mumu.NAME, created_timestamp=1)):
            with self.assertRaisesRegex(ValueError, 'Hog26-Render-15'), mumu.offline('2', rendered=True):
                self.fail()
        self.assertNotEqual(serve.duel_version('0', '2'), serve.duel_version('0', None))
        self.assertNotEqual(serve.duel_version('0', '2'), serve.duel_version('0', '3'))
        with patch.object(serve,'urlopen') as opened, patch.object(serve,'start') as start:
            opened.return_value.__enter__.return_value.read.return_value = serve.duel_version('0','2')
            serve.main(['--matches','--no-browser','--native-mumu','0','--render-mumu','2'])
            start.assert_not_called()

    def test_waits_for_only_the_named_adb_transport_after_cold_start(self):
        vm = dict(created_timestamp=5, is_process_started=True, is_android_started=True,
                  adb_host_ip='127.0.0.1', adb_port=16448)
        serial = '127.0.0.1:16448'
        calls = []
        states = iter(['offline','device'])

        def adb(endpoint, command, *args):
            self.assertEqual(endpoint, serial)
            calls.append((command, *args))
            if command == 'devices':
                return '127.0.0.1:16416\tdevice\n'+serial+'\t'+next(states)
            if command == 'connect':
                return 'connected to '+serial

        @contextmanager
        def connect(endpoint, *, rendered):
            self.assertEqual(endpoint, serial)
            self.assertTrue(rendered)
            yield 'visible'

        with patch.object(mumu, 'player', return_value=vm), patch.object(mumu, 'adb', adb), \
                patch.object(mumu, 'connect', connect), patch.object(mumu.time, 'sleep'):
            with mumu.offline('2', rendered=True) as value:
                self.assertEqual(value, 'visible')
        self.assertEqual(calls, [('devices',), ('disconnect', serial), ('connect', serial),
                                 ('devices',), ('disconnect', serial)])

    def test_reports_launch_failure_and_releases_own_instance(self):
        off = dict(created_timestamp=5, is_process_started=False, is_android_started=False)
        failed = dict(off, is_process_started=True, launch_err_code=-2147467259,
                      launch_err_msg='VERR_NEM_MAP_PAGES_FAILED')
        with patch.object(mumu, 'player', side_effect=[off, failed, failed, off]), \
                patch.object(mumu, 'manager') as manager, patch.object(mumu.time, 'sleep'), \
                patch.object(mumu, 'adb') as adb:
            with self.assertRaisesRegex(RuntimeError, '无法分配内存'), mumu.offline('2', rendered=True):
                self.fail('unexpected device access')
            self.assertEqual([c.args for c in manager.call_args_list],
                             [('control','-v','2','launch'), ('control','-v','2','shutdown')])
            adb.assert_not_called()

    def test_start_local_adb_once_only_for_refused_initial_device_list(self):
        vm = dict(created_timestamp=5, is_process_started=True, is_android_started=True,
                  adb_host_ip='127.0.0.1', adb_port=16448)
        serial = '127.0.0.1:16448'
        refused = RuntimeError('adb.exe: cannot connect to daemon at tcp:127.0.0.1:5037: refused')
        connected = serial + '\tdevice'
        for sequence, starts, success in [([refused, connected], 1, True),
                                          ([refused, refused], 1, False),
                                          ([RuntimeError('device offline')], 0, False)]:
            with self.subTest(sequence=sequence), patch.object(mumu, 'player', return_value=vm), \
                    patch.object(mumu, 'adb', side_effect=sequence) as adb, \
                    patch.object(mumu, 'start_local_adb') as start, patch.object(mumu, 'connect'):
                with (nullcontext() if success else self.assertRaises(RuntimeError)):
                    with mumu.offline('2', rendered=True, background=True):
                        pass
                self.assertEqual(start.call_count, starts)
                self.assertEqual([c.args for c in adb.call_args_list], [(serial, 'devices')]*len(sequence))

    def test_start_local_adb_uses_the_existing_sdk_daemon_port(self):
        with patch('hog_engine.android._adb_program', return_value='adb.exe'), \
                patch('hog_engine.android.subprocess.run') as run:
            mumu.start_local_adb()
            self.assertEqual(run.call_args.args[0], ['adb.exe', '-P', '5037', 'start-server'])
            run.side_effect = subprocess.TimeoutExpired('adb', 30)
            with self.assertRaisesRegex(RuntimeError, '本机 ADB'):
                mumu.start_local_adb()

    def test_background_check_hides_only_the_window_it_launched(self):
        off = dict(created_timestamp=5, is_process_started=False, is_android_started=False)
        ready = dict(off, is_process_started=True, is_android_started=True, main_wnd='1234',
                     adb_host_ip='127.0.0.1', adb_port=16448)
        for running in (False, True):
            states = [ready] if running else [off, ready, ready, ready, off]
            with self.subTest(running=running), patch.object(mumu, 'player', side_effect=states), \
                    patch.object(mumu, 'manager') as manager, patch.object(mumu.time, 'sleep'), \
                    patch.object(mumu, 'adb', side_effect=['127.0.0.1:16448\tdevice', '1'] * 2), \
                    patch.object(mumu, 'connect'):
                with mumu.offline('2', rendered=True, background=True):
                    pass
                self.assertEqual([c.args[-1] for c in manager.call_args_list],
                                 [] if running else ['launch', 'hide_window', 'shutdown'])

    def test_background_hides_while_manager_launch_is_still_waiting(self):
        off = dict(created_timestamp=5, is_process_started=False, is_android_started=False)
        ready = dict(off, is_process_started=True, is_android_started=True, main_wnd='1234', pid=12,
                     adb_host_ip='127.0.0.1', adb_port=16448)
        hidden = threading.Event()
        def command(*args):
            if args[-1] == 'launch':
                self.assertTrue(hidden.wait(2), 'window was exposed until launch returned')
            if args[-1] == 'hide_window':
                hidden.set()
        with patch.object(mumu, 'player', side_effect=[off, ready, ready, ready, ready, off]), \
                patch.object(mumu, 'manager', side_effect=command) as manager, patch.object(mumu.time, 'sleep'), \
                patch.object(mumu, 'adb', side_effect=['127.0.0.1:16448\tdevice', '1'] * 2), \
                patch.object(mumu, 'connect'):
            with mumu.offline('2', rendered=True, background=True):
                pass
            self.assertEqual([c.args[-1] for c in manager.call_args_list], ['launch', 'hide_window', 'shutdown'])

    def test_manager_timeout_after_a_confirmed_new_boot_uses_one_launch(self):
        off = dict(created_timestamp=5, is_process_started=False, is_android_started=False, android_version='12.0')
        ready = dict(off, is_process_started=True, is_android_started=True, main_wnd='1234', pid=12,
                     adb_host_ip='127.0.0.1', adb_port=16448)
        for cause in [subprocess.CalledProcessError(4294966794, 'launch'),subprocess.TimeoutExpired('launch',45)]:
            def command(*args):
                if args[-1] == 'launch':
                    raise RuntimeError('launch timeout') from cause
            with self.subTest(cause=cause), patch.object(mumu,'player',side_effect=[off,ready,ready,ready,ready,off]), \
                    patch.object(mumu,'_vm_state',side_effect=[('uuid','poweroff','a'),('uuid','running','b')]), \
                    patch.object(mumu,'manager',side_effect=command) as manager, patch.object(mumu.time,'sleep'), \
                    patch.object(mumu,'adb',side_effect=['127.0.0.1:16448\tdevice','1'] * 2), \
                    patch.object(mumu,'connect'):
                with mumu.offline('2',rendered=True,background=True):
                    pass
                self.assertEqual([c.args[-1] for c in manager.call_args_list], ['launch','hide_window','shutdown'])

    def test_manager_error_never_claims_an_unconfirmed_boot(self):
        off = dict(created_timestamp=5, is_process_started=False, is_android_started=False, android_version='12.0')
        def command(*args):
            raise RuntimeError('launch timeout') from subprocess.CalledProcessError(-502, 'launch')
        for stamp,boot in [(6, ('uuid','running','b')), (5, ('other','running','b')),
                           (5, ('uuid','running','a')), (5, None)]:
            other = dict(off, created_timestamp=stamp, is_process_started=True, main_wnd='1234', pid=12)
            with self.subTest(boot=boot), patch.object(mumu,'player',side_effect=[off,other]), \
                    patch.object(mumu,'_vm_state',side_effect=[('uuid','poweroff','a'),boot]), \
                    patch.object(mumu,'manager',side_effect=command) as manager, patch.object(mumu,'adb') as adb:
                with self.assertRaisesRegex(RuntimeError, 'launch timeout'), mumu.offline('2', rendered=True, background=True):
                    self.fail('unexpected device access')
                self.assertEqual([c.args[-1] for c in manager.call_args_list], ['launch'])
                adb.assert_not_called()

    def test_background_hides_a_window_that_appears_after_android_is_ready(self):
        off = dict(created_timestamp=5, is_process_started=False, is_android_started=False)
        ready = dict(off, is_process_started=True, is_android_started=True,
                     adb_host_ip='127.0.0.1', adb_port=16448)
        window = dict(ready, main_wnd='1234')
        for rendered in (False, True):
            with self.subTest(rendered=rendered), patch.object(mumu, 'player',
                    side_effect=[off, ready, window, window, off]), \
                    patch.object(mumu, 'manager') as manager, patch.object(mumu.time, 'sleep'), \
                    patch.object(mumu, 'adb', side_effect=['127.0.0.1:16448\tdevice', '1'] * 2), \
                    patch.object(mumu, 'connect'):
                with mumu.offline('2' if rendered else '0', rendered=rendered, background=True):
                    self.assertEqual([c.args[-1] for c in manager.call_args_list], ['launch', 'hide_window'])
                self.assertEqual([c.args[-1] for c in manager.call_args_list], ['launch', 'hide_window', 'shutdown'])

    def test_cold_start_waits_for_android_and_recovers_a_lost_transport_before_preflight(self):
        off = dict(created_timestamp=5, is_process_started=False, is_android_started=False)
        ready = dict(off, is_process_started=True, is_android_started=True,
                     adb_host_ip='127.0.0.1', adb_port=16448)
        serial = '127.0.0.1:16448'
        states = iter(['device', 'device', 'device', 'offline', 'device', 'device'])
        probes = iter(['', '1', RuntimeError('device offline'), '1', '1'])
        events = []

        def adb(endpoint, command, *args):
            self.assertEqual(endpoint, serial)
            if command == 'devices':
                return '127.0.0.1:16416\tdevice\n'+serial+'\t'+next(states)
            if command == 'shell':
                self.assertEqual(args, ('getprop sys.boot_completed',))
                value = next(probes)
                events.append(str(value))
                if isinstance(value, Exception):
                    raise value
                return value
            self.assertEqual(args, (serial,))
            events.append(command)
            return 'connected to '+serial

        @contextmanager
        def connect(endpoint, *, rendered):
            self.assertEqual((endpoint, rendered), (serial, True))
            events.append('preflight')
            yield 'visible'

        with patch.object(mumu, 'player', side_effect=[off, ready, ready, ready, ready, off]), \
                patch.object(mumu, 'manager') as manager, patch.object(mumu, 'adb', adb), \
                patch.object(mumu, 'connect', connect), patch.object(mumu.time, 'sleep'):
            with mumu.offline('2', rendered=True):
                self.assertEqual(events, ['', '1', 'device offline', 'disconnect', 'connect', '1', '1', 'preflight'])
            self.assertEqual(events[-1], 'disconnect')
            self.assertEqual([c.args[-1] for c in manager.call_args_list], ['launch', 'shutdown'])

    def test_reconnect_never_reuses_a_reassigned_adb_port(self):
        ready = dict(created_timestamp=5, is_process_started=True, is_android_started=True,
                     adb_host_ip='127.0.0.1', adb_port=16448)
        with patch.object(mumu, 'player', side_effect=[ready, dict(ready, adb_port=16480)]), \
                patch.object(mumu, 'adb', return_value='127.0.0.1:16448\toffline') as adb, \
                patch.object(mumu, 'connect') as connect:
            with self.assertRaisesRegex(ValueError, '专用实例已改变'), mumu.offline('2', rendered=True):
                self.fail('unexpected device access')
            adb.assert_called_once_with('127.0.0.1:16448', 'devices')
            connect.assert_not_called()

    def test_boot_check_times_out_without_starting_a_partial_preflight(self):
        off = dict(created_timestamp=5, is_process_started=False, is_android_started=False)
        ready = dict(off, is_process_started=True, is_android_started=True,
                     adb_host_ip='127.0.0.1', adb_port=16448)
        with patch.object(mumu, 'player', side_effect=[off, ready, ready, off]), \
                patch.object(mumu, 'manager') as manager, patch.object(mumu.time, 'sleep'), \
                patch.object(mumu.time, 'monotonic', side_effect=[0, 1, 2, 121, 122, 123]), \
                patch.object(mumu, 'adb', side_effect=['127.0.0.1:16448\tdevice', '0']), \
                patch.object(mumu, 'connect') as connect:
            with self.assertRaisesRegex(ValueError, 'ADB 上线超时'), mumu.offline('2', rendered=True):
                self.fail('unexpected preflight')
            connect.assert_not_called()
            self.assertEqual([c.args[-1] for c in manager.call_args_list], ['launch', 'shutdown'])

    def test_manager_reports_update_or_instance_error(self):
        with patch.object(mumu.subprocess, 'run', side_effect=FileNotFoundError):
            with self.assertRaisesRegex(RuntimeError, '更新完成后重试'):
                mumu.manager('info', '-v', '2')
        for reply in (b'{"error_code":1, "error_msg":"offline"}', b'{"errcode":1,"errmsg":"offline"}'):
            with patch.object(mumu.subprocess, 'run') as run:
                run.return_value.stdout = reply
                with self.assertRaisesRegex(ValueError, 'offline'):
                    mumu.manager('info', '-v', '2')

    def test_vm_state_distinguishes_clean_unregister_from_unknown_failure(self):
        from subprocess import CompletedProcess
        with patch.object(mumu.subprocess, 'run', side_effect=[
                CompletedProcess([], 1, b'', b'VBOX_E_OBJECT_NOT_FOUND'),
                CompletedProcess([], 1, b'', b'failed'),
                CompletedProcess([], 0, b'name="MuMuPlayer-12.0-1"\nUUID="a"\nVMState="running"\nVMStateChangeTime="b"'),
                CompletedProcess([], 0, b'name="MuMuPlayer-12.0-2"\nUUID="a"\nVMState="running"\nVMStateChangeTime="b"')]):
            self.assertEqual(mumu._vm_state('2'), (None, 'unregistered', None))
            self.assertIsNone(mumu._vm_state('2'))
            self.assertIsNone(mumu._vm_state('2'))
            self.assertEqual(mumu._vm_state('2'), ('a', 'running', 'b'))

    def test_render_shell_crash_retries_once_after_same_vm_powers_down(self):
        off = dict(created_timestamp=5, android_version='12.0', is_process_started=False,
                   is_android_started=False)
        booting = dict(off, is_process_started=True)
        ready = dict(booting, is_android_started=True, adb_host_ip='127.0.0.1', adb_port=16448)
        stopped = ('uuid', 'poweroff', 'a')
        running = ('uuid', 'running', 'b')
        with patch.object(mumu, 'player', side_effect=[
                off, booting, off, off, off, off, ready, ready, ready, off]), \
                patch.object(mumu, '_vm_state', side_effect=[
                    (None, 'unregistered', None), running, running, stopped]), \
                patch.object(mumu, '_power_button') as button, \
                patch.object(mumu, 'manager') as manager, patch.object(mumu.time, 'sleep'), \
                patch.object(mumu, 'adb', side_effect=['127.0.0.1:16448\tdevice', '1'] * 2), \
                patch.object(mumu, 'connect') as connect:
            with mumu.offline('2', rendered=True):
                pass
            button.assert_called_once_with('uuid')
            self.assertEqual([c.args[-1] for c in manager.call_args_list], ['launch', 'launch', 'shutdown'])
            connect.assert_called_once_with('127.0.0.1:16448', rendered=True)

    def test_second_render_shell_crash_stops_without_relaunch_loop(self):
        off = dict(created_timestamp=5, android_version='12.0', is_process_started=False,
                   is_android_started=False)
        booting = dict(off, is_process_started=True)
        stopped = ('uuid', 'poweroff', 'a')
        first, second = ('uuid', 'running', 'b'), ('uuid', 'running', 'c')
        with patch.object(mumu, 'player', side_effect=[
                off, booting, off, off, off, off, booting, off, off, off]), \
                patch.object(mumu, '_vm_state', side_effect=[
                    stopped, first, first, stopped, second, second, stopped]), \
                patch.object(mumu, '_power_button') as button, patch.object(mumu.time, 'sleep'), \
                patch.object(mumu, 'manager') as manager, patch.object(mumu, 'adb') as adb:
            with self.assertRaisesRegex(RuntimeError, '窗口.*退出'), mumu.offline('2', rendered=True):
                self.fail('unexpected device access')
            self.assertEqual(button.call_count, 2)
            self.assertEqual([c.args[-1] for c in manager.call_args_list], ['launch', 'launch'])
            adb.assert_not_called()

    def test_crash_does_not_touch_another_boot_or_preexisting_vm(self):
        off = dict(created_timestamp=5, android_version='12.0', is_process_started=False,
                   is_android_started=False)
        booting = dict(off, is_process_started=True)
        for initial, current in [('poweroff', ('uuid', 'running', 'changed')),
                                 ('running', ('uuid', 'running', 'b'))]:
            with self.subTest(initial=initial), patch.object(mumu, 'player',
                    side_effect=[off, booting, off, off, off]), \
                    patch.object(mumu, '_vm_state', side_effect=[
                        ('uuid', initial, 'a'), ('uuid', 'running', 'b'), current]), \
                    patch.object(mumu, '_power_button') as button, \
                    patch.object(mumu, 'manager') as manager, patch.object(mumu.time, 'sleep'), \
                    patch.object(mumu, 'adb') as adb:
                with self.assertRaisesRegex(RuntimeError, '窗口.*退出|后台.*运行'), mumu.offline('2', rendered=True):
                    self.fail('unexpected device access')
                button.assert_not_called()
                self.assertNotIn('shutdown', [c.args[-1] for c in manager.call_args_list])
                adb.assert_not_called()

    def test_native_file_handoff_does_not_start_simulation_or_expand_frames(self):
        service = duels.Service(self.fail, describe_client=renderer.describe)
        pair = record()
        with patch.object(duels, 'expand', side_effect=AssertionError('web animation')):
            run = matches.replay(None, dict(match=pair, seat=1), service=service)
            self.assertTrue(run['client'])
            self.assertEqual(run['record']['seat'], 1)
            self.assertNotIn('frames', run)
            with self.assertRaisesRegex(ValueError, '版本'):
                matches.replay(None, dict(match=dict(pair, profile='other')), service=service)
        self.assertFalse(service.cache)

    def test_client_verification_progress_does_not_accumulate_labels_between_updates(self):
        from contextlib import nullcontext
        from types import SimpleNamespace
        service = duels.Service(lambda: nullcontext('vm'), describe_client=renderer.describe)
        pair = record()
        seen = []

        def replay(record, seat, connection, visit):
            game = SimpleNamespace(seat=seat)
            for tick in (0, 1, 99, 100, 101):
                visit(game, tick)
                seen.append(service.status)

        with patch.object(duel, 'simulate', return_value=pair), patch.object(duel, 'replay', replay), \
                patch.object(matches, 'save'):
            service.create(None, {k: pair[k] for k in ('engine', 'opponent', 'seed')})
        self.assertEqual(seen, [f'复核{seat} · 已推演 {seconds} 秒'
                                for seat in ('原席', '换边') for seconds in (0, 0, 0, 5, 5)])
        self.assertEqual(service.status, '')

    def test_recording_for_native_player_verifies_both_seats_without_web_cache(self):
        from contextlib import nullcontext
        service = duels.Service(lambda: nullcontext('vm'), describe_client=renderer.describe)
        pair = record()
        with patch.object(duel, 'simulate', return_value=pair), patch.object(duel, 'replay') as replay, \
                patch.object(matches, 'save') as save, patch.object(duels, 'expand', side_effect=AssertionError):
            service.create(None, {k:pair[k] for k in ('engine','opponent','seed')})
            self.assertEqual([c.args[:3] for c in replay.call_args_list], [(pair,0,'vm'),(pair,1,'vm')])
            save.assert_called_once_with('full-native-royal-giant-20261229', pair)
            self.assertFalse(service.cache)
            replay.side_effect = [None, ValueError('错局')]
            with self.assertRaisesRegex(ValueError, '错局'):
                service.create(None, {k:pair[k] for k in ('engine','opponent','seed')})
            self.assertEqual(save.call_count, 1)


class Controller(unittest.TestCase):
    def setUp(self):
        self.released = threading.Event()
        self.shown = threading.Event()
        self.called = []

        @contextmanager
        def connection(*, background=False):
            self.called.append(1)
            self.background.append(background)
            try:
                yield None, None
            finally:
                self.released.set()

        self.background = []
        self.player = renderer.Player(connection, self.shown.set)
        self.addCleanup(self.player.close)

    def call(self, op, **kwargs):
        return self.player.handle(None, dict(op=op, **kwargs))

    def test_reload_keeps_the_same_paused_game_and_retires_the_old_token(self):
        loads=[]
        def load(game):
            loads.append(game.seat)
            game.state=dict(tick=n.START)
        def open_at(tick,seat=0):
            token=self.call('open',match=record(),playing=False,seat=seat,tick=tick,background=True)['session']
            with self.player.changed:
                self.assertTrue(self.player.changed.wait_for(lambda: self.player.job.phase=='paused'
                                and self.player.job.frame['tick']==tick,2))
            return token
        with patch.object(RenderedGame,'load',load), \
                patch.object(RenderedGame,'advance',lambda game,t: game.state.update(tick=n.START+t)), \
                patch.object(RenderedGame,'speed',lambda *args:None), \
                patch.object(RenderedGame,'view',lambda game:dict(tick=game.elapsed)):
            first=open_at(3)
            self.call('park',session=first)
            self.assertFalse(self.released.wait(.05))
            token=open_at(3)
            self.assertNotEqual(first,token)
            self.call('park',session=first)
            self.assertEqual(self.call('status',session=token)['phase'],'paused')
            self.assertEqual(loads,[0])
            open_at(6)
            self.assertEqual(loads,[0])
            open_at(1)
            token=open_at(2,1)
            self.assertEqual(loads,[0,0,1])
            self.assertFalse(self.shown.is_set())
            self.assertEqual(len(self.called),1)
            self.call('close',session=token,wait=True)
            self.assertTrue(self.released.is_set())

    def test_preloading_a_later_tick_after_review_only_advances_the_difference(self):
        client = Client()
        self.player.connection = lambda *, background: nullcontext((client, client.spec))

        def open_paused(tick, background):
            token = self.call('open', match=record(), playing=False, tick=tick,
                              background=background)['session']
            with self.player.changed:
                self.assertTrue(self.player.changed.wait_for(
                    lambda: self.player.job.phase in ('paused', 'error'), 2))
            reply = self.call('status', session=token)
            self.assertFalse(reply['error'], reply['error'])
            self.assertEqual(reply['frame']['tick'], tick)
            return token

        playing = open_paused(5, False)
        self.assertTrue(self.shown.is_set())
        self.shown.clear()
        self.call('park', session=playing)
        prepared = open_paused(8, True)
        self.assertFalse(self.shown.is_set())
        self.call('park', session=prepared)
        watching = open_paused(8, False)
        self.assertTrue(self.shown.is_set())
        self.assertEqual(self.call('status', session=prepared)['phase'], 'closed')
        self.assertEqual([c for c in client.calls if c.startswith('advance-native ')],
                         ['advance-native 89', 'advance-native 5', 'advance-native 3'])
        self.call('close', session=watching, wait=True)

    def test_show_and_reload_after_background_preload_keep_one_scene(self):
        def load(game):
            game.state = dict(tick=n.START)

        with patch.object(RenderedGame, 'load', autospec=True, side_effect=load) as loads, \
                patch.object(RenderedGame, 'view', lambda game: dict(tick=game.elapsed)):
            first = self.call('open', match=record(), playing=False, background=True)
            with self.player.changed:
                self.assertTrue(self.player.changed.wait_for(lambda: self.player.job.phase == 'paused', 2))
            self.assertFalse(self.shown.is_set())
            self.call('show', session=first['session'])
            self.assertTrue(self.shown.wait(2))
            self.call('park', session=first['session'])
            reopened = self.call('open', match=record(), playing=False)
            self.assertEqual(reopened['frame'], dict(tick=0))
            self.assertEqual(self.background, [True])
            self.assertEqual(loads.call_count, 1)

    def test_reloading_during_scene_creation_keeps_the_first_load(self):
        entered, finish = threading.Event(), threading.Event()
        def load(game):
            entered.set()
            self.assertTrue(finish.wait(3))
            game.state = dict(tick=n.START)

        with patch.object(RenderedGame, 'load', autospec=True, side_effect=load) as loading, \
                patch.object(RenderedGame, 'view', lambda game: dict(tick=game.elapsed)):
            old = self.call('open', match=record(), playing=False, background=True)['session']
            self.assertTrue(entered.wait(2))
            self.call('park', session=old)
            new = self.call('open', match=record(), playing=False, background=True)
            finish.set()
            self.assertNotEqual(old, new['session'])
            with self.player.changed:
                self.assertTrue(self.player.changed.wait_for(lambda: self.player.job.phase == 'paused', 2))
            self.assertEqual(loading.call_count, 1)
            self.assertFalse(self.shown.is_set())

    def test_resume_playback_and_reopen_final_tick_without_seeking_from_zero(self):
        loads = []
        def load(game):
            loads.append(game.seat)
            game.state = dict(tick=n.START)
            game.verified = False
        def advance(game, tick):
            game.state['tick'] = n.START + tick
            game.verified = tick == game.end
        def wait_phase(phase):
            with self.player.changed:
                self.assertTrue(self.player.changed.wait_for(lambda: self.player.job.phase == phase, 2))

        with patch.object(RenderedGame, 'load', load), patch.object(RenderedGame, 'advance', advance), \
                patch.object(RenderedGame, 'speed'), patch.object(RenderedGame, 'request') as command, \
                patch.object(RenderedGame, 'view', lambda game: dict(tick=game.elapsed)):
            token = self.call('open', match=record(), tick=6, playing=False, background=True)['session']
            wait_phase('paused')
            self.call('park', session=token)
            token = self.call('open', match=record(), tick=0, playing=True, resume=True, background=True)['session']
            wait_phase('ended')
            self.call('park', session=token)
            self.call('open', match=record(), tick=10, playing=False, background=True)
            wait_phase('ended')
            self.assertEqual(loads, [0])
            command.assert_called_once_with('resume')
            self.assertFalse(self.shown.is_set())

    def test_park_expires_or_releases_before_a_new_duel(self):
        for interrupt in (False,True):
            with self.subTest(interrupt=interrupt), \
                    patch.object(RenderedGame,'load',lambda game:None), \
                    patch.object(RenderedGame,'view',lambda game:dict(tick=0)), \
                    patch.object(RenderedGame,'elapsed',0):
                self.released.clear()
                self.player.warm_seconds=10 if interrupt else .08
                token=self.call('open',match=record(),playing=False,background=True)['session']
                with self.player.changed:
                    self.assertTrue(self.player.changed.wait_for(lambda: self.player.job.phase=='paused',2))
                self.call('park',session=token)
                if interrupt:
                    self.player.release_parked()
                self.assertTrue(self.released.wait(2))
                self.assertEqual(self.call('status',session=token)['phase'],'closed')

    def test_new_native_game_releases_parked_player_and_blocks_concurrent_playback(self):
        request = {'engine': duel.NATIVE}
        service = duels.Service()
        def simulate(doc, data):
            self.assertTrue(self.released.is_set())
            self.assertFalse(self.player.busy)
            with self.assertRaisesRegex(ValueError, '正在推演'):
                self.call('open', match=record(), background=True)
            raise ValueError('test failure')

        with patch.object(RenderedGame, 'load', lambda game: setattr(game, 'state', dict(tick=n.START))), \
                patch.object(RenderedGame, 'view', lambda game: dict(tick=game.elapsed)), \
                patch.object(service, 'create', side_effect=simulate) as create:
            token = self.call('open', match=record(), playing=False, background=True)['session']
            with self.player.changed:
                self.assertTrue(self.player.changed.wait_for(lambda: self.player.job.phase == 'paused', 2))
            with self.assertRaisesRegex(ValueError, '请先结束'):
                self.player.simulate(service, None, request)
            create.assert_not_called()
            self.call('park', session=token)
            with self.assertRaisesRegex(ValueError, 'test failure'):
                self.player.simulate(service, None, request)
            self.assertFalse(self.player.simulating)
            self.assertEqual(self.call('status', session=token)['phase'], 'closed')

    def test_validation_precedes_start_and_no_browser_side_engine(self):
        for options in [dict(seat=True), dict(playing=1), dict(tick=11), dict(rate=0),
                        dict(rate=True), dict(background=1), dict(resume=1), dict(serial='127.0.0.1:1234'), dict(id='not-allowed')]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.call('open', match=record(), **options)
        for changed in [dict(profile='other'), dict(checksum='0'*64)]:
            with self.assertRaises(ValueError):
                self.call('open', match=dict(record(), **changed))
        self.assertFalse(self.called)
        data = renderer.describe(record(), 0)
        self.assertNotIn('frames', data)
        self.assertEqual(data['events'][0]['tap'], [3, 14])
        self.assertTrue(data['client'])

    def test_rewind_reloads_and_old_tabs_cannot_stop_new_game(self):
        loaded, commands = [], []

        def load(game):
            loaded.append(game.seat)
            game.state = dict(tick=n.START)
            game.verified = False

        def advance(game, tick):
            game.state['tick'] = n.START + tick
            game.verified = tick == game.end

        def wait_for(s, phase, tick):
            until = time.monotonic()+4
            while time.monotonic()<until:
                result = self.call('status', session=s)
                self.assertFalse(result['error'], result['error'])
                if result['phase'] == phase and result['frame']['tick'] == tick:
                    return
                time.sleep(.01)
            self.fail(result)

        with patch.object(RenderedGame, 'load', load), patch.object(RenderedGame, 'advance', advance), \
                patch.object(RenderedGame, 'view', lambda game: dict(tick=game.elapsed)), \
                patch.object(RenderedGame, 'request', lambda game,c: commands.append(c)), \
                patch.object(RenderedGame, 'speed', lambda game,r: None):
            old = self.call('open', match=record(), playing=False, tick=9)['session']
            wait_for(old, 'paused', 9)
            self.assertTrue(self.shown.is_set())
            self.call('set', session=old, tick=3)
            wait_for(old, 'paused', 3)
            new = self.call('open', match=record(), seat=1, playing=True)['session']
            self.assertTrue(self.call('close', session=old)['closed'])
            self.assertEqual(self.call('status', session=old)['phase'], 'closed')
            with self.assertRaisesRegex(ValueError, '切换对局'):
                self.call('set', session=old, tick=5)
            wait_for(new, 'ended', 10)
            self.assertEqual(loaded, [0, 0, 1])
            self.assertEqual(commands, ['resume'])  # Only the result animation free-runs.
            self.assertEqual(self.called, [1])
            self.call('close', session=new, wait=True)
            self.assertTrue(self.released.is_set())
            self.assertFalse(self.player.busy)

    def test_failure_keeps_error_and_releases_the_device(self):
        with patch.object(RenderedGame, 'load', side_effect=RuntimeError('not ready')):
            token = self.call('open', match=record())['session']
            self.assertTrue(self.released.wait(2))
            with self.player.changed:
                self.assertTrue(self.player.changed.wait_for(lambda: self.player.job.error, 2))
            status = self.call('status', session=token)
            self.assertIn('not ready', status['error'])
            self.assertFalse(status['playing'])
            self.assertEqual(len(self.called), 1)

    def test_background_replay_never_raises_window_on_open_retry_or_seat_switch(self):
        def load(game):
            if len(self.called) == 1:
                raise ConnectionError('app exited before first observation')
            game.state = dict(tick=n.START)

        with patch.object(RenderedGame, 'load', load), \
                patch.object(RenderedGame, 'view', lambda game: dict(tick=game.elapsed)):
            for seat in (1, 0):
                token = self.call('open', match=record(), seat=seat, playing=False, background=True)['session']
                with self.player.changed:
                    self.assertTrue(self.player.changed.wait_for(lambda: self.player.job.phase == 'paused', 3))
                self.assertFalse(self.shown.is_set())
            self.assertEqual(self.background, [True, True])
            self.call('show', session=token)
            self.assertTrue(self.shown.wait(2))
            self.call('close', session=token, wait=True)

    def test_startup_disconnect_reopens_same_paused_seat_in_fresh_client(self):
        attempts = []
        displayed = threading.Event()

        def view(game):
            displayed.set()
            return dict(tick=game.elapsed)

        def load(game):
            attempts.append(game.seat)
            if len(attempts) == 1:
                raise ConnectionError('app exited')
            self.assertTrue(self.released.is_set())
            game.state = dict(tick=n.START)

        with patch.object(RenderedGame, 'load', load), \
                patch.object(RenderedGame, 'advance', lambda game,t: game.state.update(tick=n.START+t)), \
                patch.object(RenderedGame, 'view', view), \
                patch.object(RenderedGame, 'speed', lambda game,r: None):
            token = self.call('open', match=record(), seat=1, playing=False, tick=6)['session']
            self.assertTrue(displayed.wait(2))
            self.assertTrue(self.shown.is_set())
            status = self.call('status', session=token)
            self.assertEqual((attempts, len(self.called)), ([1, 1], 2))
            self.assertEqual((status['phase'], status['frame'], status['error']), ('paused', {'tick': 6}, ''))
            self.call('close', session=token, wait=True)

    def test_startup_disconnect_is_bounded_and_does_not_restart_after_user_close(self):
        with patch.object(RenderedGame, 'load', side_effect=ConnectionError('app exited')):
            token = self.call('open', match=record())['session']
            with self.player.changed:
                self.assertTrue(self.player.changed.wait_for(lambda: self.player.job.error, 2))
            self.assertIn('app exited', self.call('status', session=token)['error'])
            self.assertEqual(len(self.called), 2)

        def close_while_loading(game):
            self.call('close', session=self.player.job.token)
            raise ConnectionError('cancelled')

        self.released.clear()
        with patch.object(RenderedGame, 'load', close_while_loading):
            token = self.call('open', match=record())['session']
            self.assertTrue(self.released.wait(2))
            self.assertEqual(self.call('status', session=token)['phase'], 'closed')
            self.assertEqual(len(self.called), 3)

    def test_disconnect_after_play_started_never_repeats_a_turn(self):
        def load(game):
            game.state = dict(tick=n.START)

        with patch.object(RenderedGame, 'load', load), \
                patch.object(RenderedGame, 'view', lambda game: dict(tick=game.elapsed)), \
                patch.object(RenderedGame, 'advance', side_effect=ConnectionError('lost')) as advance:
            token = self.call('open', match=record())['session']
            with self.player.changed:
                self.assertTrue(self.player.changed.wait_for(lambda: self.player.job.error, 2))
            status = self.call('status', session=token)
            self.assertEqual(status['frame'], {'tick': 0})
            self.assertIn('lost', status['error'])
            self.assertEqual((len(self.called), advance.call_count), (1, 1))


if __name__ == '__main__':
    unittest.main()
