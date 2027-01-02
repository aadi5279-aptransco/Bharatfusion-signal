"""What the Technical Analysis tab's plans did on past data (insights/technical/study.py, run 16 Dec 2026).

Universe: NSE shares trading at least Rs 20 crore a day and priced at least Rs 50, a decision every 5th session from daily
candles (weeks and months built from them), one trade at a time per share and style, a third booked at each of T1, T2 and
T3, the stop moved to entry after T1 and to T1 after T2, 0.5% round-trip cost. 84 versions (entry as a limit order in the
zone or after a confirming close, stop 1x/2x/3x beyond the zone, market-direction and zone-type filters) were compared on
EARLIER; every one lost money after costs. The least-losing version for each style was then read once on LATER, next to
the plans as built. The chosen swing version did worse than the plans as built on LATER, so the plans were left unchanged.

Not a strategy: both styles are marked watch-only. The levels are shown as research, never as signals to follow blindly.
"""

STUDY = dict(
    swing=dict(
        EARLIER=dict(span='Jul 2024 - Nov 2025', trades=11303, won=35, mean=-0.84, r=-0.36, low=-0.90, high=-0.78, days=3.6),
        LATER=dict(span='Dec 2025 - Dec 2026', trades=11456, won=39, mean=-0.51, r=-0.27, low=-0.57, high=-0.44, days=3.5),
        chosen=dict(name='pullback zones, entry after a confirming close', EARLIER=-0.72, LATER=-0.72)),
    positional=dict(
        EARLIER=dict(span='Jul 2024 - Nov 2025', trades=4733, won=42, mean=-0.70, r=-0.09, low=-0.90, high=-0.51, days=15.3),
        LATER=dict(span='Dec 2025 - Dec 2026', trades=4642, won=43, mean=-0.07, r=-0.08, low=-0.26, high=0.12, days=13.1),
        chosen=dict(name='pullback zones, limit order in the zone', EARLIER=-0.68, LATER=-0.04)),
)


def _label(style):
    e, l_ = STUDY[style]['EARLIER'], STUDY[style]['LATER']
    return (f"WATCH-ONLY. Lost money after costs: {e['span']} {e['mean']:+.2f}% a trade ({e['trades']:,} trades, {e['won']}% won); "
            f"{l_['span']} {l_['mean']:+.2f}% a trade ({l_['trades']:,} trades, {l_['won']}% won, 95% range {l_['low']:+.2f} to {l_['high']:+.2f}%). "
            "Use the levels as research, not as a signal.")


TESTED = dict(
    swing=dict(label=_label('swing'), tested=True, profitable=False, watch_only=True, study=STUDY['swing']),
    positional=dict(label=_label('positional'), tested=True, profitable=False, watch_only=True, study=STUDY['positional']),
    intraday=dict(label='Not back-tested: the saved minute candles cover too few shares and days for a fair test. Treat as watch-only.',
                  tested=False, profitable=False, watch_only=True),
)
