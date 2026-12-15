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
