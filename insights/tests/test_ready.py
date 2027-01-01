"""Every list is made ready in the background (insights/ready.py), and the index tools keep their last reading. No Dhan calls."""
import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from flask import Flask, jsonify, request

from insights import ready as RD
from insights.config import IST
from insights.data_layer import transport as T
from insights.technical import strike_oi as SO

NOW = datetime(2026, 12, 16, 11, 0, tzinfo=IST)


class Clock:
    now = 1000.

    def __call__(self):
        return self.now


class ReadyTest(unittest.TestCase):
    def setUp(self):
        self.app, self.clock, self.open, self.asked, self.say = Flask('made-up'), Clock(), True, [], {}

        @self.app.get('/list/<name>')
        def made(name):
            self.asked.append((name, request.headers.get(RD.MARK)))
            return self.say.get(name) or jsonify(name=name, turn=len(self.asked))
        self.r = RD.Ready(self.app, lambda: self.open, (('/list/a', 60, 300, True), ('/list/b?x=1&symbol=CRUDE+OIL', 180, 900, False)), self.clock)

    def test_it_asks_in_order_and_again_when_due(self):
        self.assertEqual([self.r.step() for _ in range(3)], ['/list/a', '/list/b?symbol=CRUDE+OIL&x=1', None])
        self.assertEqual([x[1] for x in self.asked], ['1', '1'])
        self.clock.now += 61
        self.assertEqual([self.r.step() for _ in range(2)], ['/list/a', None])
        self.open = False                                                                    # all markets closed: every five minutes is enough
        self.clock.now += 61
        self.assertEqual(self.r.step(), '/list/a')
        self.clock.now += 200
        self.assertEqual(self.r.step(), '/list/b?symbol=CRUDE+OIL&x=1')
        self.assertIsNone(self.r.step())

    def test_a_page_gets_the_kept_answer_while_it_is_fresh(self):
        self.assertIsNone(self.r.answer('/list/a'))
        self.r.step(), self.r.step()
        self.clock.now += 50
        text, age = self.r.answer('/list/a')
        self.assertEqual((json.loads(text)['name'], age), ('a', 50))
        self.clock.now += 60
        self.assertIsNone(self.r.answer('/list/a'))                                          # the round is late: the page works it out itself
        self.assertIsNone(self.r.answer('/list/b', 'symbol=CRUDE%20OIL&x=1'))                # a chart that is already open wants a new one
        self.assertEqual(json.loads(self.r.answer('/list/b', 'symbol=CRUDE%20OIL&x=1&kept=1')[0])['name'], 'b')
        self.assertIsNone(self.r.answer('/list/other'))

    def test_unfinished_and_failed_answers_are_not_kept_and_come_again_soon(self):
        for bad in (jsonify_(dict(status='WAITING')), ('{"error":"no"}', 503)):
            self.say['a'] = bad
            self.clock.now += 1000
            self.assertEqual(self.r.step(), '/list/a')
            self.assertIsNone(self.r.answer('/list/a'))
            self.r.step()
            self.clock.now += 21
            self.assertEqual(self.r.step(), '/list/a')

    def test_every_address_exists_in_the_app(self):
        from insights.api import create_app
        app = create_app()
        rules = app.url_map.bind('localhost')
        for url, live, rest, _ in RD.JOBS:
            self.assertTrue(rules.test(url.partition('?')[0], 'GET'), url)
            self.assertLessEqual(live, rest)
        ready, seen = app.extensions['ready'], []

        @app.get('/who')
        def who():
            seen.append(T.is_first())
            return 'x'
        ready.kept[RD.M+'own-setups/swing'] = (ready.clock(), b'{"rows":["kept"]}')
        got = app.test_client().get(RD.M+'own-setups/swing')
        self.assertEqual((got.get_json(), got.headers['X-Kept-Seconds']), (dict(rows=['kept']), '0'))
        app.test_client().get('/who')
        app.test_client().get('/who', headers={RD.MARK: '1'})
        self.assertEqual(seen, [True, False])                                                # a click goes before the background at Dhan

    def test_the_app_starts_and_stops_it(self):
        text = (Path(RD.__file__).parent.parent/'run_insights.py').read_text('utf-8')
        self.assertIn('if ready:ready.start()', text)
        self.assertIn('if ready:ready.stop()', text)


def jsonify_(d):
    return json.dumps(d), 200, {'Content-Type': 'application/json'}


class KeptReadings(unittest.TestCase):
    def test_how_old_a_reading_may_be(self):
        at = lambda **k: (NOW-timedelta(**k)).isoformat()
        self.assertEqual(RD.usable(at(seconds=120), 'LIVE', True, NOW, 400), 120)
        self.assertIsNone(RD.usable(at(seconds=500), 'LIVE', True, NOW, 400))
        self.assertEqual(RD.usable(at(hours=2), 'CLOSED', False, NOW, 400), 7200)
        self.assertIsNone(RD.usable(at(hours=2), 'LIVE', False, NOW, 400))                   # read while it traded: not its last word after the close
        self.assertIsNone(RD.usable(at(hours=13), 'CLOSED', False, NOW, 400))
        self.assertIsNone(RD.usable(None, 'LIVE', True, NOW, 400))

    def test_the_strike_reading_of_every_index(self):
        s = SO.StrikeOI(SimpleNamespace(root='.', broker=None), None, lambda item, now: True, clock=lambda: NOW)
        self.assertIsNone(s.kept('NIFTY'))
        s.last = {'NIFTY': dict(built=(NOW-timedelta(seconds=90)).isoformat(), market='LIVE', strike=1), 'CRUDEOIL': dict(built=NOW.isoformat(), market='LIVE', strike=2)}
        self.assertEqual((s.kept('NIFTY')['kept'], s.kept('CRUDEOIL')['strike'], s.kept('NOPE')), (90, 2, None))

    def test_the_round_reads_the_strikes_of_all_and_closed_markets_once(self):
        from insights.expiry.engine import INDICES, ExpiryEngine
        calls = []
        svc = SimpleNamespace(root='.', broker=SimpleNamespace(configured=lambda: True))
        with mock.patch('insights.expiry.engine.Store'):
            e = ExpiryEngine(svc, clock=lambda: NOW)
        e.analyse = lambda name, **k: (calls.append(('read', name)), e.nearest.__setitem__(name, dict(name=name, market='LIVE' if live else 'CLOSED', built=NOW.isoformat())))
        e.agree = lambda name, now=None, ask=False: calls.append(('strike', name, ask))
        e.stock_radar = e.stock_deep = e.reconcile = e.fill_baseline = e.save_closing_baseline = lambda *a, **k: None
        live = True
        with mock.patch('insights.expiry.engine.DA.market_open', side_effect=lambda *a: live):
            e.tick(NOW.replace(minute=2))
            self.assertEqual({c[1:] for c in calls if c[0] == 'strike'}, {(n, True) for n in INDICES+('CRUDEOIL',)})
            e.nearest.clear()                                                                # just started, and the five-minute round comes later
            e._done.clear()
            n = len(calls)
            e.tick(NOW.replace(minute=6))
            self.assertEqual(len(calls)-n, 12)
            e.tick(NOW.replace(minute=6, second=30))
            self.assertEqual(len(calls)-n, 12)
            live, n = False, len(calls)
            evening = NOW.replace(hour=18, minute=0)
            e.tick(evening)
            self.assertEqual(len(calls)-n, 12)                                               # the last session, once
            e.tick(evening+timedelta(minutes=20))
            self.assertEqual(len(calls)-n, 12)


if __name__ == '__main__':
    unittest.main()
