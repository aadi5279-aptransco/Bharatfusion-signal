"""Measured results of the smart money lists, setups, ranking model and intraday rule. Written by the studies on
15 December 2026 from daily candles of 2,443 NSE shares (June 2023 to 11 December 2026) and one-minute candles of 60 shares.

EARLIER: signals from 1 July 2024 (1 January 2024 for intraday) to 30 November 2025, where choices were made.
LATER: 1 December 2025 to 11 December 2026, read once with everything fixed.
Lists: first appearance, bought at the next close, against the average liquid share, after 0.5% costs, in per cent.
d20 and d60 are 20 and 60 sessions; market_up keeps only days when the average liquid share was above its 50-day average.
Trades: the setup's own stop and trailing exit, after 0.5% costs. Model: walk-forward, its top 20 against the top 20 by
RS rating, held 20 sessions. Intraday: per trade after 0.1% costs. Ranges are 95%.
Today's NSE list only: delisted companies are missing, which flatters every result a little.
"""

PERIODS = dict(EARLIER='Jul 2024 – Nov 2025', LATER='Dec 2025 – Dec 2026')
INTRADAY_PERIODS = dict(EARLIER='Jan 2024 – Nov 2025', LATER='Dec 2025 – Dec 2026')

LISTS = {'accumulation': {'EARLIER': {'d20': {'n': 2016, 'mean': -0.68, 'low': -1.32, 'high': -0.03, 'won': 44},
                              'd60': {'n': 2016, 'mean': -0.79, 'low': -1.76, 'high': 0.17, 'won': 43},
                              'market_up': {'n': 1448, 'mean': -0.2, 'low': -1.46, 'high': 1.06, 'won': 43}},
                  'LATER': {'d20': {'n': 1306, 'mean': 0.01, 'low': -0.8, 'high': 0.81, 'won': 45},
                            'd60': {'n': 1049, 'mean': 1.86, 'low': 0.48, 'high': 3.25, 'won': 47},
                            'market_up': {'n': 782, 'mean': 2.49, 'low': 0.84, 'high': 4.14, 'won': 48}}},
 'darvas': {'EARLIER': {'d20': {'n': 1984, 'mean': -0.15, 'low': -0.76, 'high': 0.46, 'won': 46},
                        'd60': {'n': 1984, 'mean': 0.42, 'low': -0.66, 'high': 1.5, 'won': 46},
                        'market_up': {'n': 1431, 'mean': 0.55, 'low': -0.62, 'high': 1.71, 'won': 45}},
            'LATER': {'d20': {'n': 1467, 'mean': -0.02, 'low': -0.78, 'high': 0.73, 'won': 45},
                      'd60': {'n': 1232, 'mean': 1.64, 'low': 0.36, 'high': 2.92, 'won': 47},
                      'market_up': {'n': 950, 'mean': 2.12, 'low': 0.78, 'high': 3.47, 'won': 47}}},
 'ema10': {'EARLIER': {'d20': {'n': 677, 'mean': -0.23, 'low': -1.21, 'high': 0.75, 'won': 44},
                       'd60': {'n': 677, 'mean': 0.38, 'low': -0.92, 'high': 1.68, 'won': 44},
                       'market_up': {'n': 573, 'mean': 0.52, 'low': -0.88, 'high': 1.92, 'won': 45}},
           'LATER': {'d20': {'n': 427, 'mean': -0.43, 'low': -1.82, 'high': 0.96, 'won': 39},
                     'd60': {'n': 394, 'mean': 1.53, 'low': -0.4, 'high': 3.45, 'won': 44},
                     'market_up': {'n': 341, 'mean': 1.87, 'low': -0.09, 'high': 3.83, 'won': 45}}},
 'leaders': {'EARLIER': {'d20': {'n': 1738, 'mean': -0.16, 'low': -0.84, 'high': 0.51, 'won': 45},
                         'd60': {'n': 1738, 'mean': 0.27, 'low': -0.99, 'high': 1.54, 'won': 43},
                         'market_up': {'n': 1034, 'mean': 1.11, 'low': -0.73, 'high': 2.96, 'won': 43}},
             'LATER': {'d20': {'n': 1170, 'mean': 0.45, 'low': -0.3, 'high': 1.19, 'won': 45},
                       'd60': {'n': 928, 'mean': 2.05, 'low': 0.38, 'high': 3.72, 'won': 48},
                       'market_up': {'n': 594, 'mean': 3.01, 'low': 1.03, 'high': 4.98, 'won': 49}}},
 'multiyear': {'EARLIER': {'d20': {'n': 626, 'mean': 0.79, 'low': -0.02, 'high': 1.6, 'won': 50},
                           'd60': {'n': 626, 'mean': 2.66, 'low': 1.02, 'high': 4.3, 'won': 53},
                           'market_up': {'n': 429, 'mean': 2.2, 'low': 0.5, 'high': 3.91, 'won': 51}},
               'LATER': {'d20': {'n': 1058, 'mean': -0.03, 'low': -0.95, 'high': 0.9, 'won': 46},
                         'd60': {'n': 870, 'mean': 1.82, 'low': 0.49, 'high': 3.15, 'won': 49},
                         'market_up': {'n': 695, 'mean': 2.41, 'low': 0.94, 'high': 3.88, 'won': 50}}},
 'near': {'EARLIER': {'d20': {'n': 1916, 'mean': 0.31, 'low': -0.45, 'high': 1.08, 'won': 46},
                      'd60': {'n': 1916, 'mean': 0.27, 'low': -0.99, 'high': 1.54, 'won': 44},
                      'market_up': {'n': 1290, 'mean': 0.72, 'low': -0.94, 'high': 2.37, 'won': 43}},
          'LATER': {'d20': {'n': 1507, 'mean': 0.23, 'low': -0.46, 'high': 0.92, 'won': 46},
                    'd60': {'n': 1261, 'mean': 2.18, 'low': 1.03, 'high': 3.33, 'won': 49},
                    'market_up': {'n': 959, 'mean': 2.86, 'low': 1.55, 'high': 4.17, 'won': 50}}},
 'pocket': {'EARLIER': {'d20': {'n': 4985, 'mean': -0.75, 'low': -1.19, 'high': -0.31, 'won': 41},
                        'd60': {'n': 4986, 'mean': -0.56, 'low': -1.32, 'high': 0.21, 'won': 41},
                        'market_up': {'n': 3425, 'mean': -0.13, 'low': -1.02, 'high': 0.75, 'won': 41}},
            'LATER': {'d20': {'n': 3440, 'mean': 0.17, 'low': -0.45, 'high': 0.79, 'won': 45},
                      'd60': {'n': 2913, 'mean': 1.77, 'low': 0.81, 'high': 2.74, 'won': 47},
                      'market_up': {'n': 2140, 'mean': 2.11, 'low': 1.06, 'high': 3.15, 'won': 47}}},
 'pullback': {'EARLIER': {'d20': {'n': 3057, 'mean': -0.24, 'low': -0.8, 'high': 0.31, 'won': 44},
                          'd60': {'n': 3057, 'mean': -0.4, 'low': -1.31, 'high': 0.51, 'won': 42},
                          'market_up': {'n': 1495, 'mean': 0.33, 'low': -0.96, 'high': 1.62, 'won': 42}},
              'LATER': {'d20': {'n': 2185, 'mean': 0.31, 'low': -0.37, 'high': 0.99, 'won': 46},
                        'd60': {'n': 1618, 'mean': 1.58, 'low': 0.13, 'high': 3.03, 'won': 47},
                        'market_up': {'n': 895, 'mean': 2.51, 'low': 0.5, 'high': 4.53, 'won': 48}}},
 'rsline': {'EARLIER': {'d20': {'n': 2331, 'mean': -0.57, 'low': -1.26, 'high': 0.13, 'won': 44},
                        'd60': {'n': 2331, 'mean': -0.54, 'low': -1.76, 'high': 0.68, 'won': 45},
                        'market_up': {'n': 1270, 'mean': 0.34, 'low': -1.15, 'high': 1.84, 'won': 45}},
            'LATER': {'d20': {'n': 1868, 'mean': -0.03, 'low': -0.87, 'high': 0.82, 'won': 45},
                      'd60': {'n': 1558, 'mean': 1.58, 'low': -0.08, 'high': 3.24, 'won': 47},
                      'market_up': {'n': 936, 'mean': 3.02, 'low': 1.23, 'high': 4.81, 'won': 48}}},
 'stage2': {'EARLIER': {'d20': {'n': 1415, 'mean': -1.01, 'low': -1.58, 'high': -0.43, 'won': 41},
                        'd60': {'n': 1415, 'mean': -1.21, 'low': -2.25, 'high': -0.18, 'won': 40},
                        'market_up': {'n': 907, 'mean': -0.87, 'low': -2.24, 'high': 0.5, 'won': 40}},
            'LATER': {'d20': {'n': 1071, 'mean': -0.84, 'low': -1.7, 'high': 0.02, 'won': 40},
                      'd60': {'n': 905, 'mean': 1.15, 'low': -0.31, 'high': 2.62, 'won': 45},
                      'market_up': {'n': 722, 'mean': 1.23, 'low': -0.48, 'high': 2.93, 'won': 45}}},
 'vcp': {'EARLIER': {'d20': {'n': 61, 'mean': 0.44, 'low': -1.67, 'high': 2.55, 'won': 48},
                     'd60': {'n': 61, 'mean': -1.13, 'low': -4.81, 'high': 2.55, 'won': 34},
                     'market_up': {'n': 46, 'mean': -1.83, 'low': -6.27, 'high': 2.61, 'won': 30}},
         'LATER': {'d20': {'n': 63, 'mean': 1.03, 'low': -1.63, 'high': 3.7, 'won': 56},
                   'd60': {'n': 58, 'mean': 4.82, 'low': 1.1, 'high': 8.54, 'won': 55},
                   'market_up': {'n': 28, 'mean': 3.06, 'low': -2.69, 'high': 8.81, 'won': 46}}},
 'volume': {'EARLIER': {'d20': {'n': 3236, 'mean': -0.59, 'low': -1.13, 'high': -0.06, 'won': 43},
                        'd60': {'n': 3236, 'mean': -0.77, 'low': -1.69, 'high': 0.15, 'won': 42},
                        'market_up': {'n': 2466, 'mean': -0.52, 'low': -1.6, 'high': 0.55, 'won': 41}},
            'LATER': {'d20': {'n': 2289, 'mean': -0.3, 'low': -0.97, 'high': 0.37, 'won': 43},
                      'd60': {'n': 2018, 'mean': 0.64, 'low': -0.45, 'high': 1.73, 'won': 44},
                      'market_up': {'n': 1601, 'mean': 1.08, 'low': -0.13, 'high': 2.29, 'won': 44}}}}

TRADES = {'darvas': {'EARLIER': {'n': 1712, 'mean': -1.78, 'low': -2.54, 'high': -1.02, 'won': 28, 'days': 15},
            'LATER': {'n': 1425, 'mean': -0.89, 'low': -1.86, 'high': 0.07, 'won': 30, 'days': 14}},
 'ema10': {'EARLIER': {'n': 691, 'mean': -1.22, 'low': -1.97, 'high': -0.46, 'won': 29, 'days': 8},
           'LATER': {'n': 477, 'mean': -0.98, 'low': -1.7, 'high': -0.26, 'won': 29, 'days': 7}},
 'vcp': {'EARLIER': {'n': 36, 'mean': -2.29, 'low': -6.98, 'high': 2.4, 'won': 36, 'days': 37},
         'LATER': {'n': 40, 'mean': -1.5, 'low': -6.19, 'high': 3.19, 'won': 38, 'days': 36}}}

MODEL = {'EARLIER': {'checks': 50, 'top': -1.18, 'rs_top': -2.04, 'bottom': -1.25, 'rank_corr': 0.051, 'beat_rs': 66},
 'LATER': {'checks': 47, 'top': -0.01, 'rs_top': 0.03, 'bottom': -2.43, 'rank_corr': 0.071, 'beat_rs': 49}}

INTRADAY = {'EARLIER': {'BUY': {'n': 262, 'mean': 0.076, 'low': -0.197, 'high': 0.35, 'won': 47},
             'SELL': {'n': 97, 'mean': 0.366, 'low': 0.096, 'high': 0.635, 'won': 65}},
 'LATER': {'BUY': {'n': 166, 'mean': -0.096, 'low': -0.293, 'high': 0.101, 'won': 46},
           'SELL': {'n': 54, 'mean': 0.011, 'low': -0.312, 'high': 0.334, 'won': 56}}}

# footprint_study.py, 60 shares' one-minute candles. Range after the check against the same share's usual (median of
# its previous 20 sessions; 1.0 = a usual afternoon), by volume since 09:15 against usual. Choices made on EARLIER,
# LATER read once on 15 December 2026.
FOOTPRINTS = {
    'EARLIER': {'10:15': {'under 0.75x': .91, '2-3x': 1.22, '3x+': 1.35}, '11:15': {'under 0.75x': .90, '2-3x': 1.19, '3x+': 1.39},
                'steady': 1.34, 'spike': 1.18,
                'UP': {'n': 181, 'mean': .106, 'low': -.183, 'high': .395, 'won': 45}, 'DOWN': {'n': 49, 'mean': .059, 'low': -.288, 'high': .405, 'won': 51}},
    'LATER': {'10:15': {'under 0.75x': .93, '2-3x': 1.20, '3x+': 1.40}, '11:15': {'under 0.75x': .92, '2-3x': 1.20, '3x+': 1.34},
              'steady': 1.33, 'spike': 1.25,
              'UP': {'n': 91, 'mean': .093, 'low': -.214, 'high': .40, 'won': 52}, 'DOWN': {'n': 36, 'mean': .174, 'low': -.164, 'high': .512, 'won': 56}},
}
FOOTPRINT_TEXT = ('Measured on one-minute candles of 60 NSE shares: when a share had traded 3 times its usual volume by 10:15, the rest of '
                  'its day moved 1.35 times its usual range in Jan 2024 – Nov 2025 and 1.40 times in Dec 2025 – Dec 2026; quiet shares moved '
                  '0.9 times. Steady, algorithm-like volume was followed by bigger moves than one big print (1.33 against 1.25 times in the '
                  'later year). The lean (at 11:15, 3 times volume, stop at the day\'s low or high, exit 15:15, after 0.1% costs) made +0.09% '
                  'a trade UP and +0.17% DOWN in the later year, on 91 and 36 trades, and both ranges include zero: use it as a tilt, not as '
                  'a proven BUY or SELL.')

# opening_study.py: Top 5 by 09:40. Rule and trade chosen on EARLIER out of 48 variants (volume 3 times usual, trade with the
# lean, enter on a break of the 09:15-09:40 range by 11:15, stop at the other side of the range, target 1R, exit 15:15,
# 0.1% costs); LATER read once, 16 December 2026. Entering at 09:40 without the break lost in every variant on EARLIER.
OPENING = {
    'EARLIER': dict(n=126, days=113, mean=.119, low=-.117, high=.355, won=52, pf=1.24, up=.148, down=.05, expansion=1.45, triggered=31),
    'LATER': dict(n=87, days=68, mean=.278, low=-.029, high=.586, won=60, pf=1.6, up=.38, down=.041, expansion=1.47, triggered=39),
    'at_0940': dict(EARLIER=-.144),      # Same picks, bought or sold at 09:40 with the range stop and 1R target.
    # pf: profit factor, from a re-run of opening_study.py on 21 Dec 2026 (same trades and means as recorded above).
}
OPENING_TEXT = ('Measured on one-minute candles of 60 NSE shares, Jan 2024 – Dec 2026. The Top 5 moved 1.45 times their usual '
                'range after 09:40 (1.47 in the later year): big scope to move. Trading them only on a break of the 09:15–09:40 range '
                'in the lean\'s direction, stop at the other side, target 1R, made +0.12% a trade after costs (52% won, 126 trades) in '
                'Jan 2024 – Nov 2025 and +0.28% (60% won, 87 trades) in Dec 2025 – Dec 2026; both ranges still include zero. BUY '
                'picks did better than SELL picks (+0.38% against +0.04% in the later year). Buying or selling at 09:40 without '
                'waiting for the break lost (−0.14% a trade). Only about a third of the picks break their range by 11:15: no break, '
                'no trade.')

# opening_study.py with OPENING_STUDY_CHECK=15, 21 December 2026 (the user: big moves can come by 09:40, so read at 09:30).
# Hold from 09:20; the trade chosen on EARLIER among the same 60 variants: volume 3 times usual, WITH the lean, entry on a
# break of the 09:15-09:29 range by 11:15, stop at the 09:30 VWAP, target 2R, out at 15:15, 0.1% costs. LATER was read for
# the 09:40 version before, so its 09:30 result is seen twice.
OPENING_0930 = {
    'EARLIER': dict(n=284, days=200, mean=.064, low=-.143, high=.272, won=40, pf=1.11, up=.022, down=.147, expansion=1.68, triggered=69),
    'LATER': dict(n=174, days=115, mean=.175, low=-.03, high=.38, won=49, pf=1.37, up=.17, down=.184, expansion=1.71, triggered=72),
    'with_0940_rule': dict(EARLIER=-.173, LATER=.047),   # The 09:40 rule (range stop, 1R) used at 09:30 instead.
}
OPENING_0930_TEXT = ('Measured on one-minute candles of 60 NSE shares, Jan 2024 – Dec 2026, reading only 09:15–09:29. The 09:30 Top 5 moved '
                     '1.68 times their usual range afterwards (1.71 in the later year), so the busy shares are found before the big moves. '
                     'Trading them only on a break of the 09:15–09:30 range by 11:15, stop at the 09:30 VWAP, target 2R, made +0.06% a trade '
                     'after costs (284 trades, 40% won, profit factor 1.11) in Jan 2024 – Nov 2025 and +0.18% (174 trades, 49% won, profit '
                     'factor 1.37) in Dec 2025 – Dec 2026, seen twice; both ranges include zero. BUY and SELL picks both made money. The 09:40 '
                     'read below did better per trade (+0.12% and +0.28%) on fewer trades: it is the second look. No break, no trade.')

# stretch_study.py, 21 December 2026 (the user: by 09:30, SELL shares 25% above their 20-day average, BUY those 25% below).
# Every NSE share with 10 crore a day traded and price 20+, the open standing in for the 09:30 price; in at the open, out at
# the close, 0.1% costs. Chosen on EARLIER among same-day and 5/10-day holds, with and against the stretch; LATER read once.
STRETCH = {
    # Corrected 28 Dec 2026: 753 false SELLs of two shares that split later (CHOICEIN, SBCL) and 33 from bad prices were taken out.
    'EARLIER': dict(n=3150, mean=.654, low=.487, high=.81, won=57, pf=1.44, buy=dict(n=399, mean=.516, won=44, pf=1.32), sell=dict(n=2751, mean=.674, won=59, pf=1.47)),
    'LATER': dict(n=1630, mean=.391, low=.172, high=.602, won=54, pf=1.26, buy=dict(n=210, mean=.322, won=34, pf=1.25), sell=dict(n=1420, mean=.401, won=57, pf=1.26)),
    'with_the_stretch': dict(EARLIER=-.854),        # Buying the stretched-up share instead lost.
    # How often a trade closed locked at a circuit against it, by the room to the nearest band at the open (EARLIER, LATER).
    'locked': {'within 1%': (66, 73), '1-7%': (35, 33), 'over 7%': (7.5, 7.1)},
    'splits': 'closes before a split, a bonus or a jump no market can make are scaled by its ratio (splits.split_ratio)',
}
STRETCH_TEXT = ('Tested on every NSE share trading at least 10 crore a day, Jan 2024 – Dec 2026 (splits and bonuses taken out): a share '
                'that opened 25% or more above the average of its last 20 closes, sold at the open and bought back at the close, or one '
                '25% or more below, bought and sold at the close, made +0.65% a trade after costs (3,150 trades, 57% won, profit factor '
                '1.44) in Jan 2024 – Nov 2025 and +0.39% (1,630 trades, 54% won, profit factor 1.26) in Dec 2025 – Dec 2026. SELLs won '
                '59% and 57%; BUYs won only 44% and 34%, and their range includes zero. Going with the stretch lost 0.85% a trade. The '
                'test used the open, not 09:30, had no stop, and counted trades that closed locked at a circuit as if they could be '
                'closed: 66–73% of the shares within 1% of a circuit ended locked, about a third of those 1–7% away and 7% of the '
                'others. Trade-to-trade shares, where intraday selling is not allowed, are not marked: check with your broker.')

# stretch_swing_study.py, 28 December 2026 (the user: the same rule held for a week). In at the open, stop 8%, profit at the
# entry day's 20-day average, out at the fifth session's close, 0.5% costs, one trade per share at a time. SELL in F&O shares
# only (today's list): other shorts cannot be held overnight. Chosen on EARLIER, LATER read once.
STRETCH_SWING = {
    'stop': 8, 'sessions': 5,
    'BUY': dict(EARLIER=dict(n=188, mean=1.447, low=-1.44, high=4.057, won=46, pf=1.35, worst=-13.0),
                LATER=dict(n=93, mean=-1.736, low=-3.704, high=.348, won=40, pf=.65, worst=-10.5)),
    'SELL': dict(EARLIER=dict(n=93, mean=1.586, low=-.909, high=4.747, won=56, pf=1.48, worst=-11.1),
                 LATER=dict(n=6, mean=-.99, low=-4.53, high=3.69, won=33, pf=.62, worst=-8.5)),
    'no_stop': dict(BUY=dict(EARLIER=dict(n=148, mean=1.542, won=53, worst=-40.0), LATER=dict(n=68, mean=-2.98, won=50, worst=-34.7)),
                    SELL=dict(EARLIER=dict(n=74, mean=1.648, won=65, worst=-44.6), LATER=dict(n=6, mean=-1.322, won=50, worst=-11.1))),
}
STRETCH_SWING_TEXT = ('Watch only: held for a week the rule did not keep working. BUY (25% or more below the 20-day average, stop 8%, profit at '
                      'that average, out after five sessions) made +1.45% a trade after costs in Jan 2024 – Nov 2025 (188 trades, 46% won) but '
                      'lost 1.74% in Dec 2025 – Dec 2026 (93 trades, 40% won, profit factor 0.65). SELL in F&O shares made +1.59% (93 trades, '
                      '56% won), then lost 0.99% on only 6 trades. Every range includes zero. Without a stop more trades won (53% and 50% for '
                      'BUY), but the later year lost 2.98% a trade and single trades lost up to 45%. The same-day version in the Intraday tab '
                      'is the one that held up.')

# breakout_study.py: before-the-breakout bases. List = bought at the next close after the first listing, held 20 (swing) or
# 60 (positional) sessions, excess over the average liquid share after 0.5% costs. Trade = bought at the first close above
# the resistance within 20 sessions, stop at the base low on a close. Chosen on EARLIER, LATER read once, 15 December 2026.
BREAKOUT = {
    'prebreak': dict(hold=20, EARLIER=dict(n=75, mean=1.67, low=-.41, high=3.75, won=59), LATER=dict(n=54, mean=2.49, low=-1.01, high=6.0, won=54),
                     trade=dict(EARLIER=dict(n=43, mean=-1.44, won=44), LATER=dict(n=33, mean=1.53, won=55)), broke=(57, 59)),
    'prebase': dict(hold=60, EARLIER=dict(n=39, mean=-.53, low=-5.2, high=4.13, won=51), LATER=dict(n=14, mean=4.43, low=-5.61, high=14.48, won=57),
                    trade=dict(EARLIER=dict(n=16, mean=-6.58, won=19), LATER=dict(n=6, mean=-12.74, won=17)), broke=(41, 44)),
}

# swing_edge_study.py, 16 December 2026: setups suggested by swingedge.info's public pages, as swing trades (entry above
# the trigger within 5 sessions, no chasing past 3%, stop, target or 20 sessions, 0.5% costs). The variant was chosen on
# EARLIER; LATER was read once ("seen twice": it had been read before for other swing lists). Net % a trade.
SWING_COST = .5
SWING_EDGE = dict(
    chosen=dict(coil=dict(target=None, market=False), reclaim=dict(target=2., market=False), rsacc=dict(target=3., market=False),
                mfi50=dict(target=2., market=True), converge=dict(target=2., market=False)),
    EARLIER=dict(coil=dict(n=301, mean=-1.2, low=-2.25, high=-.14, won=37, excess=-.01), reclaim=dict(n=828, mean=-1.27, low=-2.06, high=-.47, won=29, excess=-.84),
                 rsacc=dict(n=128, mean=-.38, low=-2.07, high=1.3, won=44, excess=.16), mfi50=dict(n=352, mean=-1.44, low=-2.47, high=-.41, won=36, excess=-.44),
                 converge=dict(n=656, mean=-1.21, low=-2.02, high=-.39, won=38, excess=-.57)),
    LATER=dict(coil=dict(n=247, mean=-2.13, low=-3.21, high=-1.06, won=33, excess=-.63), reclaim=dict(n=940, mean=.08, low=-.74, high=.9, won=37, excess=.26),
               rsacc=dict(n=72, mean=.5, low=-2.52, high=3.53, won=42, excess=.72), mfi50=dict(n=439, mean=.17, low=-1.18, high=1.52, won=43, excess=.07),
               converge=dict(n=627, mean=-.63, low=-1.67, high=.41, won=38, excess=.16)),
    yardstick=dict(near=(-.68, .82), pullback=(-1.1, .9)),
    atr_stop_earlier=dict(coil=-1.11, reclaim=-1.8, rsacc=-.67, mfi50=-1.49, converge=-1.12),
    failure=dict(EARLIER=((-1.27, 2478), (-.65, 571)), LATER=((.10, 2272), (-.89, 569))),
)
SWING_EDGE_TEXT = (
    'Tested as swing trades on daily candles of liquid NSE shares (median traded value at least ₹6 crore, stage 2), Jul 2024 – Dec 2026: '
    'buy above the trigger within 5 sessions (skipped if it opened more than 3% above), stop as listed, target as listed or the close of the '
    '20th session, 0.5% costs. Every setup lost money in Jul 2024 – Nov 2025 (−0.4% to −1.4% a trade); in Dec 2025 – Dec 2026, read once, '
    'reclaim, RS acceleration and money flow were about zero (+0.1% to +0.5%, ranges include zero) and coil and convergence still lost. '
    'The app\'s own near-high and pullback lists traded the same way also lost in the first period. A 2-ATR stop did not help. '
    'So these are a watchlist, not a proven edge; every row is marked weak. The risk notes (extended, weak close, distribution, '
    'overhead supply, weak market) did not separate winners in the first period, so they are information only.')

# strong_study.py, 30 December 2026: fundamentals and technicals together (the user's request of that day). Chosen on EARLIER, LATER read once.
# Every list failed to beat its yardstick on the later period, so all four are watch-only. Today's F&O shares only: companies that
# failed are missing, which flatters the average and the weak companies most (the weak ones that are still listed are those that recovered).
STRONG_INTRADAY = dict(
    rule=dict(BUY=dict(lead=1., rvol=1.5, strong=True), SELL=dict(lead=1., rvol=3., strong=False)), take=3, cost=.1,
    EARLIER=dict(BUY=dict(n=502, mean=.080, low=-.033, high=.194, won=39, pf=1.18), SELL=dict(n=336, mean=.118, low=-.126, high=.362, won=39, pf=1.23)),
    LATER=dict(BUY=dict(n=286, mean=-.196, low=-.343, high=-.049, won=26, pf=.63), SELL=dict(n=181, mean=-.083, low=-.284, high=.118, won=31, pf=.84)))
STRONG = dict(
    swing=dict(hold=20, EARLIER=dict(n=1315, excess=-.85, low=-1.86, high=.17, net=-.12), LATER=dict(n=1112, excess=-.01, low=-.76, high=.74, net=.63)),
    positional=dict(hold=60, EARLIER=dict(n=1874, excess=-.85, low=-3.78, high=2.09, net=.11), LATER=dict(n=1325, excess=.41, low=-1.05, high=1.86, net=1.80)),
    multibagger=dict(years=3, EARLIER=dict(n=59, cagr=17.1, all=23.5, doubled=37, lost=25), LATER=dict(n=67, cagr=24.8, all=32.6, doubled=40, lost=15)))
STRONG_TEXT = dict(
    intraday=dict(watch=True, rule='A share must be ahead of (or behind) the median share by at least one usual day\'s range and on the right side of VWAP. BUY: 1.5 times its usual volume '
                  'and a strong business. SELL: 3 times its usual volume; its business is shown beside it. The best three a side are taken at 10:30, with a stop at the VWAP, and closed at 15:15.',
                  result='Watch only. Tested on 120 F&O shares after costs: +0.08% a buy and +0.12% a sell from Jan 2024 to Nov 2025 (502 and 336 trades), but -0.20% and -0.08% in the year after '
                         '(286 and 181 trades). The business check helped the buys a little in both periods; it did not make them profitable.'),
    swing=dict(watch=True, rule='A strong business (8 checks on the published statements) in an up-trend: stage 2, relative strength 70 or more, at least 6 of 7 trend checks, RSI 40 to 65. '
               'Stop 2 average daily ranges below the entry, sold after 20 sessions at the latest.',
               result='Watch only. On past prices of today\'s F&O shares these did no better than the average share over 20 sessions: 0.9% behind it to Nov 2025 and level with it in the year after '
                      '(1,315 and 1,112 cases, after costs). Smaller stops did not help either: 1 average range lost as much as 3.'),
    positional=dict(watch=True, rule='A strong business (8 checks on the published statements) in a lasting up-trend: stage 2, relative strength 70 or more, at least 6 of 7 trend checks. '
                    'Stop 3 average daily ranges below the entry, held up to 60 sessions.',
                    result='Watch only. Over 60 sessions these were 0.9% behind the average F&O share to Nov 2025 and 0.4% ahead of it in the year after (1,874 and 1,325 cases, after costs); both '
                           'ranges include zero. Up-trends of companies that are not strong did as well or better, so the business check lowers risk by judgement, not by proof.'),
    multibagger=dict(watch=True, rule='ROCE of 20% or more over 3 years (lenders: return on equity 15%), sales growing 12% and profit 15% a year, little debt, profit that arrives as cash, PEG up to 2, '
                     'and a price above its 200-day average.',
                     result='No forecast: a list to research. Companies that met this rule on 1 July 2018 to 2023 went on to gain 17% a year (2018-2020) and 25% a year (2021-2023) over the next three years; '
                            'about 4 in 10 doubled and 15 to 25% lost money. The average of today\'s F&O shares did better (24% and 33%), but that average leaves out the companies that failed. Their '
                            'profit grew by about 16% a year (half of them between 4% and 27%), no more than other companies: the next 3 to 5 years could not be told from past figures.'))

# growth_swing_study.py, 31 December 2026: the tab's swing setups on companies that pass the user's query (TTM sales growth above the 3-year rate, TTM net
# profit above zero), today's F&O shares, 0.5% costs. EARLIER is 16 Aug 2024 to 30 Nov 2025, LATER 1 Dec 2025 to 31 Dec 2026: (trades, average %, won %).
# Near breakout was the best on EARLIER among those with 40 trades or more and the only one of these that stayed above zero on LATER.
GROWTH_SWING = dict(
    order=['near', 'reclaim', 'pullback', 'coil', 'converge', 'rsline', 'mfi50', 'pocket', 'volume', 'rsacc'],
    setups=dict(near=dict(best=True, EARLIER=(42, 2.88, 60), LATER=(48, .48, 54)), pullback=dict(EARLIER=(73, 1.12, 40), LATER=(123, -.88, 28)),
                pocket=dict(EARLIER=(140, -.01, 39), LATER=(160, -1.79, 34)), rsline=dict(EARLIER=(71, 1.55, 49), LATER=(90, -1.56, 37)),
                volume=dict(EARLIER=(47, .04, 49), LATER=(63, -1.99, 37)), coil=dict(EARLIER=(50, 1.28, 48), LATER=(45, -1.13, 40)),
                reclaim=dict(EARLIER=(88, -.40, 40), LATER=(128, -.31, 36)), rsacc=dict(EARLIER=(4, -2.59, 25), LATER=(10, 3.37, 70)),
                mfi50=dict(EARLIER=(38, -.21, 45), LATER=(92, -1.35, 36)), converge=dict(EARLIER=(80, 1.49, 46), LATER=(123, -1.26, 37))),
    all=dict(growing=dict(EARLIER=(633, .70, 44), LATER=(882, -1.10, 36)), others=dict(EARLIER=(1256, -.41, 41), LATER=(947, -.49, 39))),
    hold=dict(EARLIER=.31, LATER=.26))
GROWTH_SWING_TEXT = (
    'Tested on F&O shares, Aug 2024 to Dec 2026, after 0.5% costs. Near breakout made +2.9% a trade to Nov 2025 and +0.5% in the year after, but on only 42 and 48 trades, so it is not proven. '
    'The other setups together lost in the last year, so they are watch only. Companies that pass the growth query did about 0.3% better than the average share in 20 sessions in both '
    'periods, too little to be sure of.')
