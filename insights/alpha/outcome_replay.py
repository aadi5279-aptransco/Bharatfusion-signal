"""Historical five-minute cash outcomes. Candidate generation only sees closed prefixes."""
from collections import Counter
from dataclasses import asdict, replace
from datetime import time, timedelta
from math import isclose
from statistics import mean

from patterns import Bar, Context, PatternConfig, scan
from patterns.engine import closed_bars
from patterns.math import atr_series
from insights.alpha.cash_costs import TARIFF
from insights.alpha.readiness import timestamp
from insights.alpha.research import Candidate, LabelConfig, label, money

VERSION = 'nse-cash-pattern-replay-v1'
QUANTITY = 100
EXIT_BY = time(15, 5)
PATTERNS = PatternConfig()
LABELS = LabelConfig(round_barriers=True, require_traded_fills=True)


def settings(day=None):
    from insights.alpha.tariff_book import dated
    tariff=dated(day) if day else TARIFF
    return dict(version=VERSION, pattern_config=asdict(PATTERNS), quantity=QUANTITY,
                stop_atr=LABELS.stop_atr, target_atr=LABELS.target_atr, horizon_bars=LABELS.horizon,
                max_volume_fraction=LABELS.max_participation, base_slippage_bps=LABELS.base_slippage_bps,
                impact_bps=LABELS.impact_bps, exit_by_ist=EXIT_BY.isoformat(timespec='minutes'),
                tariff=tariff.version, entry='NEXT_BAR_OPEN', same_bar='STOP_FIRST', warmup='SESSION_ONLY',
                snap_barriers=LABELS.round_barriers, require_traded_fills=LABELS.require_traded_fills)


def replay_bars(rows, day, rules, close_ist):
    opening = timestamp(day+'T09:15:00+05:30')
    end = timestamp(day+'T'+close_ist+':00+05:30')
    step = timedelta(minutes=5)
    if close_ist not in ('15:15','15:30') or len(rows) != (end-opening)//step:
        raise ValueError('The saved session needs a complete verified continuous trading grid.')
    bars = []
    for i, row in enumerate(rows):
        start, closed = timestamp(row['time']), timestamp(row['closed_at'])
        if start != opening+i*step or closed != start+step or row['volume'] <= 0:
            raise ValueError('The saved candles have a gap, duplicate or unusable volume.')
        tick = rules['tick']
        if any(not isclose(row[k]/tick,round(row[k]/tick),rel_tol=0,abs_tol=1e-4)
               for k in ('open','high','low','close')):
            raise ValueError('Saved prices are off the dated NSE tick grid.')
        touched = row['low'] <= rules['lower'] or row['high'] >= rules['upper']
        bars.append(Bar(start, closed, row['open'], row['high'], row['low'], row['close'],
                        row['volume'], circuit_locked=touched))
    return closed_bars(tuple(bars), '5m', end)


def candidates(bars, tick):
    """Group all fresh, confirmed, directional patterns at each distinct decision time."""
    ctx = Context(tick_size=tick)
    for i, bar in enumerate(bars):
        prefix = bars[:i+1]
        fresh = [p for p in scan(prefix, '5m', bar.closed_at, PATTERNS, ctx)
                 if p.confirmed and p.direction in ('BUY','SELL') and p.available_at == bar.closed_at]
        if not fresh:
            continue
        directions = {p.direction for p in fresh}
        yield i, dict(known_at=bar.closed_at.isoformat(), patterns=sorted({p.pattern for p in fresh}),
                      direction=next(iter(directions)) if len(directions)==1 else 'CONFLICT',
                      rule_score=max(p.score for p in fresh))


def simulate(bars, rules, *, signals=None, quantity=QUANTITY, config=LABELS, entry_delay_bars=0):
    from insights.alpha.tariff_book import dated
    tariff = dated(bars[0].time.date())
    tick, lot = rules['tick'], rules['lot']
    if type(quantity) is not int or quantity <= 0 or quantity % lot:
        raise ValueError('The simulated share quantity must be divisible by the dated board lot.')
    if type(entry_delay_bars) is not int or entry_delay_bars not in (0, 1):
        raise ValueError('Use the next open or one additional five-minute bar of entry delay.')
    busy_until = None
    rows = []
    counts = Counter()
    sequence = candidates(bars, tick) if signals is None else signals
    for i, decision in sequence:
        item = dict(decision)
        signal = bars[i].closed_at
        final_close = signal.replace(hour=EXIT_BY.hour, minute=EXIT_BY.minute, second=0, microsecond=0)
        fill_clock = signal + timedelta(minutes=5*entry_delay_bars)
        remaining = (final_close-fill_clock)//timedelta(minutes=5)
        if item['direction']=='CONFLICT':
            state = 'OPPOSITE_SIGNALS'
        elif remaining < 1:
            state = 'AFTER_ENTRY_WINDOW'
        elif busy_until is not None and signal < busy_until:
            state = 'POSITION_OVERLAP'
        else:
            prefix = bars[:i+1]
            atr = atr_series(prefix, PATTERNS.atr_period)[-1]
            side = 1 if item['direction']=='BUY' else -1
            # A delayed order keeps the original signal, ATR and known volume.
            candidate = Candidate(item['known_at'], fill_clock, side, atr, quantity, tick,
                                  mean(b.volume for b in prefix[-PATTERNS.volume_period:]), True, lot)
            horizon = min(remaining, config.horizon)
            first = i + 1 + entry_delay_bars
            result = label(candidate, bars[first:first+horizon], tariff, final_close, replace(config, horizon=horizon))
            state = result['status']
            if state == 'RESOLVED' and not all(rules['lower'] < result[k] < rules['upper'] for k in ('entry','exit')):
                state = 'OPERATING_RANGE_REVIEW'
            if state == 'RESOLVED':
                item.update(result)
                fees = money(result['fees']['entry']['total']+result['fees']['exit']['total'])
                gross = money(side*(result['exit']-result['entry'])*quantity)
                item.update(fees_inr=fees, net_inr=money(gross-fees), gross_inr=gross, quantity=quantity)
                busy_until = timestamp(result['end'])
            elif state != 'REJECTED_CAPACITY':
                # Unknown exit: reserve its whole possible window rather than reuse the position.
                busy_until = fill_clock+timedelta(minutes=5*horizon)
        item['status'] = state
        counts[state] += 1
        rows.append(item)
    resolved = [r for r in rows if r['status']=='RESOLVED']
    return dict(status='REPLAY_COMPLETE', confirmed_closes=len(rows), resolved=len(resolved),
                counts=dict(counts), outcomes=rows,
                exits=dict(Counter(r['outcome'] for r in resolved)),
                net_inr=money(sum(r['net_inr'] for r in resolved)) if resolved else None)
