"""Closed-bar readings and historical simulations using the supplied Market Lab rules."""
import math

import numpy as np

from . import features, smc, swing
from .strategies import STRATEGIES

VCP = "VCP tightening break"
DEFAULT_EXIT = "rr3_40"
EXIT_LABELS = {"rr3_40": "3R or 40 sessions", "rr2_20": "2R or 20 sessions", "trail3": "3 ATR trail",
               "ema20": "EMA20 close", "time5": "5 sessions", "time10": "10 sessions", "mr5": "Mean reversion to SMA5"}
WARMUP = 260


def levels(entry, stop, sign=1):
    risk = (entry - stop) * sign
    if not all(map(math.isfinite, (entry, stop, risk))) or min(entry, stop, risk) <= 0 or risk > entry * .25:
        return None
    return {"entry": round(entry, 2), "stop": round(stop, 2),
            "t1": round(entry + sign * 2 * risk, 2), "t2": round(entry + sign * 3 * risk, 2)}


def swing_input(daily, benchmark):
    data = daily[daily.volume > 0]
    if len(data) < WARMUP:
        raise ValueError("At least 260 completed daily bars with traded volume are required")
    return swing.features(data, swing.nifty_table(benchmark))


def admissible(name, values, active, i):
    return bool(active[i]) and (name != VCP or bool(values["mkt_up"][i]))


def radar(f):
    result = []
    i = f["n"] - 1
    for name, (fn, _) in swing.STRATS.items():
        active, stops = fn(f)
        if admissible(name, f, active, i):
            plan = levels(float(f["c"][i]), float(stops[i]))
            if plan:
                result.append({"strategy": name, "state": "Triggered", "as_of": str(f["date"][i]),
                               "basis": "Signal close reference. Recalculate risk at the next open.", **plan})
    if not any(row["strategy"] == VCP for row in result):
        high, low = max(f["h"][-10:]), min(f["l"][-10:])
        atr, price = f["atr"][i], f["c"][i]
        if (f["mkt_up"][i] and f["uptrend"][i] and price >= .92 * f["hh252"][i]
                and high - low < 3.6 * atr):
            plan = levels(float(high), float(low - .3 * atr))
            if plan:
                result.append({"strategy": VCP, "state": "Forming", "as_of": str(f["date"][i]),
                               "basis": "Requires a close above the range high and volume above 1.3× its prior 50-day mean.", **plan})
    return result


def replay(f, name, mode):
    fn, kind = swing.STRATS[name]
    if mode == "mr5" and kind != "mr":
        return []
    signal, stops = fn(f)
    busy, result = -1, []
    # The supplied engine excludes split-like discontinuities around a simulated fill.
    suspect = np.abs(np.nan_to_num(f["chg"])) > 35
    for i in np.flatnonzero(signal):
        j = i + 1
        if i < WARMUP - 1 or j <= busy or j >= f["n"] or not admissible(name, f, signal, i):
            continue
        entry, stop = float(f["o"][j]), float(stops[i])
        plan = levels(entry, stop)
        if not plan or suspect[max(i - 5, 0):j + 1].any():
            continue
        end, price = swing.follow(f, j, stop, mode)
        if price is None:
            break
        busy = end
        if suspect[j:end + 1].any():
            continue
        net = (price - entry) / entry - swing.COST
        result.append({"date": str(f["date"][j]), "signal_date": str(f["date"][i]), "end": str(f["date"][end]),
                       **plan, "exit": round(float(price), 2), "net_pct": round(net * 100, 4),
                       "net_r": round(net * entry / (entry - stop), 4)})
    return result


def chart_read(data, tf, daily=None):
    visible = data.tail(360)
    read = smc.read(visible, 2 if tf in ("1m", "3m", "5m") else 3, daily, tf) if len(visible) >= 30 else None
    out = [{"time": int(t.timestamp()), "open": r.open, "high": r.high, "low": r.low, "close": r.close}
           for t, r in visible.iterrows()]
    return {"candles": out, "read": read, "as_of": data.index[-1].isoformat(), "rows": len(data)}


def intraday_signals(data, daily, benchmark):
    if len(data) < 60:
        return []
    context = None
    if benchmark is not None and len(benchmark) >= 60:
        context = features.index_context(features.build(benchmark, None, 5))
    found = []
    for side in (1, -1):
        bars = data if side == 1 else features.mirror(data)
        d = daily if side == 1 else features.mirror(daily)
        f = features.build(bars, d, 5, index_feat=context, sign=side)
        i = len(bars) - 1
        # The upload's signal window and daily/intraday trend filters apply at the observed close.
        volume_ok = not np.isfinite(f["vwap"][i]) or f["c"][i] > f["vwap"][i]
        if not 560 <= f["mins"][i] <= 870 or not (f["dup"][i] and volume_ok and f["ema21"][i] > f["ema50"][i]):
            continue
        for name, rule in STRATEGIES.items():
            active, stops = rule(f)
            if active[i]:
                plan = levels(float(data.close.iloc[-1]), side * float(stops[i]), side)
                if plan:
                    found.append({"strategy": name, "state": "BUY" if side == 1 else "SELL",
                                  "as_of": data.index[-1].isoformat(), "basis": "Completed 5-minute close reference", **plan})
    return found
