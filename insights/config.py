"""Local-only configuration. Never log or serialize credentials."""
from __future__ import annotations
import os
from pathlib import Path
from zoneinfo import ZoneInfo

IST = ZoneInfo('Asia/Kolkata')
ROOT = Path(os.getenv('BHARATSIGNAL_INSIGHTS_HOME', str(Path.home() / '.bharatsignal-insights')))
API_BIND = '127.0.0.1'  # fixed: do not expose Dhan-linked research service to LAN
API_PORT = int(os.getenv('INSIGHTS_PORT', '8765'))

# This new module has *no* code path for order submission.
if os.getenv('ENABLE_ORDER_PLACEMENT', 'false').lower() in ('true','1','yes'):
    raise RuntimeError('Market Insights is READ-ONLY. Set ENABLE_ORDER_PLACEMENT=false')

WATCHLIST = [x.strip().upper() for x in os.getenv('INSIGHTS_WATCHLIST','').split(',') if x.strip()]
MAX_SYMBOLS = max(1, min(200, int(os.getenv('INSIGHTS_MAX_SYMBOLS', '30'))))


def credentials_available():
    return bool(os.getenv('DHAN_CLIENT_ID') and os.getenv('DHAN_ACCESS_TOKEN'))


# Reviewed exchange closures supplement the user's calendar file.
# Always block these dates, even if the configured calendar is incomplete.
from insights.exchange_calendar import CLOSURES_2026 as _KNOWN_2026_NSE_CLOSURES, session_kind

def is_market_session(now, holidays=None):
    """Holiday calendar must be supplied; unknown holiday status fails closed."""
    local = now.astimezone(IST)
    if holidays is None:
        return False
    # Weekend Budget days and one-hour Muhurat sessions stay closed to the regular scanners.
    return session_kind(local.date(),holidays) == 'REGULAR' and (9,15) <= (local.hour,local.minute) <= (15,30)


def backoff(pause, fails, cap=300):
    """Seconds to wait after `fails` failures in a row: the normal pause doubled each time, at most `cap`.
    A loop whose data source is down (an expired token, no network) then stops asking every few seconds."""
    return pause if fails<=0 else min(cap, pause*2**min(fails, 10))
