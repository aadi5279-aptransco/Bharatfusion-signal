"""The option writers' view on an index or crude oil chart: call or put buildup, OI support and resistance (0.10.0)."""
import io
import json
import unittest

from engine import overlay
from engine.enrich import _options, option_root
from engine.link import AppLink
from engine.store import Store
from engine.verdict import decide


def body(**k):
    """Like the app's /api/v1/chart-link/options answer (insights/expiry/buildup.guide)."""
    b = dict(available=True, name='NIFTY', buildup='CALL BUILDUP HEAVY', side='BEARISH', agree='the last hour agrees', spot=25200., live=True,
             day=dict(since="yesterday's close", ce_added=1.6e8, pe_added=4.8e7, side='BEARISH', word='CALL BUILDUP HEAVY'), hour=None,
             support=dict(strike=25100., state='BEING CUT'), resistance=dict(strike=25300., state='BEING BUILT'), pin=None,
             where='BETWEEN THE WALLS', action='LOOK FOR PE ONLY', why='Enter only on a trigger.', text=[], expiry='2027-01-05',
             plans=[dict(option='PE', kind='pullback', trigger='Price comes back to 25,300', entry=25300., stop=25338., target=25100., rr=2.6)],
             expiry_day=False, built='2026-12-29T13:16:23+05:30', stale=False, tested=dict(watch_only=True, label='Watch-only. Did not pass.'))
    b.update(k)
    return b


class Link:
    enabled = True

    def __init__(self, answer, err=None):
        self.answer, self.err, self.asked = answer, err, []

    def options(self, symbol):
        self.asked.append(symbol)
        return self.answer, self.err


def ins(kind='index', symbol='NIFTY', **k):
    return dict(status='READ', kind=kind, symbol=symbol, **k)


def reading(price=25200.):
    return dict(size=[900, 500], layout=dict(price_pane=[0, 0, 820, 480]), current_price=dict(status='READ', value=price),
                price_scale=dict(map=dict(kind='linear', a=25440., b=-1.)))           # price = 25440 - y


class RootTests(unittest.TestCase):
    def test_which_charts_have_a_chain(self):
        self.assertEqual(option_root(ins()), 'NIFTY')
        self.assertEqual(option_root(ins('option', 'NIFTY25200CE', underlying='NIFTY')), 'NIFTY')
        self.assertEqual(option_root(ins('commodity_future', 'CRUDEOILM', underlying='CRUDEOILM')), 'CRUDEOIL')
        for x in (ins('equity', 'RELIANCE'), ins('index', 'INDIAVIX'), dict(status='DATA INSUFFICIENT'), None, ins('option', 'X', underlying='RELIANCE')):
            self.assertIsNone(option_root(x))


class OptionsViewTests(unittest.TestCase):
    def test_the_reading_and_its_two_lines(self):
        link, r = Link(body()), reading()
        r['options'] = _options(link, r, dict(instrument=ins()))
        o = r['options']
        self.assertEqual((o['status'], o['buildup'], o['action'], o['watch_only'], o['draw']), ('READ', 'CALL BUILDUP HEAVY', 'LOOK FOR PE ONLY', True, True))
        self.assertEqual(o['tested'], 'Watch-only. Did not pass.')
        shapes = [s for s in overlay.build(r)['shapes'] if s['layer'] == 'oi']
        self.assertEqual([(s['y1'], s['label']) for s in shapes],
                         [(140., 'Call OI resistance 25,300 (being built)'), (340., 'Put OI support 25,100 (being cut)')])
        self.assertIn('CALL BUILDUP HEAVY', overlay.payload(r)['guide'][0])
        self.assertEqual(overlay.payload(r)['writers'], dict(symbol='NIFTY', buildup='CALL BUILDUP HEAVY', side='BEARISH'))
        self.assertEqual(Store.summary(r)['options']['side'], 'BEARISH')

    def test_no_line_where_the_price_is_not_the_index(self):
        for chart, price in ((ins('option', 'NIFTY25200CE', underlying='NIFTY'), 110.), (ins('future', 'NIFTY1!', underlying='NIFTY'), 25210.), (ins(), 25600.)):
            r = reading(price)
            r['options'] = _options(Link(body()), r, dict(instrument=chart))
            self.assertEqual((r['options']['status'], r['options']['draw']), ('READ', False))
            self.assertEqual([s for s in overlay.build(r)['shapes'] if s['layer'] == 'oi'], [])

    def test_a_share_is_never_asked_for(self):
        link = Link(body())
        self.assertIsNone(_options(link, reading(), dict(instrument=ins('equity', 'RELIANCE'))))
        self.assertEqual(link.asked, [])

    def test_no_answer_is_said_and_never_invented(self):
        got = _options(Link(dict(available=False, preparing=True, reason='The option chain is being read.')), reading(), dict(instrument=ins()))
        self.assertEqual((got['status'], got['preparing'], got['reason']), ('DATA INSUFFICIENT', True, 'The option chain is being read.'))
        got = _options(Link(None, 'The app is not reachable.'), reading(), dict(instrument=ins()))
        self.assertEqual((got['status'], got['reason']), ('DATA INSUFFICIENT', 'The app is not reachable.'))
        self.assertIn('cannot be read from a picture', _options(None, reading(), dict(instrument=ins()))['reason'])

    def test_it_never_makes_a_strong_call(self):
        r = dict(reading(), candles=dict(items=[], count=0, pitch_px=8), signals=dict(items=[]))
        r['options'] = _options(Link(body()), r, dict(instrument=ins()))
        self.assertEqual(decide(r, {'rules': []}, '5m', ins())['call'], 'NO TRADE')

    def test_a_chain_still_being_read_is_asked_again_soon(self):
        calls = []

        class Opener:
            def open(self, req, timeout=None):
                calls.append(req.full_url)
                return io.BytesIO(json.dumps(dict(available=False, preparing=True)).encode())
        link = AppLink(url='http://127.0.0.1:8765', opener=Opener())
        link.options('NIFTY'); link.options('NIFTY')
        self.assertEqual(calls, ['http://127.0.0.1:8765/api/v1/chart-link/options/NIFTY?'])


if __name__ == '__main__':
    unittest.main()
