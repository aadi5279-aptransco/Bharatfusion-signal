"""Scoped published closures; not a general exchange-calendar certification."""
from insights.exchange_calendar import CLOSURES_2026 as HOLIDAYS, SOURCE

def published_holiday(instrument, day):
    return instrument.get('segment') == 'NSE_EQ' and day.isoformat() in HOLIDAYS
