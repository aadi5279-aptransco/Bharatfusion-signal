"""What the Renko signals did on past prices, as measured by renko_study.py on 14 December 2026.

By kind of instrument and box size, counted in the size the page chooses by itself. The rule was chosen on indices in the first period;
the second was read once, with the rule fixed. `net` is the average per trade in % of the price after costs, `low` to `high` its
95% range. `off` is the warning where that whole range is below zero in either period. `rows` are the signals that pass every check,
`weak` the other retests that held: against the day's move, outside the entry hours, or while another was open.
Indices: NIFTY, BANKNIFTY, SENSEX, FINNIFTY, MIDCPNIFTY. Shares: the 60 most traded. Crude Oil: two contracts, very few trades.
"""

BEST = {'index': 4, 'share': 4}             # The size that did best in both periods. Its average is still not dependably above zero.
TESTED = {
    ('index', 0.5): dict(off='At this box size the rule lost money on indices in the past: −0.03% per trade after costs (Jan 2024 to Nov 2025, 2,623 trades).', rows=[
        {'period': 'Jan 2024 to Nov 2025', 'trades': 2623, 'won': 41, 'net': -0.033, 'low': -0.047, 'high': -0.019},
        {'period': 'Dec 2025 to Dec 2026', 'trades': 1203, 'won': 40, 'net': -0.038, 'low': -0.059, 'high': -0.017},
    ], weak=[
        {'period': 'Jan 2024 to Nov 2025', 'trades': 5937, 'won': 40, 'net': -0.03, 'low': -0.04, 'high': -0.02},
        {'period': 'Dec 2025 to Dec 2026', 'trades': 2810, 'won': 40, 'net': -0.035, 'low': -0.051, 'high': -0.02},
    ]),
    ('index', 1): dict(off='At this box size the rule lost money on indices in the past: −0.02% per trade after costs (Jan 2024 to Nov 2025, 1,773 trades).', rows=[
        {'period': 'Jan 2024 to Nov 2025', 'trades': 1773, 'won': 42, 'net': -0.023, 'low': -0.043, 'high': -0.004},
        {'period': 'Dec 2025 to Dec 2026', 'trades': 838, 'won': 43, 'net': -0.023, 'low': -0.053, 'high': 0.007},
    ], weak=[
        {'period': 'Jan 2024 to Nov 2025', 'trades': 2417, 'won': 41, 'net': -0.031, 'low': -0.047, 'high': -0.016},
        {'period': 'Dec 2025 to Dec 2026', 'trades': 1204, 'won': 38, 'net': -0.043, 'low': -0.071, 'high': -0.016},
    ]),
    ('index', 2): dict(off=None, rows=[
        {'period': 'Jan 2024 to Nov 2025', 'trades': 684, 'won': 44, 'net': -0.017, 'low': -0.056, 'high': 0.022},
        {'period': 'Dec 2025 to Dec 2026', 'trades': 334, 'won': 40, 'net': -0.039, 'low': -0.106, 'high': 0.028},
    ], weak=[
        {'period': 'Jan 2024 to Nov 2025', 'trades': 682, 'won': 40, 'net': -0.042, 'low': -0.083, 'high': -0.002},
        {'period': 'Dec 2025 to Dec 2026', 'trades': 382, 'won': 44, 'net': -0.019, 'low': -0.067, 'high': 0.028},
    ]),
    ('index', 4): dict(off=None, rows=[
        {'period': 'Jan 2024 to Nov 2025', 'trades': 310, 'won': 51, 'net': 0.023, 'low': -0.049, 'high': 0.095},
        {'period': 'Dec 2025 to Dec 2026', 'trades': 126, 'won': 51, 'net': 0.059, 'low': -0.065, 'high': 0.183},
    ], weak=[
        {'period': 'Jan 2024 to Nov 2025', 'trades': 207, 'won': 45, 'net': -0.015, 'low': -0.11, 'high': 0.08},
        {'period': 'Dec 2025 to Dec 2026', 'trades': 144, 'won': 40, 'net': -0.111, 'low': -0.267, 'high': 0.046},
    ]),
    ('share', 0.5): dict(off='At this box size the rule lost money on shares in the past: −0.10% per trade after costs (Jan 2024 to Nov 2025, 42,565 trades).', rows=[
        {'period': 'Jan 2024 to Nov 2025', 'trades': 42565, 'won': 40, 'net': -0.096, 'low': -0.101, 'high': -0.09},
        {'period': 'Dec 2025 to Dec 2026', 'trades': 20336, 'won': 40, 'net': -0.093, 'low': -0.1, 'high': -0.086},
    ], weak=[
        {'period': 'Jan 2024 to Nov 2025', 'trades': 72962, 'won': 39, 'net': -0.093, 'low': -0.098, 'high': -0.089},
        {'period': 'Dec 2025 to Dec 2026', 'trades': 35735, 'won': 39, 'net': -0.098, 'low': -0.104, 'high': -0.092},
    ]),
    ('share', 1): dict(off='At this box size the rule lost money on shares in the past: −0.09% per trade after costs (Jan 2024 to Nov 2025, 23,864 trades).', rows=[
        {'period': 'Jan 2024 to Nov 2025', 'trades': 23864, 'won': 40, 'net': -0.09, 'low': -0.103, 'high': -0.078},
        {'period': 'Dec 2025 to Dec 2026', 'trades': 11984, 'won': 41, 'net': -0.082, 'low': -0.098, 'high': -0.066},
    ], weak=[
        {'period': 'Jan 2024 to Nov 2025', 'trades': 32230, 'won': 40, 'net': -0.083, 'low': -0.094, 'high': -0.072},
        {'period': 'Dec 2025 to Dec 2026', 'trades': 15982, 'won': 40, 'net': -0.088, 'low': -0.1, 'high': -0.075},
    ]),
    ('share', 2): dict(off='At this box size the rule lost money on shares in the past: −0.09% per trade after costs (Jan 2024 to Nov 2025, 9,180 trades).', rows=[
        {'period': 'Jan 2024 to Nov 2025', 'trades': 9180, 'won': 41, 'net': -0.091, 'low': -0.118, 'high': -0.065},
        {'period': 'Dec 2025 to Dec 2026', 'trades': 4773, 'won': 43, 'net': -0.058, 'low': -0.092, 'high': -0.023},
    ], weak=[
        {'period': 'Jan 2024 to Nov 2025', 'trades': 9093, 'won': 41, 'net': -0.071, 'low': -0.096, 'high': -0.046},
        {'period': 'Dec 2025 to Dec 2026', 'trades': 4885, 'won': 40, 'net': -0.075, 'low': -0.106, 'high': -0.045},
    ]),
    ('share', 4): dict(off=None, rows=[
        {'period': 'Jan 2024 to Nov 2025', 'trades': 3406, 'won': 44, 'net': -0.061, 'low': -0.126, 'high': 0.004},
        {'period': 'Dec 2025 to Dec 2026', 'trades': 1726, 'won': 44, 'net': -0.053, 'low': -0.113, 'high': 0.007},
    ], weak=[
        {'period': 'Jan 2024 to Nov 2025', 'trades': 2608, 'won': 45, 'net': -0.042, 'low': -0.103, 'high': 0.018},
        {'period': 'Dec 2025 to Dec 2026', 'trades': 1712, 'won': 43, 'net': -0.058, 'low': -0.136, 'high': 0.02},
    ]),
    ('commodity', 0.5): dict(off=None, rows=[
        {'period': 'Sep to Dec 2026', 'trades': 224, 'won': 39, 'net': -0.07, 'low': -0.156, 'high': 0.017},
    ], weak=[
        {'period': 'Sep to Dec 2026', 'trades': 250, 'won': 45, 'net': 0.005, 'low': -0.093, 'high': 0.103},
    ]),
    ('commodity', 1): dict(off=None, rows=[
        {'period': 'Sep to Dec 2026', 'trades': 111, 'won': 36, 'net': -0.167, 'low': -0.353, 'high': 0.019},
    ], weak=[
        {'period': 'Sep to Dec 2026', 'trades': 104, 'won': 40, 'net': -0.098, 'low': -0.306, 'high': 0.111},
    ]),
    ('commodity', 2): dict(off=None, rows=[
        {'period': 'Sep to Dec 2026', 'trades': 47, 'won': 40, 'net': -0.157, 'low': -0.627, 'high': 0.312},
    ], weak=[
        {'period': 'Sep to Dec 2026', 'trades': 28, 'won': 61, 'net': 0.412, 'low': -0.144, 'high': 0.968},
    ]),
    ('commodity', 4): dict(off=None, rows=[
        {'period': 'Sep to Dec 2026', 'trades': 22, 'won': 82, 'net': 0.885, 'low': -0.057, 'high': 1.828},
    ], weak=[
        {'period': 'Sep to Dec 2026', 'trades': 10, 'won': 60, 'net': 0.595, 'low': -1.311, 'high': 2.502},
    ]),
}
