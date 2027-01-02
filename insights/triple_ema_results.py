"""What the Triple EMA strategy did on past data, measured on 14 December 2026 with insights/ema3_study.py.

The rules were not changed after these numbers were seen. "R" is the distance from entry to stop.
"""
TESTED=dict(
    summary='On past data this strategy lost money. 4,023 hourly trades from January 2024 to December 2026 lost 0.14R each on average after costs, and 36 in 100 made money. The same trade in other shares at the same moment lost about as much, so the signals gave no measurable advantage. Use this list to study the strategy, not as a reason to trade.',
    rows=[
        {'name': '1 hour, all', 'period': 'Jan 2024 to Nov 2025', 'exit': 'A: 3R', 'trades': 2541, 'won': 35, 'net_r': -0.17, 'low_r': -0.26, 'high_r': -0.08, 'chance_r': -0.13},
        {'name': '1 hour, all', 'period': 'Jan 2024 to Nov 2025', 'exit': 'B: 50 EMA close', 'trades': 2541, 'won': 38, 'net_r': -0.17, 'low_r': -0.26, 'high_r': -0.09, 'chance_r': None},
        {'name': '1 hour, all', 'period': 'Jan 2024 to Nov 2025', 'exit': 'C: trail 100 EMA', 'trades': 2541, 'won': 36, 'net_r': -0.19, 'low_r': -0.28, 'high_r': -0.1, 'chance_r': None},
        {'name': '1 hour, all', 'period': 'Dec 2025 to Dec 2026', 'exit': 'A: 3R', 'trades': 1482, 'won': 37, 'net_r': -0.09, 'low_r': -0.2, 'high_r': 0.04, 'chance_r': -0.08},
        {'name': '1 hour, all', 'period': 'Dec 2025 to Dec 2026', 'exit': 'B: 50 EMA close', 'trades': 1488, 'won': 42, 'net_r': -0.08, 'low_r': -0.19, 'high_r': 0.03, 'chance_r': None},
        {'name': '1 hour, all', 'period': 'Dec 2025 to Dec 2026', 'exit': 'C: trail 100 EMA', 'trades': 1484, 'won': 40, 'net_r': -0.09, 'low_r': -0.21, 'high_r': 0.03, 'chance_r': None},
        {'name': '1 hour, Buy', 'period': 'Jan 2024 to Nov 2025', 'exit': 'A: 3R', 'trades': 1301, 'won': 33, 'net_r': -0.2, 'low_r': -0.32, 'high_r': -0.07, 'chance_r': -0.17},
        {'name': '1 hour, Buy', 'period': 'Dec 2025 to Dec 2026', 'exit': 'A: 3R', 'trades': 645, 'won': 37, 'net_r': -0.09, 'low_r': -0.29, 'high_r': 0.11, 'chance_r': -0.17},
        {'name': '1 hour, Sell', 'period': 'Jan 2024 to Nov 2025', 'exit': 'A: 3R', 'trades': 1240, 'won': 36, 'net_r': -0.14, 'low_r': -0.31, 'high_r': 0.03, 'chance_r': -0.1},
        {'name': '1 hour, Sell', 'period': 'Dec 2025 to Dec 2026', 'exit': 'A: 3R', 'trades': 837, 'won': 38, 'net_r': -0.08, 'low_r': -0.29, 'high_r': 0.14, 'chance_r': -0.01},
        {'name': 'Daily, all', 'period': 'Jan 2024 to Nov 2025', 'exit': 'A: 3R', 'trades': 71, 'won': 34, 'net_r': -0.1, 'low_r': -0.43, 'high_r': 0.25, 'chance_r': 0.02},
        {'name': 'Daily, all', 'period': 'Jan 2024 to Nov 2025', 'exit': 'B: 50 EMA close', 'trades': 71, 'won': 34, 'net_r': -0.23, 'low_r': -0.49, 'high_r': 0.06, 'chance_r': None},
        {'name': 'Daily, all', 'period': 'Jan 2024 to Nov 2025', 'exit': 'C: trail 100 EMA', 'trades': 71, 'won': 32, 'net_r': -0.18, 'low_r': -0.49, 'high_r': 0.16, 'chance_r': None},
        {'name': 'Daily, all', 'period': 'Dec 2025 to Dec 2026', 'exit': 'A: 3R', 'trades': 54, 'won': 28, 'net_r': -0.24, 'low_r': -0.61, 'high_r': 0.16, 'chance_r': -0.3},
        {'name': 'Daily, all', 'period': 'Dec 2025 to Dec 2026', 'exit': 'B: 50 EMA close', 'trades': 54, 'won': 30, 'net_r': -0.28, 'low_r': -0.58, 'high_r': 0.01, 'chance_r': None},
        {'name': 'Daily, all', 'period': 'Dec 2025 to Dec 2026', 'exit': 'C: trail 100 EMA', 'trades': 54, 'won': 20, 'net_r': -0.36, 'low_r': -0.64, 'high_r': -0.07, 'chance_r': None},
    ],
    notes=[
        'Shares: the 200 most traded in October and November 2023, before the test begins, among shares NSE still lists today. Delisted shares are missing. Some of the 200 have no futures, so their Sell trades could not really have been made. Hourly tests also include NIFTY, BANKNIFTY and SENSEX.',
        'Entry is the next candle’s open. Costs, including slippage, are 0.36% of the price for Buy trades and 0.20% for Sell trades in futures. When one candle reaches both the stop and the target, the stop is counted.',
        'Likely range: where the true average probably lies, allowing for signals that come in the same week. Other shares: five other shares entered at the same moment in the same direction, with the same stop distance and the 3R exit.',
        'The document leaves some points open. A tighter or looser squeeze, one or three closes, and Options B and C from the start were also tried on hourly charts. All averaged a loss in both periods.',
        'The daily test has few trades, so its numbers are uncertain.',
    ])
