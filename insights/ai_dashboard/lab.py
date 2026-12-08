"""One explicit, cancellable simulation per installation process."""
import json
import logging
import os
import threading
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from insights.config import IST
from . import analysis, market, swing


def stamp():
    return datetime.now(IST).isoformat(timespec="seconds")


def save_report(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent, suffix=".tmp", delete=False) as f:
        try:
            json.dump(value, f, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            Path(f.name).unlink(missing_ok=True)
            raise
    try:
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


class SwingLab:
    def __init__(self, root, history, symbols):
        self.path = Path(root) / "ai_dashboard" / "last-swing-report.json"
        self.history = history
        self.symbols = symbols
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.job = {"state": "Idle"}
        self.thread = None

    def status(self):
        with self.lock:
            job = dict(self.job)
        try:
            report = json.loads(self.path.read_text(encoding="utf8")) if self.path.is_file() else None
        except (OSError, ValueError):
            report = None
            job["storage_warning"] = "The saved report could not be read"
        return {"job": job, "report": report, "strategies": list(swing.STRATS),
                "exits": analysis.EXIT_LABELS, "cost_pct": round(swing.COST * 100, 4)}

    def start(self, scope, ticker, mode):
        if scope not in ("symbol", "universe") or mode not in analysis.EXIT_LABELS:
            raise ValueError("Choose a valid scope and exit rule")
        ticker = market.symbol(ticker)
        if scope == "symbol" and ticker in market.INDICES:
            raise ValueError("The swing study requires a stock with daily traded volume")
        with self.lock:
            if self.thread and self.thread.is_alive():
                return False
            self.cancel.clear()
            self.job = {"state": "Running", "scope": scope, "symbol": ticker if scope == "symbol" else None,
                        "mode": mode, "started": stamp(), "processed": 0, "total": None, "failed": 0}
            self.thread = threading.Thread(target=self._run, args=(scope, ticker, mode), daemon=True, name="AiDashboardSwing")
            self.thread.start()
            return True

    def update(self, **fields):
        with self.lock:
            self.job.update(fields)

    def _run(self, scope, ticker, mode):
        try:
            tickers = [ticker] if scope == "symbol" else sorted(self.symbols())
            if not tickers:
                raise market.SourceError("NSE supplied no universe")
            self.update(total=len(tickers))
            bench = self.history("NIFTY", "1d")
            stats, setups, failed, profiles = defaultdict(lambda: [0, 0, 0.0]), [], [], []
            oldest = newest = None
            for n, sym in enumerate(tickers):
                if self.cancel.is_set():
                    self.update(state="Cancelled")
                    return
                self.update(current=sym)
                try:
                    df = self.history(sym, "1d")
                    f = analysis.swing_input(df, bench)
                    dates = f["date"]
                    oldest = min(oldest, str(dates[0])) if oldest else str(dates[0])
                    newest = max(newest or "", str(dates[-1]))
                    setups.extend(dict(symbol=sym, **row) for row in analysis.radar(f))
                    for name in swing.STRATS:
                        trades = analysis.replay(f, name, mode)
                        if trades:
                            acc = stats[name]
                            acc[0] += len(trades)
                            acc[1] += sum(trade["net_r"] > 0 for trade in trades)
                            acc[2] += sum(trade["net_r"] for trade in trades)
                            if name == analysis.VCP:
                                profiles.append({"symbol": sym, "trades": len(trades),
                                                 "mean_r": round(sum(t["net_r"] for t in trades) / len(trades), 3)})
                except (ValueError, market.SourceError) as exc:
                    failed.append({"symbol": sym, "reason": str(exc)[:130]})
                self.update(processed=n + 1, failed=len(failed))
                if scope == "universe" and n + 1 < len(tickers) and self.cancel.wait(.25):
                    self.update(state="Cancelled")
                    return
            if self.cancel.is_set():
                self.update(state="Cancelled")
                return
            if len(failed) == len(tickers):
                raise market.SourceError("No stocks had usable history. " + failed[0]["reason"])
            ranking = [{"strategy": name, "trades": a[0], "win_pct": round(100 * a[1] / a[0], 1),
                        "mean_r": round(a[2] / a[0], 3)} for name, a in stats.items()]
            report = {"completed": stamp(), "scope": scope, "symbol": ticker if scope == "symbol" else None, "mode": mode,
                      "covered": len(tickers) - len(failed), "requested": len(tickers),
                      "failed": failed, "first": oldest, "last": newest, "results": sorted(ranking, key=lambda x: -x["mean_r"]),
                      "radar": setups, "stock_profile": sorted(profiles, key=lambda x: -x["mean_r"])[:25]}
            save_report(self.path, report)
            self.update(state="Completed")
        except (ValueError, OSError, market.SourceError) as exc:
            self.update(state="Failed", error=str(exc)[:180])
        except Exception:
            logging.getLogger(__name__).exception("Market Lab swing simulation failed")
            self.update(state="Failed", error="The calculation stopped. Check the application log.")
