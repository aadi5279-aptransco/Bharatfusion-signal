"""Read-only coverage diagnostics for immutable 5-minute snapshots.

Weekday grids are hypothetical regular sessions, NOT exchange-calendar evidence.
No result from this module approves training or changes the saved snapshot.
"""
from datetime import datetime, timedelta
from insights.config import IST
from insights.alpha.calendar import published_holiday, SOURCE
from insights.alpha.sessions import cash_session_bounds

def timestamp(value):
    t = datetime.fromisoformat(value)
    if t.tzinfo is None or t.utcoffset() is None:
        raise ValueError('Snapshot timestamps must be timezone-aware')
    return t.astimezone(IST)

def assess(payload):
    manifest = payload['manifest']
    if manifest.get('timeframe') != '5m':
        raise ValueError('Readiness supports 5-minute snapshots only')
    end = timestamp(manifest['as_of'])
    days = manifest['requested_days']
    if type(days) is not int or not 1 <= days <= 30:
        raise ValueError('Invalid snapshot window')
    start = end - timedelta(days=days)
    actual = {timestamp(row['time']) for row in payload['rows']}
    sessions = []
    day = start.replace(hour=0, minute=0, second=0, microsecond=0)
    while day.date() <= end.date():
        if published_holiday(manifest.get('instrument', {}), day.date()):
            count = sum(t.date() == day.date() for t in actual)
            sessions.append({'date': day.date().isoformat(), 'expected_regular_bars': 0,
                             'present': count, 'missing_regular_bars': 0,
                             'first_missing': None, 'last_missing': None,
                             'missing_before_first': None, 'missing_after_last': None,
                             'classification': 'HOLIDAY_DATA_CONFLICT' if count else 'VERIFIED_HOLIDAY',
                             'calendar_source': SOURCE})
        elif day.weekday() < 5:
            opening = day.replace(hour=9, minute=15)
            close_min, close_max, session_status, session_source = cash_session_bounds(manifest.get('instrument', {}), day.date())
            grid = [opening + timedelta(minutes=5*i) for i in range((close_min-555)//5)]
            conditional = [opening + timedelta(minutes=5*i) for i in range((close_min-555)//5, (close_max-555)//5)]
            conditional = [t for t in conditional if t >= start and t+timedelta(minutes=5) <= end]
            expected = [t for t in grid if t >= start and t+timedelta(minutes=5) <= end]
            if expected or conditional:
                present = sorted(t for t in expected if t in actual)
                missing = [t for t in expected if t not in actual]
                observed = bool(present)
                sessions.append({
                    'date': day.date().isoformat(), 'expected_regular_bars': len(expected),
                    'expected_regular_bars_max': len(expected)+len(conditional),
                    'session_status': session_status, 'session_source': session_source,
                    'repair_close_minute': close_min,
                    'conditional_bars': len(conditional),
                    'conditional_present': sum(t in actual for t in conditional),
                    'present': len(present), 'missing_regular_bars': len(missing),
                    'first_missing': missing[0].isoformat() if missing else None,
                    'last_missing': missing[-1].isoformat() if missing else None,
                    'missing_before_first': sum(t < present[0] for t in missing) if observed else None,
                    'missing_after_last': sum(t > present[-1] for t in missing) if observed else None,
                    'classification': ('OBSERVED_SESSION_GAPS' if missing else
                                       'SESSION_ELIGIBILITY_UNVERIFIED' if conditional else 'OBSERVED_GRID_COMPLETE')
                                      if observed else 'NO_ROWS_CALENDAR_UNVERIFIED',
                })
        day += timedelta(days=1)
    session_uncertain = any(s.get('conditional_bars', 0) for s in sessions)
    known_gaps = sum(s['missing_regular_bars'] for s in sessions if s['present'])
    unobserved = [s['date'] for s in sessions if not s['present'] and s['classification'] != 'VERIFIED_HOLIDAY']
    holiday_conflict = any(s['classification'] == 'HOLIDAY_DATA_CONFLICT' for s in sessions)
    repair_conflict = bool(manifest.get('repair', {}).get('conflicts', 0) or manifest.get('repair', {}).get('prior_conflicts', 0))
    reasons = list(manifest.get('blockers', []))
    if session_uncertain:
        reasons.append('Dated CAS eligibility is unavailable: 15:15-15:30 intervals are conditional, not confirmed missing candles. Repair excludes them; auction prints are not continuous bars.')
    if holiday_conflict: reasons.append('Rows present on a published NSE equity holiday')
    if repair_conflict: reasons.append('Fresh source disagrees with saved or alternate-interval candles; inspect repair report')
    if known_gaps:
        reasons.append(f'{known_gaps} regular-grid candles absent within observed sessions')
    if unobserved:
        reasons.append('Whole weekdays without rows require holiday/session/source verification')
    if payload.get('quarantine'):
        reasons.append('Quarantined rows need review')
    reasons.append('Calendar and point-in-time provenance must be independently verified')
    return {
        'version': 'readiness-v2-cas-bounds', 'status': 'COVERAGE_REVIEW' if known_gaps or unobserved or holiday_conflict or repair_conflict or payload.get('quarantine') else 'SESSION_REVIEW' if session_uncertain else 'PROVENANCE_REVIEW',
        'training_ready': False, 'session_eligibility_required': session_uncertain, 'evaluated_as_of': end.isoformat(),
        'missing_in_observed_sessions': known_gaps,
        'weekdays_without_rows': unobserved, 'sessions': sessions,
        'reasons': list(dict.fromkeys(reasons)),
        'scope': 'NSE cash grids are date-aware. Between 3 August and 6 December 2026, 72-75 full-session bars are possible; dated CAS eligibility is required to choose. Published NSE equity 2026 closures are excluded. Other calendars and special sessions remain unverified. Audit is as of snapshot capture, not current time.',
    }
