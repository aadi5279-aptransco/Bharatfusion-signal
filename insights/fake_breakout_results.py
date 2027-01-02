"""What the fake-breakout check of fake_breakout.py did, measured once by fake_breakout_study.py. Nothing was adjusted afterwards.

Average per trade after costs; EARLIER (January 2024 to November 2025) chose the warnings, LATER (December 2025 to
11 December 2026) was read once to check them. LATER had already been read for the chart signals themselves.
"""
ROWS = (
    # chart, signals marked Avoid EARLIER / LATER, the rest EARLIER / LATER (percent per trade after costs)
    ('Shares, 1 hour', -.605, -.477, -.185, -.307),
    ('Indices, 1 hour', -.461, -.225, .035, -.037),
    ('Shares, 3 minutes', -.113, -.090, -.084, -.073),
    ('Shares, 5 minutes', -.115, -.106, -.087, -.081),
    ('Shares, 15 minutes', -.101, -.086, -.073, -.077),
)
TEXT = ('Fake-breakout check, measured on 120 NSE shares and 5 indices: signals marked Avoid did worse than the rest in both '
        'periods on 1-hour charts (shares -0.61% and -0.48% a trade against -0.19% and -0.31%) and slightly worse on 3- to '
        '15-minute share charts (about -0.10% against -0.08%). On daily charts and same-day index charts no warning told fake '
        'breakouts from real ones, so there the warnings are information only. The signals that are kept still lost money '
        'after costs: the check lowers risk, it does not make the rule profitable.')
