"""Round-trip the match library without any video, browser, or model weights."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

from hog_engine.defense import waves as w
from tools.hog_lab import matches as m, serve


class SavedMatches(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wave = w.Wave(2026134006, (4,0,2,1,5,3,6,7), 10000,
                          ((0,'hog-rider','base',1,17),))
        cls.raw = m.from_wave(cls.wave, '左桥卡位', {
            'guard': ('准时', ((21,4,3,10),(22,2,3,10))),
            'late': ('晚两刻', ((23,4,3,10),(24,2,3,10))),
        })
        cls.record = m.certify(cls.raw)

    def test_compact_file_is_portable(self):
        raw = m.compact(self.record)
        self.assertLess(len(raw), 2048)
        self.assertNotIn(b'frames', raw)
        self.assertNotIn(b'assets', raw)
        self.assertNotIn('pair', self.raw['routes'][0])
        for seat in (0,1):
            info = m.replay(None, {'match':json.loads(raw), 'seat':seat})
            self.assertEqual(info['clear'], 167)
            self.assertEqual(info['actual'][::2], [0,3])
            self.assertEqual(info['frames'][0]['hand'], [4,0,2,1])
            self.assertEqual(info['frames'][0]['draw'], 5)
            self.assertEqual([e['t'] for e in info['events']], [0,21,22])
            self.assertIn(None, info['frames'][23]['hand'])
            self.assertNotIn(None, info['frames'][43]['hand'])
            self.assertFalse(any(i<3 for _,i,_ in info['hits']))

    def test_precise_hit_and_concurrent_requests(self):
        requests = [{'match':self.record,'seat':s,'route':route}
                    for s in (0,1) for route in ('guard','late')]
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda req:m.replay(None,req),requests))
        self.assertEqual([r['actual'][0] for r in results], [0,507,0,507])
        for run in results[1::2]:
            self.assertEqual(run['frames'][155]['hp'][1],4858)
            self.assertEqual(run['frames'][156]['hp'][1],4351)
            self.assertEqual(run['hits'][0],[156,1,507])

    def test_bad_record_is_isolated_and_reload_needs_no_restart(self):
        with TemporaryDirectory() as temp, patch.object(m,'LIBRARY',Path(temp)):
            self.assertFalse(m.catalog(None,{})['items'])
            file=m.save('round-1',self.record)
            self.assertEqual(file,m.save('round-1',self.record))
            (Path(temp)/'bad.json').write_text('{',encoding='utf8')
            catalog=m.catalog(None,{})
            self.assertEqual([r['id'] for r in catalog['items']],['round-1'])
            self.assertEqual(len(catalog['errors']),1)
            self.assertEqual(m.replay(None,dict(id='round-1'))['actual'][0],0)
            with self.assertRaises(ValueError):
                m.save('round-1',dict(self.record,title='冲突'))
            self.assertEqual(json.loads(file.read_bytes()),self.record)
            for entry in ('../round-1','bad','none','.',1):
                with self.assertRaises(ValueError):
                    m.replay(None,dict(id=entry))

    def test_library_caches_labels_but_rechecks_replaced_and_opened_files(self):
        with TemporaryDirectory() as temp, patch.object(m, 'LIBRARY', Path(temp)):
            file = m.save('example', self.record)
            with patch.object(m, 'read', wraps=m.read) as read:
                first = m.catalog(None, {})
                self.assertEqual(m.catalog(None, {}), first)
                self.assertEqual(read.call_count, 1)
                m.replay(None, dict(id='example'))
                self.assertEqual(read.call_count, 2)
                file.write_text('{', encoding='utf8')
                self.assertEqual(len(m.catalog(None, {})['errors']), 1)
                file.write_bytes(m.compact(dict(self.record, title='同局新标题')))
                self.assertEqual(m.catalog(None, {})['items'][0]['title'], '同局新标题')
                file.unlink()
                self.assertEqual(m.catalog(None, {}), dict(items=[], errors=[]))

    def test_no_silent_fallback_on_wrong_data(self):
        for change in ({'engine':'wrong'}, {'table':'wrong'}, {'frames':[]}, {'mana':[True,10000]},
                       {'seed':-1}, {'routes':[]}, {'decks':[[],[]]}, {'level':15}):
            with self.subTest(change=change),self.assertRaises(ValueError):
                m.replay(None,{'match':dict(self.record,**change)})
        for fields in ({'route':'typo'},{'seat':True},{'seat':-1},{'id':'other'}):
            with self.assertRaises(ValueError):
                m.replay(None,dict(match=self.record,**fields))
        for col in (0,1,2,3):
            changed=deepcopy(self.record)
            changed['routes'][0]['pair'][0][col]+=1
            with self.assertRaisesRegex(ValueError,'存档不符'):
                m.replay(None,{'match':changed})

    def test_no_illegal_taps_or_changed_deck(self):
        for bad in ([21,'ice-golem',3,10],[22,'ice-golem',3,33],[22,'fireball',3,10]):
            data=deepcopy(self.raw)
            data['routes'][0]['moves'][1]=bad
            with self.assertRaises(ValueError):
                m.certify(data)
        data=deepcopy(self.raw)
        data['decks'][0][0]=['giant','base',0]
        with self.assertRaisesRegex(ValueError,'固定'):
            m.certify(data)

    def test_other_cards_and_multiple_enemy_taps(self):
        wave=self.wave._replace(red=((0,'knight','base',3,17),(35,'graveyard','base',3,6)))
        data=m.from_wave(wave,'墓园',{'wait':('不出牌',())})
        record=m.certify(data)
        run=m.replay(None,dict(match=record,seat=1))
        self.assertEqual([e['key'] for e in run['events']],['knight','graveyard'])
        self.assertGreater(run['clear'],35)
        self.assertEqual(run['actual'][2],0)

    def test_match_launcher_reuses_only_a_compatible_service(self):
        with patch.object(serve,'urlopen') as opened, patch.object(serve,'start') as start, \
                patch.object(serve.webbrowser,'open') as browser:
            opened.return_value.__enter__.return_value.read.return_value=b'hog26-matches-1'
            serve.main(['--match','round-1','--port','8773'])
            start.assert_not_called()
            browser.assert_called_once_with('http://127.0.0.1:8773/matches?id=round-1&play=1')


if __name__=='__main__':
    unittest.main()
