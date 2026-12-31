"""Tests for the host client. These never launch or contact a game."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import setup_daybreak as setup


class ClientTests(unittest.TestCase):
    def test_rejects_changed_file_before_import(self):
        with TemporaryDirectory() as tmp, patch.object(setup, "LIB", Path(tmp)):
            package = Path(tmp) / setup.PACKAGE
            package.mkdir()
            path = package / "__init__.py"
            path.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                setup.prepare()
            self.assertEqual(path.read_bytes(), b"changed")

    def test_status_checks_content_and_always_closes_without_reset(self):
        for reply in ({}, {"ok": False, "contentReady": True}, {"contentReady": False}):
            client = Mock()
            engine = client.Engine.return_value
            engine.request.return_value = reply
            with self.assertRaises(RuntimeError):
                setup.status(client, 26789)
            engine.request.assert_called_once_with("status")
            engine.reset.assert_not_called()
            engine.close.assert_called_once_with()
        engine.request.return_value = {"contentReady": True, "mode": "resident-headless"}
        self.assertEqual(setup.status(client, 26789), "resident-headless")

    @unittest.skipUnless(all((setup.LIB / setup.PACKAGE / f).is_file() for f in setup.FILES),
                         "Run python setup_daybreak.py first")
    def test_pinned_client_step_with_synthetic_messages(self):
        client = setup.prepare()
        engine = client.Engine()
        players = [dict(owner=i, elixir=50000, hand=[[0, 26000000, 3, 0]], cycle=[])
                   for i in (0, 1)]
        initial = dict(generation=7, tick=90, finalized=False, result=None, crowns=[0, 0],
                       players=players, entities=[], plays=[], next=0)
        after = dict(initial, tick=110, plays=[[0, 91, 0, 26000000, 3]], next=1)
        with patch.object(engine, "request", side_effect=[{}, {}, initial, after]) as request:
            self.assertEqual(engine.reset(seed=41).tick, 90)
            t = engine.step([client.Play(0, 0, 3500, 13000)], ticks=20)
            self.assertEqual((t.advanced, t.executed), (20, (True,)))
            self.assertEqual(request.call_args.args[0], "minimal-transition 7 0 20 1 0 0 3500 13000")
            view = client.Observer(1).observe(t.state)
            self.assertEqual(view.opponent_revealed, (26000000,))
            self.assertEqual(view.elixir, 5.)


if __name__ == "__main__":
    unittest.main()
