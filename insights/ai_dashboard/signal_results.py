"""What the chart signals did on past prices, as measured by signal_study.py on 14 December 2026.

January 2024 to November 2025 was used to choose the rule, so its numbers flatter it. December 2025 to December 2026 was read
once, after everything was fixed. `net` is the average per trade in % of the price after costs, `low` to `high` its 95% range,
`gross_r` the average before costs in stop distances. `off` is the warning on a chart
whose whole range is below zero in either period. `rows` are the signals that pass every check, `weak` the other retests that held.
The condition that a share must be 1.5% up or down on the day was found in the first period among some forty ways of splitting the trades.
1 and 3 minutes: the 60 most traded shares. Other timeframes: the 120 most traded shares. Indices: NIFTY, BANKNIFTY, SENSEX, FINNIFTY, MIDCPNIFTY.
"""

TESTED = {
    ('share', '1m'): dict(off=None,
        text='After costs the average trade has not dependably made money. Use the signals to study the chart, not as proof that a trade will work.', rows=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 5976, 'won': 45, 'net': -0.027, 'low': -0.086, 'high': 0.032, 'gross_r': 0.08},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 3241, 'won': 47, 'net': -0.007, 'low': -0.084, 'high': 0.071, 'gross_r': 0.1},
        ], weak=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 164527, 'won': 42, 'net': -0.097, 'low': -0.104, 'high': -0.089},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 85312, 'won': 42, 'net': -0.086, 'low': -0.096, 'high': -0.076},
        ]),
    ('share', '3m'): dict(off=None,
        text='After costs the average trade has not dependably made money. Use the signals to study the chart, not as proof that a trade will work.', rows=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 5876, 'won': 46, 'net': -0.014, 'low': -0.079, 'high': 0.05, 'gross_r': 0.08},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 3195, 'won': 46, 'net': -0.022, 'low': -0.098, 'high': 0.054, 'gross_r': 0.08},
        ], weak=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 127475, 'won': 42, 'net': -0.089, 'low': -0.097, 'high': -0.08},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 66207, 'won': 42, 'net': -0.076, 'low': -0.088, 'high': -0.064},
        ]),
    ('share', '5m'): dict(off=None,
        text='After costs the average trade has not dependably made money. Use the signals to study the chart, not as proof that a trade will work.', rows=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 12977, 'won': 45, 'net': -0.03, 'low': -0.085, 'high': 0.025, 'gross_r': 0.07},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 6983, 'won': 45, 'net': -0.044, 'low': -0.116, 'high': 0.028, 'gross_r': 0.06},
        ], weak=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 225222, 'won': 42, 'net': -0.091, 'low': -0.099, 'high': -0.083},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 119281, 'won': 42, 'net': -0.085, 'low': -0.097, 'high': -0.073},
        ]),
    ('share', '15m'): dict(off=None,
        text='After costs the average trade has not dependably made money. Use the signals to study the chart, not as proof that a trade will work.', rows=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 11695, 'won': 46, 'net': -0.003, 'low': -0.068, 'high': 0.062, 'gross_r': 0.08},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 6312, 'won': 46, 'net': -0.039, 'low': -0.108, 'high': 0.031, 'gross_r': 0.06},
        ], weak=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 123930, 'won': 42, 'net': -0.081, 'low': -0.091, 'high': -0.071},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 66760, 'won': 42, 'net': -0.081, 'low': -0.096, 'high': -0.066},
        ]),
    ('share', '60m'): dict(off='On past prices this rule lost money on 1-hour charts of shares: −0.26% per trade after costs (Dec 2025 to Dec 2026, 6,956 trades). It did better on the 1-minute, 3-minute, 5-minute or 15-minute charts.',
        text='After costs the average trade has not dependably made money. Use the signals to study the chart, not as proof that a trade will work.', rows=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 13830, 'won': 44, 'net': -0.232, 'low': -0.343, 'high': -0.12, 'gross_r': 0.02},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 6956, 'won': 43, 'net': -0.263, 'low': -0.4, 'high': -0.126, 'gross_r': -0.0},
        ], weak=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 37441, 'won': 44, 'net': -0.205, 'low': -0.3, 'high': -0.11},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 18970, 'won': 42, 'net': -0.337, 'low': -0.454, 'high': -0.221},
        ]),
    ('share', '1d'): dict(off='On past prices this rule lost money on daily charts of shares: −0.41% per trade after costs (Jan 2024 to Nov 2025, 3,175 trades). It did better on the 1-minute, 3-minute, 5-minute or 15-minute charts.',
        text='After costs the average trade has not dependably made money. Use the signals to study the chart, not as proof that a trade will work.', rows=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 3175, 'won': 41, 'net': -0.41, 'low': -0.743, 'high': -0.077, 'gross_r': -0.03},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 1669, 'won': 40, 'net': -0.383, 'low': -0.773, 'high': 0.006, 'gross_r': -0.04},
        ], weak=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 2254, 'won': 38, 'net': -0.6, 'low': -0.909, 'high': -0.292},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 1261, 'won': 40, 'net': -0.463, 'low': -0.845, 'high': -0.081},
        ]),
    ('index', '1m'): dict(off='On past prices this rule lost money on 1-minute charts of indices: −0.04% per trade after costs (Dec 2025 to Dec 2026, 1,581 trades). It did better on the 15-minute, 1-hour or daily charts.',
        text='After costs the average trade has not dependably made money. Use the signals to study the chart, not as proof that a trade will work.', rows=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 3051, 'won': 45, 'net': -0.015, 'low': -0.037, 'high': 0.007, 'gross_r': 0.05},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 1581, 'won': 43, 'net': -0.044, 'low': -0.073, 'high': -0.016, 'gross_r': -0.01},
        ], weak=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 11521, 'won': 44, 'net': -0.027, 'low': -0.038, 'high': -0.016},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 6319, 'won': 45, 'net': -0.025, 'low': -0.039, 'high': -0.01},
        ]),
    ('index', '3m'): dict(off='On past prices this rule lost money on 3-minute charts of indices: −0.04% per trade after costs (Dec 2025 to Dec 2026, 1,564 trades). It did better on the 15-minute, 1-hour or daily charts.',
        text='After costs the average trade has not dependably made money. Use the signals to study the chart, not as proof that a trade will work.', rows=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 2955, 'won': 46, 'net': -0.012, 'low': -0.036, 'high': 0.011, 'gross_r': 0.06},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 1564, 'won': 44, 'net': -0.044, 'low': -0.073, 'high': -0.015, 'gross_r': -0.01},
        ], weak=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 8490, 'won': 43, 'net': -0.031, 'low': -0.044, 'high': -0.019},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 4636, 'won': 44, 'net': -0.027, 'low': -0.045, 'high': -0.009},
        ]),
    ('index', '5m'): dict(off='On past prices this rule lost money on 5-minute charts of indices: −0.03% per trade after costs (Jan 2024 to Nov 2025, 2,930 trades). It did better on the 15-minute, 1-hour or daily charts.',
        text='After costs the average trade has not dependably made money. Use the signals to study the chart, not as proof that a trade will work.', rows=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 2930, 'won': 45, 'net': -0.025, 'low': -0.048, 'high': -0.001, 'gross_r': 0.03},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 1551, 'won': 46, 'net': -0.02, 'low': -0.049, 'high': 0.01, 'gross_r': 0.04},
        ], weak=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 7429, 'won': 42, 'net': -0.032, 'low': -0.045, 'high': -0.019},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 4087, 'won': 44, 'net': -0.023, 'low': -0.042, 'high': -0.005},
        ]),
    ('index', '15m'): dict(off=None,
        text='After costs the average trade has not dependably made money. Use the signals to study the chart, not as proof that a trade will work.', rows=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 2497, 'won': 44, 'net': -0.018, 'low': -0.045, 'high': 0.009, 'gross_r': 0.03},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 1384, 'won': 48, 'net': -0.01, 'low': -0.043, 'high': 0.024, 'gross_r': 0.06},
        ], weak=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 3363, 'won': 42, 'net': -0.034, 'low': -0.052, 'high': -0.016},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 1870, 'won': 46, 'net': -0.014, 'low': -0.039, 'high': 0.011},
        ]),
    ('index', '60m'): dict(off=None,
        text='After costs the average trade has not dependably made money. Use the signals to study the chart, not as proof that a trade will work.', rows=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 420, 'won': 50, 'net': -0.015, 'low': -0.27, 'high': 0.24, 'gross_r': 0.03},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 222, 'won': 58, 'net': 0.239, 'low': -0.096, 'high': 0.574, 'gross_r': 0.12},
        ], weak=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 1534, 'won': 51, 'net': 0.005, 'low': -0.174, 'high': 0.184},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 804, 'won': 45, 'net': -0.131, 'low': -0.349, 'high': 0.086},
        ]),
    ('index', '1d'): dict(off=None,
        text='After costs the average trade has not dependably made money. Use the signals to study the chart, not as proof that a trade will work. Few trades, so the numbers are rough.', rows=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 109, 'won': 44, 'net': -0.144, 'low': -0.758, 'high': 0.469, 'gross_r': -0.03},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 60, 'won': 43, 'net': -0.256, 'low': -1.342, 'high': 0.83, 'gross_r': -0.16},
        ], weak=[
            {'period': 'Jan 2024 to Nov 2025', 'trades': 111, 'won': 33, 'net': -0.758, 'low': -1.337, 'high': -0.179},
            {'period': 'Dec 2025 to Dec 2026', 'trades': 60, 'won': 33, 'net': -0.793, 'low': -1.405, 'high': -0.18},
        ]),
}
