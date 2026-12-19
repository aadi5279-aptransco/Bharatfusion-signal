"""The frozen gap-up ranking and everything that is known about how well it works.

Chosen on 13 December 2026 from seven methods using October 2024 to November 2025 only, then
tested once on December 2025 to 12 November 2026. None of the seven made money after costs, so
this ranks a watchlist. Do not retune it on the test period; a new idea needs new, unseen days.
"""
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from insights import gap_study as study

VERSION='gap-watch-1'
MODEL='a56dfd0b66c8503499ffb123318d5fc2b2c506803836a3087813ea1fb206bde0'
DESCRIPTION=('At 2:50 PM every liquid NSE share is compared on 24 measurements, such as today’s opening gap, its usual daily movement, volume, day change and trend. '
             'The ten most likely to open 2% or more higher tomorrow are listed. Shares at their upper circuit are left out, because nobody is selling them.')
TESTED=dict(
    summary=('Watchlist only, not a trading strategy. On 234 days it had never seen (December 2025 to November 2026), 16 of every 100 listed shares opened 2% or more higher, against 4 of 100 for all liquid shares. '
             'But 9 of 100 opened 2% or more lower. Buying at 3 PM and selling at the next open lost 0.05% a trade on average after costs.'),
    rows=[dict(name='This list, unseen days',days=234,gap_2_pct=16.0,gap_down_2_pct=9.1,net_pct=-0.05,low_pct=-0.18,high_pct=0.09),
          dict(name='The five biggest gainers at 2:50 PM',days=234,gap_2_pct=15.5,gap_down_2_pct=11.1,net_pct=-0.08,low_pct=-0.23,high_pct=0.07),
          dict(name='Any five liquid shares',days=234,gap_2_pct=3.9,gap_down_2_pct=2.4,net_pct=-0.24,low_pct=-0.34,high_pct=-0.13),
          dict(name='This list, last month replayed',days=20,gap_2_pct=8.5,gap_down_2_pct=8.5,net_pct=-0.34,low_pct=-0.44,high_pct=-0.23)])
FINDINGS_PERIOD='13 November to 11 December 2026'
FINDINGS=[
    'Most of them did not open with a big gap. The typical top-ten gainer rose 8.6% on the day but opened only 0.3% higher. 28% opened 1% or more higher, and 14% opened 2% or more higher. Most of the rise came after 9:15 AM.',
    'At 2:50 PM the day before, most looked ordinary. 51% were down on the day, and only 15% were up 3% or more.',
    'Two signs were more common than usual. Volume of three times a full average day: 11% of the gainers, against 3% of all shares. Large daily swings of 4% or more: 65%, against 36%.',
    'Even the best sign is weak. A share with three times its usual volume had a 4.4% chance of reaching the next day’s top ten, against 1.1% for any share.',
    'Closing near the day’s high did not help: 24% of the gainers were within 1% of it, against 32% of all shares.',
    'These signs also held in October to November 2025 and January to October 2026, so they are not an accident of one month.',
    'Of all shares that did open 2% or more higher, 46% had shown nothing unusual at 2:50 PM. No chart rule could have found those. Only 40% of the gap-ups closed above their opening price.',
    'Replayed over this month, the list contained 10 of the 200 top gainers.']


@lru_cache(maxsize=1)
def model():
    return study.load_model(Path(__file__).with_name('gap_model.txt'),MODEL)


def score(f):
    """Higher means more likely to open 2% or more higher, judged against the other shares in `f` on the same day."""
    return pd.Series(model().predict(study.ranks(f)),index=f.index)


def reasons(x):
    """Plain facts about the share that the study found to matter, strongest first. They are not a forecast."""
    out=[]
    if abs(x.gap_today)>=.01: out.append(f"Opened {abs(100*x.gap_today):.1f}% {'higher' if x.gap_today>0 else 'lower'} today")
    if abs(x.chg)>=.03: out.append(f"{'Up' if x.chg>0 else 'Down'} {abs(100*x.chg):.1f}% today")
    if x.rvol>=np.log(1.5): out.append(f'{np.exp(x.rvol):.1f}× a full day’s usual volume')
    if x.atr_pct>=.04: out.append(f'Usually moves {100*x.atr_pct:.1f}% in a day')
    if abs(x.ret5)>=.08: out.append(f"{'Up' if x.ret5>0 else 'Down'} {abs(100*x.ret5):.0f}% in five days")
    if x.off_20h>0: out.append('Above its 20-day high')
    return out[:3] or ['No single sign stands out; it ranks on the combination']