"""Before-the-breakout lists on made-up daily prices."""
from datetime import datetime
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from insights.config import IST
from insights.smart_money import breakout_study as B, engine as G, panel as P, view
from insights.tests.test_smart_money import made_up


def frame(n=120):
    """Share A: a run-up, then a tight, quiet base 2% under its high. Share B: the same, but it broke out today."""
    days = pd.date_range('2026-06-01', periods=n, freq='B').strftime('%Y-%m-%d')
    up = np.linspace(100, 150, n-30)
    base = 147+np.sin(np.arange(30))*.4
    a = np.r_[up, base]
    b = a.copy()
    b[-1] = 155.
    c = pd.DataFrame(dict(A=a, B=b), index=days)
    wide = np.r_[np.full(n-30, 3.), np.full(30, .6)]
    h = c+pd.DataFrame(dict(A=wide, B=wide), index=days)/2
    h.iloc[n-31] = 150.5                                  # The resistance, 30 sessions ago.
    lo = c-pd.DataFrame(dict(A=wide, B=wide), index=days)/2
    v = pd.DataFrame(dict(A=np.r_[np.full(n-30, 1e6), np.full(30, 5e5)], B=np.r_[np.full(n-30, 1e6), np.full(30, 5e5)]), index=days)
    x = dict(c=c, h=h, l=lo, v=v, sma50=c.rolling(50, min_periods=1).mean()*.97, liquid=c > 0)
    full = lambda value: pd.DataFrame(value, index=days, columns=c.columns)
    return dict(x=x, rs=full(85.), stage=full(2), price_checks=full(7), acc=dict(updown=full(1.5)))


class SetupTests(unittest.TestCase):
    def test_a_tight_quiet_base_under_resistance_is_found_before_the_breakout(self):
        on, pivot = B.setups(frame(), 'swing', .75, True)
        today = on.iloc[-1]
        self.assertTrue(today['A'])
        self.assertFalse(today['B'])                      # Already broke out: too late for this list.
        close = frame()['x']['c']['A'].iloc[-1]
        self.assertTrue(.96*pivot['A'].iloc[-1] <= close < pivot['A'].iloc[-1])     # Within 4% under the 40-session high.

    def test_the_accumulation_filter_and_the_trend_are_required(self):
        t = frame()
        t['acc']['updown'].loc[:, 'A'] = .8
        self.assertFalse(B.setups(t, 'swing', .75, True)[0].iloc[-1]['A'])
        self.assertTrue(B.setups(t, 'swing', .75, False)[0].iloc[-1]['A'])
        t = frame()
        t['stage'].loc[:, 'A'] = 3
        self.assertFalse(B.setups(t, 'swing', .75, False)[0].iloc[-1]['A'])


class TabTests(unittest.TestCase):
    def test_the_evening_build_adds_both_lists_and_the_tabs_show_them_with_their_results(self):
        with tempfile.TemporaryDirectory() as root:
            home = G.folder(root)
            made_up().save(home/'panel.npz')

            def nothing(day):
                raise P.SourceError('not published')
            daily = G.build(root, datetime(2026, 12, 14, 19, tzinfo=IST), log=lambda m: None, fetch=nothing, pause=0, with_model=False)
        self.assertIn('prebreak', daily['lists'])
        self.assertIn('prebase', daily['lists'])
        daily['lists']['prebase'] = [dict(symbol='ABC', rs=80, setup=dict(state='In the base', pivot=110., stop=98.))]
        swing = {x['key']: x for x in view.tab(daily, 'swing')['lists']}
        self.assertIn('Bought in the base', swing['prebreak']['tested'])
        self.assertFalse(swing['prebreak']['lost'])
        positional = {x['key']: x for x in view.tab(daily, 'positional')['lists']}
        self.assertTrue(positional['prebase']['lost'])
        self.assertIn('lost money as a trade', ' '.join(positional['prebase']['rows'][0]['weak']))


if __name__ == '__main__':
    unittest.main()
