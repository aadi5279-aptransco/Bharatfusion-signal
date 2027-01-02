"""Offline replay, actual Flask routes and the Windows-safe report lifecycle."""
import tempfile
import unittest
from pathlib import Path
from threading import Event, Thread
from unittest.mock import patch

import numpy as np
import pandas as pd
from flask import Flask
from types import SimpleNamespace

from insights.ai_dashboard import analysis, api, features, market, smc, structure, swing
from insights.ai_dashboard.cache import Cache
from insights.ai_dashboard.lab import SwingLab
from insights.ai_dashboard.service import Dashboard
from insights.config import IST


def history(count=570):
    dates = pd.bdate_range("2023-01-02", periods=count, tz=IST)
    t = np.arange(count, dtype=float)
    close = 120 + t * .18 + np.sin(t / 5) * 4
    return pd.DataFrame(dict(open=close-.15, high=close+1, low=close-1, close=close,
                             volume=1e6 + (t % 15)*1e5), index=dates)


def quote(sym, pct):
    return {"symbol":sym, "name":sym, "from_open":pct, "last":101., "change":1.0, "sector":"Financial Services",
            "turnover_cr":3., "as_of":"08-Dec-2026 10:00:00"}


class DashboardTests(unittest.TestCase):
    def test_regular_session_candles_and_conflicting_duplicates(self):
        idx = pd.DatetimeIndex(["2026-11-20 15:10","2026-11-20 15:15","2026-12-08 09:15","2026-12-08 09:20"], tz=IST)
        stamps=[int(t.timestamp()) for t in idx]
        values={"open":[1]*4, "high":[2]*4, "low":[1]*4, "close":[2]*4, "volume":[10]*4}
        df=market.completed(values,stamps,"5m","RELIANCE",pd.Timestamp("2026-12-08 09:22",tz=IST))
        self.assertEqual(list(df.index), [idx[0],idx[2]])
        self.assertEqual(len(market.completed(values,stamps,"5m","NIFTY",pd.Timestamp("2026-12-08 09:22",tz=IST))),3)
        values["high"][1]=3
        with self.assertRaises(market.SourceError):
            market.completed(values,[stamps[0],*stamps[:1],*stamps[2:]],"5m","NIFTY",idx[-1])
        single={k:[v[-1]] for k,v in values.items()}
        self.assertTrue(market.completed(single,[stamps[-1]],"1d","RELIANCE",idx[-1]).empty)

    def test_market_watch_requires_equities_and_verified_open(self):
        body={"data":{"timestamp":"source time","data":[{"symbol":"INDEX","lastPrice":200},
            {"symbol":"RELIANCE","series":"EQ","lastPrice":110,"open":100,"previousClose":112},
            {"symbol":"INFY","series":"EQ","lastPrice":120,"open":0}]}}
        with patch.object(market,"get_json",return_value=body):
            basket=market.watch("SECURITIES IN F&O")
        self.assertEqual(set(basket["stocks"]),{"RELIANCE","INFY"})
        self.assertEqual(basket["stocks"]["RELIANCE"]["from_open"],10)
        self.assertIsNone(basket["stocks"]["INFY"]["from_open"])
        self.assertEqual(basket["as_of"],"source time")

    def test_sector_relative_and_breadth(self):
        with tempfile.TemporaryDirectory() as d:
            board=Dashboard(d)
            data={"NIFTY 50":{"today":0.,"week":2.,"month":3.},"NIFTY IT":{"today":1.,"week":4.}}
            with patch.object(market,"indices",return_value=data):
                it=next(r for r in board.sectors()["rows"] if r["name"]=="IT")
            self.assertEqual(it["today_relative"],1)
            self.assertEqual(it["week_relative"],2)
            self.assertIsNone(it["month_relative"])
            stocks={k:quote(k,p) for k,p in (("AXB",2),("ZZB",-1),("BBB",None))}
            with patch.object(market,"watch",return_value={"stocks":stocks,"as_of":"time"}), patch.object(board,"membership",return_value={}):
                tape=board.tape()
            self.assertEqual([r["symbol"] for r in tape["rows"]],["AXB","ZZB"])
            self.assertEqual((tape["up"],tape["down"],tape["covered"],tape["quoted"]),(1,1,2,3))

    def test_swings_are_confirmed_before_breaks_and_once_only(self):
        data=history().tail(120)
        sw=structure.swings(data,2)
        self.assertTrue(all(sw.confirmed_at > sw.time))
        events,_=structure.structure_events(data,sw)
        prefix=data.iloc[:-20]
        prev,_=structure.structure_events(prefix,structure.swings(prefix,2))
        pd.testing.assert_frame_equal(prev.reset_index(drop=True),events[events.time<=prefix.index[-1]].reset_index(drop=True))
        self.assertTrue({"chart","order_blocks","fvgs"}.issubset(smc.read(data)))
        flat=pd.DataFrame(100.,index=data.index,columns=data.columns)
        self.assertEqual(smc.read(flat)["bias"],"neutral")

    def test_every_swing_rule_is_prefix_stable(self):
        data=history()
        full=analysis.swing_input(data,data)
        prior=data.iloc[:-19]
        small=analysis.swing_input(prior,prior)
        self.assertEqual(len(swing.STRATS),23)
        for name,(rule,_) in swing.STRATS.items():
            with self.subTest(strategy=name):
                active,stop=rule(full)
                yesterday,old_stop=rule(small)
                np.testing.assert_array_equal(active[:len(prior)],yesterday)
                np.testing.assert_allclose(stop[:len(prior)],old_stop,equal_nan=True)
        self.assertGreater(len(analysis.STRATEGIES),30)

    def test_fill_stop_tie_gap_and_unresolved_tail(self):
        data=history()
        f=analysis.swing_input(data,data)
        idx=300
        def fired(v):
            a=np.zeros(v["n"],dtype=bool);a[idx]=True
            return a,np.full(v["n"],95.)
        f["o"][idx+1],f["l"][idx+1],f["h"][idx+1]=100,94,130
        with patch.dict(swing.STRATS,{"test":(fired,"trend")}):
            trade=analysis.replay(f,"test","rr3_40")[0]
        self.assertEqual(trade["signal_date"],str(data.index[idx].date()))
        self.assertEqual((trade["entry"],trade["stop"],trade["t1"],trade["t2"],trade["exit"]),(100,95,110,115,95))
        self.assertLess(trade["net_r"],-1.)
        f["l"][idx+1],f["h"][idx+1]=99,104
        f["o"][idx+2]=90
        self.assertEqual(swing.follow(f,idx+1,95,"rr3_40")[1],90)
        f["o"][-1], f["l"][-1], f["h"][-1]=100,98,102
        self.assertIsNone(swing.follow(f,f["n"]-1,95,"rr3_40")[1])

    def test_intraday_has_previous_daily_context_before_current_daily_exists(self):
        daily=history()
        day=daily.index[-1]+pd.offsets.BDay(1)+pd.Timedelta(hours=9,minutes=15)
        df=daily.tail(64).copy()
        df.index=pd.date_range(day,periods=64,freq="5min")
        f=features.build(df,daily,5)
        self.assertTrue(np.isfinite(f["datr_pct"][-1]))
        # Adding today's emphatically different daily close cannot change the morning reading.
        after=pd.concat([daily,pd.DataFrame(999999.,index=[day.normalize()],columns=daily.columns)])
        np.testing.assert_allclose(f["datr_pct"],features.build(df,after,5)["datr_pct"])
        self.assertIsInstance(analysis.intraday_signals(df,daily,df),list)

    def test_cache_keeps_source_time_after_failure_and_coalesces(self):
        c=Cache()
        one=c.load("x",0,lambda:{"price":3})
        def fail(): raise market.SourceError("public source offline")
        stale=c.load("x",4,fail)
        self.assertEqual(stale[:2],one[:2])
        self.assertIn("offline",stale[2])
        entered,release=Event(),Event()
        def block():
            entered.set()
            release.wait(3)
            return "value"
        t=Thread(target=lambda:c.load("other",1,block));t.start()
        try:
            self.assertTrue(entered.wait(2))
            def duplicate():
                self.fail("Coalesced reader attempted a second download")
            second=[]
            follower=Thread(target=lambda:second.append(c.load("other",10,duplicate)[0]))
            follower.start()
            release.set()
            follower.join(3)
            self.assertEqual(second,["value"])
        finally:
            release.set();t.join()

    def test_job_saved_reopen_and_failure_preserves_good_report(self):
        d=history()
        with tempfile.TemporaryDirectory() as root:
            lab=SwingLab(root,lambda *_:d,lambda:{"ABC","XYZ"})
            self.assertIsNone(lab.status()["report"])
            self.assertTrue(lab.start("universe","ABC","rr2_20"));lab.thread.join(15)
            self.assertEqual(lab.status()["job"]["state"],"Completed")
            report=lab.status()["report"]
            self.assertEqual(report["covered"],2)
            self.assertTrue(report["results"])
            self.assertEqual(SwingLab(root,None,None).status()["report"],report)
            lab.history=lambda *_: (_ for _ in ()).throw(market.SourceError("offline"))
            lab.start("symbol","ABC","rr2_20");lab.thread.join(4)
            self.assertEqual(lab.status()["job"]["state"],"Failed")
            self.assertEqual(lab.status()["report"],report)

    def test_cancel_and_duplicate_run(self):
        entered,release=Event(),Event()
        def slow(*_):
            entered.set()
            release.wait(4)
            return history()
        with tempfile.TemporaryDirectory() as root:
            lab=SwingLab(root,slow,lambda:{"ABC","XYZ"})
            self.assertTrue(lab.start("universe","ABC","time5"))
            try:
                self.assertTrue(entered.wait(2))
                self.assertFalse(lab.start("symbol","ABC","time5"))
                lab.cancel.set()
            finally:
                release.set();lab.thread.join(10)
            self.assertEqual(lab.status()["job"]["state"],"Cancelled")
            self.assertIsNone(lab.status()["report"])

    def test_routes_validate_and_only_lab_post_starts_a_job(self):
        with tempfile.TemporaryDirectory() as root:
            app=Flask(__name__);service=SimpleNamespace(root=root)
            with patch.object(market,"get",side_effect=AssertionError("unexpected download")):
                api.register(app,service,lambda:True)
                cli=app.test_client();prefix="/api/v1/market-insights/ai-dashboard/"
                self.assertFalse(hasattr(service,"ai_dashboard"))
                self.assertEqual(cli.get(prefix+"lab").get_json()["job"]["state"],"Idle")
                for path in ("chart?symbol=../&tf=1d","research?symbol=NIFTY","sector?index=unknown"):
                    self.assertEqual(cli.get(prefix+path).status_code,400)
                self.assertEqual(cli.post(prefix+"lab",json={"scope":"all"}).status_code,400)
                self.assertFalse(Path(root,"ai_dashboard").exists())

    def test_score_requires_observations_and_marks_coverage(self):
        from insights.ai_dashboard.scores import company_scores
        blank=company_scores({},[],{},{},[],None)
        self.assertIsNone(blank["total"])
        self.assertEqual(blank["covered_weight"],0)
        one=company_scores({"pe":15,"sector_pe":30},[],{},{},[],None)
        self.assertEqual((one["total"],one["covered_weight"]),(90,15))

    def test_index_quote_needs_source_timestamp(self):
        body={"chart":{"result":[{"meta":{"regularMarketPrice":250,"chartPreviousClose":200,"regularMarketTime":1796700000}}]}}
        with patch.object(market,"get_json",return_value=body):
            index=market.index_quote("SENSEX")
        self.assertEqual(index["today"],25)
        self.assertIn("+05:30",index["as_of"])
        body["chart"]["result"][0]["meta"].pop("regularMarketTime")
        with patch.object(market,"get_json",return_value=body), self.assertRaises(market.SourceError):
            market.index_quote("SENSEX")

    def test_company_filings_use_consistent_quarters(self):
        from insights.ai_dashboard import company
        with patch.object(company.universe,"quote",return_value={"name":"Test Co","pe":20,"sector_pe":30}), \
             patch.object(company.filings,"quarters",return_value=[
                 {"date":"2025-09-30","kind":"Consolidated","profit":100,"income":100},
                 {"date":"2026-09-30","kind":"Consolidated","profit":125,"income":130}]), \
             patch.object(company.filings,"balance",return_value={}), patch.object(company.filings,"macro",return_value={}), \
             patch.object(company.filings,"wiki",return_value=None), patch.object(company,"headlines",return_value=[]):
            r=company.note("TEST",{})
        self.assertEqual(r["growth"],{"income":30.,"profit":25.})
        self.assertTrue(r["strengths"])
        self.assertIn("balance",r["missing"])



class StaleTileTests(unittest.TestCase):
    def test_a_tile_left_on_yesterday_is_marked_and_its_change_withheld(self):
        from insights.ai_dashboard.service import stale_marked
        tiles = stale_marked({"NIFTY": {"last": 25565.4, "today": -.4, "as_of": "2026-12-17T09:24:00+05:30"},
                              "SENSEX": {"last": 83537.32, "today": 0., "as_of": "2026-12-16T15:42:00+05:30"},
                              "BANKNIFTY": {"warning": "Index quote unavailable"}})
        self.assertIsNone(tiles["SENSEX"]["today"])
        self.assertIn("2026-12-16", tiles["SENSEX"]["warning"])
        self.assertEqual(tiles["NIFTY"]["today"], -.4)
        self.assertNotIn("warning", tiles["NIFTY"])
        tiles = stale_marked({"NIFTY": {"today": -.4, "as_of": "2026-12-17T09:28:33+05:30"},
                              "SENSEX": {"today": -.16, "as_of": "2026-12-17T09:13:24+05:30"}})
        self.assertEqual(tiles["SENSEX"]["today"], -.16)
        self.assertIn("09:13", tiles["SENSEX"]["warning"])


if __name__ == "__main__":
    unittest.main()
