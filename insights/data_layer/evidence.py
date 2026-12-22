"""Coverage evidence for the returned candles; the research warm-up is reported separately."""
import pandas as pd

from insights.alpha.sessions import regular_session_bounds
from insights.config import IST


def result_status(result):
    if result is None:
        return 'UNAVAILABLE'
    if isinstance(result, dict) and result.get('quality_warnings', result.get('warnings')):
        return 'REVIEW'
    return 'PASS'


def session_coverage(observed, period, now, item, requested_start):
    day = observed[0].date()
    early, late, schedule, source = regular_session_bounds(item, day)
    midnight = observed[0].normalize()
    start = midnight + pd.Timedelta(minutes=555)
    end = midnight + pd.Timedelta(minutes=late)
    early_close = midnight + pd.Timedelta(minutes=early)
    step = pd.Timedelta(minutes=period)
    grid = pd.date_range(start, end, freq=step, inclusive='left')
    grid = grid[grid + step <= min(now, end)]
    if requested_start is not None:
        grid = grid[grid >= requested_start]
    common = grid[grid + step <= early_close]
    conditional = grid[grid + step > early_close]
    missing = common.difference(observed)
    warnings = []
    if len(missing):
        warnings.append('OBSERVED_SESSION_COVERAGE_INCOMPLETE')
    if early != late and now >= early_close:
        warnings.append(schedule)
    if ((observed < start) | (observed >= end)).any():
        warnings.append('OUTSIDE_REGULAR_SESSION_REFERENCE')
    if ((observed < end) & (observed + step > end)).any() or (
            early != late and ((observed < early_close) & (observed + step > early_close)).any()):
        warnings.append('SESSION_END_PARTIAL_BARS_REQUIRE_REVIEW')
    return dict(date=str(day), rows=len(observed), first=observed[0].isoformat(),
                last=observed[-1].isoformat(), session_rule=schedule, source=source,
                earliest_close_ist=early_close.strftime('%H:%M'), latest_close_ist=end.strftime('%H:%M'),
                missing_full_grid_bars=len(missing), conditional_missing_bars=len(conditional.difference(observed)),
                first_missing=missing[0].isoformat() if len(missing) else None,
                last_missing=missing[-1].isoformat() if len(missing) else None), warnings


def candle_evidence(frame, period, now, item, download_quality=None, requested_start=None):
    if frame.empty:
        raise ValueError('Empty candle result')
    if not isinstance(frame.index, pd.DatetimeIndex) or frame.index.tz is None:
        raise ValueError('Timezone-aware DatetimeIndex required')
    stamps = frame.index.tz_convert(IST)
    now = pd.Timestamp(now).tz_convert(IST)
    requested_start = pd.Timestamp(requested_start).tz_convert(IST) if requested_start is not None else None
    warnings = []
    if not stamps.is_monotonic_increasing or stamps.has_duplicates:
        warnings.append('UNSORTED_OR_DUPLICATE_TIMESTAMPS')
    if item.get('kind') in ('future', 'option') and 'oi' not in frame:
        warnings.append('REQUESTED_OI_MISSING')
    sessions = []
    if period < 1440:
        minute = stamps.hour * 60 + stamps.minute
        if (((minute - 555) % period != 0) | (stamps.second != 0)).any():
            warnings.append('OFF_REGULAR_SESSION_GRID')
        for day in sorted(set(stamps.date)):
            session, issues = session_coverage(stamps[stamps.date == day], period, now, item, requested_start)
            sessions.append(session)
            warnings.extend(issue for issue in issues if issue not in warnings)
    research_notes = ['BELOW_200_BAR_RESEARCH_BASELINE'] if len(frame) < 200 else []
    quality = dict(rows=len(frame), first=stamps[0].isoformat(), last=stamps[-1].isoformat(),
        timezone=str(stamps.tz), requested_start=requested_start.isoformat() if requested_start is not None else None,
        zero_volume=int((frame['volume'] == 0).sum()), sessions=sessions,
        coverage_scope='Observed dates only; holidays and special sessions not certified')
    return dict(rows=len(frame), first=quality['first'], last=quality['last'],
        timezone=quality['timezone'], oi_available='oi' in frame,
        instrument={k:item.get(k) for k in ('id','segment','instrument','kind','expiry','strike','side')},
        returned_quality=quality, download_quality=download_quality or {},
        warnings=warnings + research_notes, quality_warnings=warnings, research_notes=research_notes,
        strategy_readiness='NOT CERTIFIED', research_baseline_bars=200, research_baseline_met=len(frame)>=200)
