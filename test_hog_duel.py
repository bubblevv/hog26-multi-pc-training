"""Paired full battles. No emulator, network or model checkpoint needed."""
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from hog_engine import duel as d
from hog_engine.local_duel import LocalGame
from hog_engine.native_duel import NativeGame
from tools.hog_lab import duels, matches, mumu, serve


class FullBattle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Exercise the real recorder with a deterministic, weight-free stand-in.
        def scripted(game, state, owner, actor, rng):
            return game.scripted(state, owner), None

        with patch.object(LocalGame, 'actor', return_value=None), \
                patch.object(duels.e.S.Match, 'decide', scripted):
            cls.record = d.simulate(d.LOCAL, 'royal-giant', 20261229)

    def test_round_trip_keeps_both_queues_and_never_uses_policy(self):
        raw = matches.compact(self.record)
        self.assertLess(len(raw), 2048)
        self.assertNotIn(b'frames', raw)
        record = json.loads(raw)
        with patch.object(LocalGame, 'actor', side_effect=AssertionError), \
                patch.object(LocalGame, 'choose', side_effect=AssertionError):
            for seat, game in enumerate(record['games']):
                run = matches.replay(None, dict(match=record, seat=seat, route='full'))
                self.assertEqual(run['frames'][0]['hand'], record['order'][0][:4])
                self.assertEqual(run['frames'][0]['draw'], record['order'][0][4])
                self.assertEqual(run['frames'][0]['mana'], [7607, 7607])
                self.assertEqual(len(run['frames']), game['end']+1)
                self.assertEqual(run['frames'][-1]['hp'], game['hp'])
                self.assertEqual(len(run['events'])*4, len(game['actions']))
                self.assertEqual(run['record']['seat'], seat)
        self.assertEqual(raw, matches.compact(record))

    def test_intermediate_divergence_rejected_even_with_identical_end(self):
        original = LocalGame.observation
        def changed(game):
            return original(game) + (b' ' if game.tick == d.START+1 else b'')
        with patch.object(LocalGame, 'observation', changed), self.assertRaisesRegex(ValueError, '逐刻'):
            d.replay(self.record, 0)

    def test_one_tiny_file_per_pair_in_shared_library(self):
        with TemporaryDirectory() as folder, patch.object(matches, 'LIBRARY', Path(folder)):
            name = 'full-royalesim-royal-giant-20261229'
            path = matches.save(name, self.record)
            self.assertEqual(path, matches.save(name, self.record))
            self.assertEqual(list(Path(folder).rglob('*.json')), [path])
            self.assertEqual(matches.read(name), self.record)
            row, = matches.catalog(None, {})['items']
            self.assertEqual(row['size'], path.stat().st_size)
            self.assertEqual(row['winners'], [g['winner'] for g in self.record['games']])
            (Path(folder)/'bad.json').write_text('{',encoding='utf8')
            self.assertEqual(matches.catalog(None, {'scope': 'full'}), dict(items=[row], errors=[]))
            self.assertEqual(len(matches.catalog(None, {})['errors']), 1)
            with self.assertRaises(ValueError):
                matches.catalog(None, {'scope': 'other'})

    def test_invalid_inputs_never_open_an_engine(self):
        for bad in (dict(profile='other'), dict(seed=True), dict(engine='other'),
                    dict(order=[[0]*8]*2), dict(games=[]), dict(frames=[]),
                    dict(seed=-1), dict(seed=2**31), dict(opponent='../other')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                d.validate(dict(self.record, **bad))
        for key, value in [('trace', '0'*64), ('actions', 'oops'), ('end', 1), ('winner', False)]:
            bad = deepcopy(self.record)
            bad['games'][1][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                d.replay(bad, 0)
        for bad in (dict(seat=True), dict(seat=2), dict(route='late'), dict(id='other')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                matches.replay(None, dict(match=self.record, **bad))
        with self.assertRaisesRegex(ValueError, '原生局'):
            d.simulate(d.NATIVE, 'giant', 1)

    def test_compact_commands_validate_time_order_and_skills(self):
        pair = [(0, 0, 7, 17, 31), (0, 1, 0, 0, 0)]
        moves = pair + [(7100, 0, d.SKILL, 0, 0)]
        self.assertEqual(d.decode(d.encode(moves), 7101, d.LOCAL, 'giant'), moves)
        for actions in (pair[::-1], pair+pair, moves, pair+[(10, 1, 2, 1, 1)]):
            with self.assertRaises(ValueError):
                d.decode(d.encode(actions), 10, d.LOCAL, 'giant')
        with self.assertRaises(ValueError):
            d.decode(d.encode(moves), 7101, d.NATIVE, 'mirror')
        for invalid in [(1,0,0,0,0), (0,2,0,0,0), (0,0,9,0,0), (0,0,0,18,0),
                        (0,0,0,0,32), (0,0,0,-1,0), (0,False,0,0,0)]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                d.encode([invalid])


class NativeAdapter(unittest.TestCase):
    def test_native_observations_ignore_only_transport_and_preserve_play(self):
        game = NativeGame(41, 'graveyard', 1, (None, None))
        game.state = dict(tick=530, finalized=False, winner=None, generation=1,
                          crownsRaw=[0, 0], players=[dict(elixirRaw=50360)],
                          objects=[dict(nativeObjectId=5000001, cardId=-1, owner=0, hp=1234, x=3500)])
        before = game.observation()
        game.state['generation'] = 2
        self.assertEqual(before, game.observation())
        self.assertEqual(game.hp(), [0, 0, 0, 0, 1234, 0])
        for key, field in [('players', 'elixirRaw'), ('objects', 'hp'), ('objects', 'x')]:
            game.state[key][0][field] += 1
            self.assertNotEqual(before, game.observation())
            game.state[key][0][field] -= 1

    def test_native_seat_swap_uses_real_slot_permutations(self):
        perm = [[7,4,5,1,2,6,0,3], [3,6,0,7,2,5,1,4]]
        def deal(game, decks):
            players = []
            for deck, indices in zip(decks, perm, strict=True):
                cards = [dict(cardId=deck[i]) for i in indices]
                players.append(dict(hand=cards[:4], cycle=cards[4:]))
            game.state = dict(players=players)

        game = NativeGame(20261229, 'royal-giant', 1, (None, None))
        with patch.object(NativeGame, '_start', deal):
            self.assertEqual(game.reset(perm), perm)
            for owner, player in enumerate(game.state['players']):
                side = owner ^ 1
                self.assertEqual([c['cardId'] for c in player['hand']+player['cycle']],
                                 [game.decks[side][i] for i in perm[side]])

    def test_only_matching_separate_instance_and_owned_resources(self):
        with patch.object(mumu, 'manager', return_value=dict(index='0', name='other', created_timestamp=1)) as manager:
            with self.assertRaisesRegex(ValueError, '专用'), mumu.offline('0'):
                self.fail('unexpected device access')
            manager.assert_called_once_with('info', '-v', '0')
        ready = dict(created_timestamp=1, is_process_started=True, is_android_started=True,
                     adb_host_ip='127.0.0.1', adb_port=16384)
        stopped = dict(created_timestamp=1, is_process_started=False, is_android_started=False)
        @contextmanager
        def failing(serial):
            raise RuntimeError('offline failed')
            yield
        for owned in (False, True):
            with self.subTest(owned=owned), patch.object(mumu, 'connect', failing), \
                    patch.object(mumu, 'player', side_effect=[stopped, ready, ready, ready] if owned else [ready]), \
                    patch.object(mumu, 'manager') as manager, patch.object(mumu.time, 'sleep'), \
                    patch.object(mumu, 'adb', side_effect=['127.0.0.1:16384\tdevice', '1'] * 2) as adb:
                with self.assertRaisesRegex(RuntimeError, 'offline failed'), mumu.offline('0'):
                    self.fail('unexpected engine')
                self.assertEqual([call.args[1] for call in adb.call_args_list],
                                 ['devices', 'shell'] * 2 if owned else ['devices'])
                self.assertEqual([c.args[-1] for c in manager.call_args_list],
                                 ['launch', 'shutdown'] if owned else [])

    def test_launcher_can_stay_available_after_a_long_idle_period(self):
        launcher = Path(__file__).with_name('速猪原生对战.cmd').read_text(encoding='utf-8')
        args = next(line.split('tools.hog_lab.serve ', 1)[1].split()
                    for line in launcher.splitlines() if ' -m tools.hog_lab.serve ' in line)
        self.assertEqual(args[args.index('--port')+1], '8775')
        self.assertEqual(args[args.index('--idle-minutes')+1], '0')
        for minutes, hours, requests in [(None, 25, 1), ('240', 7, 0), ('1440', 7, 1), ('1440', 25, 0)]:
            with self.subTest(minutes=minutes, hours=hours), patch.object(serve, 'urlopen', side_effect=OSError), \
                    patch.object(serve, 'start') as start, patch.object(serve.time, 'monotonic', return_value=hours*3600):
                server = start.return_value
                server.last = 0
                server.server_port = 8775
                server.handle_request.side_effect = KeyboardInterrupt
                override = ['--idle-minutes', minutes] if minutes else []
                serve.main([*args, '--no-browser', *override])
                start.assert_called_once_with(8775, native_mumu='0', render_mumu='2')
                self.assertEqual(server.handle_request.call_count, requests)
                server.__exit__.assert_called_once()

    def test_listener_survives_transient_windows_buffer_pressure_only(self):
        args = ['--matches', '--no-browser', '--idle-minutes', '0', '--port', '8775',
                '--native-mumu', '0', '--render-mumu', '2']
        pressure = OSError('no socket buffers')
        pressure.winerror = 10055
        for failures, expected in [
                ([pressure, pressure, None, pressure, KeyboardInterrupt], [.5, 1, .5]),
                ([pressure] * 6, [.5, 1, 2, 4, 4]),
                ([OSError('other listener error')], [])]:
            with self.subTest(count=len(failures)), patch.object(serve, 'urlopen', side_effect=OSError), \
                    patch.object(serve, 'start') as start, patch.object(serve.time, 'sleep') as sleep:
                server = start.return_value
                server.server_port = 8775
                server.handle_request.side_effect = failures
                if failures[-1] is KeyboardInterrupt:
                    serve.main(args)
                else:
                    with self.assertRaises(OSError) as raised:
                        serve.main(args)
                    self.assertIs(raised.exception, failures[-1])
                self.assertEqual([item.args[0] for item in sleep.call_args_list], expected)
                self.assertEqual(server.handle_request.call_count, len(failures))
                start.assert_called_once()
                server.renderer.handle.assert_not_called()
                server.__exit__.assert_called_once()

    def test_launcher_checks_engine_and_instance_before_reuse(self):
        for opts, expected in [([], b'hog26-duels-2-None'), (['--native-mumu', '0'], b'hog26-duels-2-0')]:
            with patch.object(serve, 'urlopen') as opened, patch.object(serve, 'start') as start:
                opened.return_value.__enter__.return_value.read.return_value = expected
                serve.main(['--matches', '--no-browser', '--port', '8774', *opts])
                opened.assert_called_once_with('http://127.0.0.1:8774/duel-pulse', timeout=1)
                start.assert_not_called()

    def test_reuse_launcher_needs_neither_simulator_nor_training_modules(self):
        import subprocess
        import sys
        # A clean interpreter catches eager imports that this test module itself uses.
        script = """
import sys
from unittest.mock import patch
from tools.hog_lab import serve
with patch.object(serve, 'urlopen') as probe, patch.object(serve, 'start') as start:
    probe.return_value.__enter__.return_value.read.return_value = serve.duel_version('0', '2')
    for page in (['--matches'], ['--match', 'full-native-16-royal-giant-20261229']):
        serve.main([*page, '--no-browser', '--port', '8775', '--native-mumu', '0', '--render-mumu', '2'])
    start.assert_not_called()
assert not set(sys.modules).intersection({'tools.hog_lab.engine', 'hog_engine.specialist', 'numpy'})
"""
        probe = subprocess.run([sys.executable, '-B', '-X', 'utf8', '-c', script],
                               cwd=Path(__file__).resolve().parent, capture_output=True, timeout=30)
        self.assertEqual(probe.returncode, 0, probe.stderr.decode('utf-8', 'replace'))

    def test_level16_launcher_leaves_an_existing_v4_player_running(self):
        args = ['--matches', '--port', '8775', '--native-mumu', '0', '--render-mumu', '2']
        old = b'hog26-duels-4-0-render-2'
        new = serve.duel_version('0', '2')
        v5 = b'hog26-duels-5-0-render-2'
        for replies, port, reuse in [([new], 8775, True), ([old, new], 8776, True),
                                     ([old, v5, new], 8777, True), ([old, v5, OSError()], 8777, False),
                                     ([old, OSError()], 8776, False)]:
            with self.subTest(replies=replies), patch.object(serve, 'urlopen') as opened, \
                    patch.object(serve, 'start') as start, patch.object(serve.webbrowser, 'open') as show:
                opened.return_value.__enter__.return_value.read.side_effect = replies
                server = start.return_value
                server.server_port = port
                server.handle_request.side_effect = KeyboardInterrupt
                serve.main([*args, '--idle-minutes', '0'])
                self.assertEqual([c.args[0] for c in opened.call_args_list],
                                 [f'http://127.0.0.1:{p}/duel-pulse' for p in range(8775, port + 1)])
                show.assert_called_once_with(f'http://127.0.0.1:{port}/matches')
                if reuse:
                    start.assert_not_called()
                else:
                    start.assert_called_once_with(port, native_mumu='0', render_mumu='2')


if __name__ == '__main__':
    unittest.main()
