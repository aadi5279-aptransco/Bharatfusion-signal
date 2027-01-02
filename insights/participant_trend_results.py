"""Measured result of the participant trend (participant_trend_study.py, run once on 15 December 2026).

NSE participant open interest reports of 733 sessions, 18 December 2023 to 11 December 2026; NIFTY closes from stored
one-minute candles. Four readings were compared on EARLIER (to 30 November 2025) for the expiry view; the FII and Pro
action count (R4) did best there and was then read once on LATER (December 2025 to December 2026).

Expiry view: running total from the start of the expiry window to a day, against the NIFTY move from that day's close
to the expiry close, counted in the trend's direction (points of per cent), with the 95% range.
  EARLIER R4: 255 days with a trend, +0.195 (0.043 to 0.348), right 59%.   (R3 +0.173, R1 +0.062, R2 +0.020)
  LATER   R4: 154 days with a trend, -0.122 (-0.334 to 0.090), right 47%.
Day view, next day's NIFTY move: EARLIER +0.067 (-0.016 to 0.150), right 50%; LATER +0.007, right 52%.
"""

# How often a group's actions together (participant_trend.impact without the MIXED band) pointed the way NIFTY moved, per cent of days: 484 days to
# November 2025 and 255 after, measured on 1 January 2027.
#            the same day   the next day
IMPACT = dict(FII=((76, 79), (51, 51)), DII=((40, 43), (51, 50)), PRO=((73, 71), (50, 48)), CLIENT=((22, 24), (51, 49)))
IMPACT_TEXT = ('The arrows show what each trade needs: bought futures, bought calls and sold puts gain when NIFTY rises (up), the opposite gains when it falls (down). "Together" adds them up, '
               'an option counted as half a future. On 739 past days FII pointed the way NIFTY moved that same day on 76 to 79% of days, Pro on 71 to 73%, DII on 40 to 43% and Retail on only 22 to 24%. '
               'For the next day all four were right about half the time, so the arrows explain the day that is over and do not forecast the next one.')

NUMBERS = dict(EARLIER=dict(n=255, mean=.195, low=.043, high=.348, right=59), LATER=dict(n=154, mean=-.122, low=-.334, high=.090, right=47),
               DAY_EARLIER=dict(n=328, mean=.067, right=50), DAY_LATER=dict(n=197, mean=.007, right=52))

RESULT = dict(warning=True, numbers=NUMBERS, impact=IMPACT_TEXT, text=(
    'Tested on 733 NSE reports (Dec 2023 – Dec 2026). From Dec 2023 to Nov 2025 the expiry trend pointed the right way for '
    'NIFTY to expiry 59% of the time (+0.20% on average); from Dec 2025 to Dec 2026 only 47% (−0.12%). The next-day reading '
    'was a coin toss in both periods. Read it as a picture of how FII, Pro and Retail are positioned, not as a forecast.'))
