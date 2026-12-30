"""One stop rule for every option card on Index Options and F&O Stocks (the user, 30 December 2026: entry, targets and stop always as
option prices, and always the smallest stop).

The stop is never further than 15% of the premium; the setup's own targets stay. Smaller is not better: stop_study.py replays the
expiry tool's past NIFTY setups after all costs (earlier period / later year read once), on the repaired option candles:

    stop            the setup's own    30%            20%            15%            10%            8%
    average trade   -0.8 / -2.0%       -0.9 / -1.2%   -0.5 / -0.6%   -0.1 / -0.8%   -0.7 / -2.1%   -0.7 / -2.9%

15% was the best of the earlier period. Under 10% the option's ordinary swings take the trade out before it can work. The same
morning a first run had favoured 8%: that was an error in the candles (strike_oi_study.repair), found and corrected the same day.
"""
from __future__ import annotations

from insights.technical.option_math import MIN_TICK

CAP = .15
TEXT = ('Smallest stop that still works: never more than 15% of the option price. On past NIFTY option trades it did better than the wider chart stop '
        '(about -0.1% against -0.8% a trade to Nov 2025, -0.8% against -2.0% in the year after). Tighter stops of 8 to 10% did worse: ordinary '
        'swings hit them. About 6 in 10 trades still reach the stop.')


def tick(x):
    return max(MIN_TICK, round(round(x/MIN_TICK)*MIN_TICK, 2))


def small(lv, delta=None):
    """The levels with the stop at most CAP of the premium away. A stop that is already closer stays, and so do the targets. The
    setup's own stop is kept as chart_stop."""
    if not lv or not lv.get('entry') or lv.get('stop') is None:
        return lv
    e, lot = lv['entry'], lv.get('lot') or 1
    stop = tick(max(lv['stop'], e*(1-CAP)))
    risk = round(e-stop, 2)
    if risk <= 0:
        return lv
    targets = lv['targets']
    cost = lv.get('cost_per_lot') or 0.
    lost = risk*lot+cost
    out = dict(lv, stop=stop, chart_stop=lv['stop'], stop_pct=round(100*risk/e, 1), risk_per_lot=round(lost, 0),
               reward_per_lot=[round((t-e)*lot-cost, 0) for t in targets], rr=[round((t-e)/risk, 2) for t in targets],
               rr_net=[round(((t-e)*lot-cost)/lost, 2) for t in targets])
    if 'risk_per_unit' in lv:
        out['risk_per_unit'] = risk
    if delta:
        out['index_points'] = round(risk/abs(delta), 1)
    return out
