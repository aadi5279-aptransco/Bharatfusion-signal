"""The 3 PM gap-up layer: same measurements as the study, on time, restart-safe, read-only. All shares are made up."""
from contextlib import closing
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from insights import gap_finder, gap_rule, gap_study as study
from insights.config import IST
from insights.data_layer.transport import ALLOWED, DataError
from insights.gap_finder import GapFinder

HOLIDAYS=set()
DAY=date(2026,12,9)           # A Wednesday.


def sessions(last, count):
    out=[];d=last
    while len(out)<count:
        if gap_finder.trading(d,HOLIDAYS): out.append(d)
        d-=timedelta(days=1)
    return out[::-1]


class Market:
    """Forty-one invented shares with consistent five-minute and daily candles, served the way Dhan serves them."""
    def __init__(self, root, count=41, last=date(2026,12,11)):
        rng=np.random.default_rng(4);self.days=sessions(last,330);self.now=None;self.calls=[];self.split=set();self.locked=set();self.fail=set()
        self.master=SimpleNamespace(path=Path(root)/'dhan_data.sqlite');self.five={};self.daily={}
        slots=[(9*60+15+5*k) for k in range(75)]
        for n in range(count):
            key=str(1000+n);n5=len(self.days)*75;move=rng.normal(0,.0016,n5)
            move[::75]+=rng.normal(0,.008,len(self.days));c=200*np.exp(np.cumsum(move));o=np.r_[200,c[:-1]];o[::75]=c[::75]*np.exp(-rng.normal(0,.001,len(self.days)))
            h=np.maximum(o,c)*(1+rng.random(n5)*.001);l=np.minimum(o,c)*(1-rng.random(n5)*.001);v=rng.integers(8000,40000,n5).astype(float)
            idx=pd.DatetimeIndex([pd.Timestamp(d,tz=IST)+pd.Timedelta(minutes=m) for d in self.days for m in slots])
            f=pd.DataFrame(dict(open=o,high=h,low=l,close=c,volume=v),index=idx);self.five[key]=f
            g=f.groupby(f.index.strftime('%Y-%m-%d'));self.daily[key]=g.agg(dict(open='first',high='max',low='min',close='last',volume='sum'))
        rows=[('NSE','E',k,'INE'+k,'EQUITY','SHARE'+k,'Share '+k,'EQ','N') for k in self.five]+[('NSE','E','9','INE9','EQUITY','TRADE2TRADE','x','BE','N')]
        csv=pd.DataFrame(rows,columns=['EXCH_ID','SEGMENT','SECURITY_ID','ISIN','INSTRUMENT','UNDERLYING_SYMBOL','SYMBOL_NAME','SERIES','ASM_GSM_FLAG']).to_csv(index=False).encode()
        with closing(sqlite3.connect(self.master.path)) as db:
            db.execute('CREATE TABLE instrument_master(id INTEGER, csv BLOB)');db.execute('INSERT INTO instrument_master VALUES(1,?)',(csv,));db.commit()
        self.transport=self

    def configured(self): return True

    def seen(self, key):
        f=self.five[key];return f[(f.index+pd.Timedelta(minutes=5)<=self.now)&(f.index.date==self.now.date())]

    def request(self, method, path, body):
        assert (method,path) in ALLOWED
        self.calls.append(path)
        if path in self.fail: raise DataError('down',code='CONNECTION_UNAVAILABLE')
        if path=='/marketfeed/quote':
            out={}
            for i in body['NSE_EQ']:
                f=self.seen(str(i))
                if not len(f): continue
                before=self.daily[str(i)];prev=float(before[before.index<self.now.date().isoformat()].close.iloc[-1])
                last=float(f.close.iloc[-1]);typical=(f.high+f.low+f.close)/3
                out[str(i)]=dict(last_price=last,average_price=float((typical*f.volume).sum()/f.volume.sum()),volume=float(f.volume.sum()),
                    upper_circuit_limit=last if str(i) in self.locked else prev*1.2,
                    ohlc=dict(open=float(f.open.iloc[0]),high=float(f.high.max()),low=float(f.low.min()),close=prev/2 if str(i) in self.split else prev))
            return dict(status='success',data=dict(NSE_EQ=out))
        key=body['securityId']
        if path=='/charts/historical':
            d=self.daily[key];d=d[(d.index>=body['fromDate'])&(d.index<body['toDate'])]
            # Dhan has only finished sessions.
            d=d[d.index<(self.now.date()+timedelta(days=self.now.hour>=18)).isoformat()]
            stamps=[int(pd.Timestamp(x,tz=IST).timestamp()) for x in d.index]
        else:
            d=self.seen(key);stamps=[int(x.timestamp()) for x in d.index]
        return dict({k:d[k].tolist() for k in ('open','high','low','close','volume')},timestamp=stamps)


class GapFinderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder=tempfile.TemporaryDirectory();cls.market=Market(cls.folder.name)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def setUp(self):
        m=self.market;m.split=set();m.locked=set();m.fail=set();m.calls=[]
        self.root=tempfile.TemporaryDirectory();self.addCleanup(self.root.cleanup)
        patcher=patch.object(study,'MIN_TURNOVER',1e6);patcher.start();self.addCleanup(patcher.stop)

    def at(self, finder, clock, day=DAY):
        h,m=map(int,clock.split(':'));self.market.now=datetime(day.year,day.month,day.day,h,m,5,tzinfo=IST)
        return finder.tick(self.market.now)

    def finder(self):
        return GapFinder(self.market,self.root.name,lambda: HOLIDAYS)

    def afternoon(self, finder, day=DAY):
        return [self.at(finder,c,day) for c in ('08:00','12:00','13:50','14:50')]

    def test_list_is_published_before_three_with_few_requests(self):
        f=self.finder();self.assertEqual(self.afternoon(f),['history',gap_finder.NOON,gap_finder.HOUR,'list'])
        view=f.view(self.market.now);rows=view['current']['rows']
        self.assertEqual(len(rows),10);self.assertFalse(view['current']['limited'])
        self.assertLess(datetime.fromisoformat(view['current']['asof']).strftime('%H:%M'),'15:00')
        self.assertEqual(self.market.calls.count('/marketfeed/quote'),3)
        self.assertNotIn('TRADE2TRADE',{r['symbol'] for r in rows})
        json.dumps(view,allow_nan=False)
        self.assertIsNone(self.at(f,'14:51'))                       # Once a day.

    def test_live_measurements_equal_the_study(self):
        f=self.finder();self.afternoon(f);m=self.market
        quotes=f.quotes(list(f.base.index));_,live=gap_finder.features(f.base,quotes,f.snaps,1)
        for key in list(m.five)[:12]:
            snap=study.day_rows(m.five[key]).loc[[DAY.isoformat()]]
            hist=study.history_features(m.daily[key]).loc[[DAY.isoformat()]]
            want=study.snapshot_features(snap.join(hist)).iloc[0]
            for name in want.index:
                self.assertAlmostEqual(float(live.loc[key,name]),float(want[name]),places=6,msg=name)

    def test_shares_nobody_can_buy_or_whose_price_base_changed_are_left_out(self):
        f=self.finder();self.afternoon(f);first=[r['id'] for r in f.view(self.market.now)['current']['rows']]
        self.market.locked={first[0]};self.market.split={first[1]}
        g=self.finder();(Path(self.root.name)/'gap_finder'/g.day_file(DAY)).unlink();self.afternoon(g)
        now=g.view(self.market.now)['current'];ids=[r['id'] for r in now['rows']]
        self.assertNotIn(first[0],ids);self.assertNotIn(first[1],ids);self.assertEqual(now['changed'],1)

    def test_unfamiliar_previous_close_does_not_empty_the_list(self):
        f=self.finder();self.market.split=set(self.market.five);self.afternoon(f)
        now=f.view(self.market.now)['current'];self.assertEqual((len(now['rows']),now['changed']),(10,0))

    def test_ranking_is_the_frozen_model_and_explains_itself(self):
        self.assertEqual(gap_rule.model().num_trees(),250)
        with tempfile.TemporaryDirectory() as d:
            changed=Path(d)/'m.txt';changed.write_text('other','utf-8')
            with self.assertRaises(ValueError): study.load_model(changed,gap_rule.MODEL)
            windows=Path(d)/'w.txt';windows.write_bytes(Path(gap_rule.__file__).with_name('gap_model.txt').read_bytes().replace(b'\r\n',b'\n').replace(b'\n',b'\r\n'))   # Git may already have converted it.
            self.assertEqual(study.load_model(windows,gap_rule.MODEL).num_trees(),250)     # A copy with Windows line endings still loads.
        calm=pd.Series({k:0. for k in study.FEATURES})
        self.assertEqual(len(gap_rule.reasons(calm)),1)
        busy=calm.copy();busy[['gap_today','chg','rvol','atr_pct']]=[.021,.064,np.log(3.2),.05]
        self.assertEqual(gap_rule.reasons(busy),['Opened 2.1% higher today','Up 6.4% today','3.2× a full day’s usual volume'])
        self.assertIn('not a trading strategy',gap_rule.TESTED['summary'])

    def test_prices_survive_a_restart(self):
        a=self.finder();[self.at(a,c) for c in ('08:00','12:00','13:50')]
        b=self.finder();self.at(b,'14:20');self.at(b,'14:50')
        self.assertFalse(b.view(self.market.now)['current']['limited'])

    def test_late_start_reads_the_afternoon_for_the_best_candidates_only(self):
        f=self.finder();self.at(f,'14:10');self.assertEqual(self.at(f,'14:50'),'list')
        self.assertTrue(f.view(self.market.now)['current']['limited'])
        self.assertLessEqual(self.market.calls.count('/charts/intraday'),60)
        full=self.finder();(Path(self.root.name)/'gap_finder'/f.day_file(DAY)).unlink();self.afternoon(full)
        one,two=({r['id']:r['last_hour'] for r in x.view(self.market.now)['current']['rows']} for x in (f,full))
        for i in set(one)&set(two): self.assertAlmostEqual(one[i],two[i],places=4)

    def test_too_late_says_so(self):
        f=self.finder();self.assertIsNone(self.at(f,'14:40'));self.assertIn('Not ready today',f.status)

    def test_evening_records_gainers_and_how_the_list_opened(self):
        f=self.finder();self.afternoon(f);listed=[r['id'] for r in f.view(self.market.now)['current']['rows']]
        self.at(f,'18:05',DAY);self.at(f,'18:05',date(2026,12,10))
        view=f.view(self.market.now);top=view['days'][0];m=self.market
        self.assertEqual((top['day'],top['before']),('2026-12-10','2026-12-09'))
        gain={k:d.close['2026-12-10']/d.close['2026-12-09']-1 for k,d in m.daily.items()}
        best=sorted(gain,key=gain.get,reverse=True)[:10]
        self.assertEqual([g['id'] for g in top['gainers']],best)
        self.assertIsNotNone(top['gainers'][0]['before'])
        self.assertEqual([g['listed'] is not None for g in top['gainers']],[i in listed for i in best])
        done=view['previous'];self.assertEqual(done['settled'],'2026-12-10')
        r=done['rows'][0];self.assertAlmostEqual(r['opened'],m.daily[r['id']].open['2026-12-10']/r['price']-1,places=3)
        prices={k:round(float(d.close[(d.index.date==DAY)&(d.index.hour*60+d.index.minute<890)].iloc[-1]),2) for k,d in m.five.items()}
        self.assertAlmostEqual(done['others_opened'],np.mean([m.daily[k].open['2026-12-10']/v-1 for k,v in prices.items()]),places=4)
        self.assertEqual(view['live']['lists'],1);self.assertEqual(view['live']['shares'],10);self.assertEqual(view['replay']['lists'],0)
        self.assertEqual(len(view['days']),gap_finder.SESSIONS)

    def test_one_hour_diwali_session_is_not_a_trading_day_in_the_record(self):
        f=self.finder();f.names={}
        days=['2026-11-05','2026-11-06','2026-11-08','2026-11-09']
        d=pd.DataFrame(dict(open=[100,101,103,104.],high=[101,102,104,111.],close=[100,102,103,110.],turnover=[1e9]*4),index=days)
        f.record({'1':d,'2':d*1.0})
        rows=f.read('month.json');self.assertEqual([(r['before'],r['day']) for r in rows],[('2026-11-05','2026-11-06'),('2026-11-06','2026-11-09')])
        self.assertAlmostEqual(rows[-1]['gainers'][0]['gain'],110/102-1,places=4)

    def test_outage_retries_and_does_not_publish_a_partial_list(self):
        f=self.finder();[self.at(f,c) for c in ('08:00','12:00','13:50')]
        self.market.fail={'/marketfeed/quote'}
        with self.assertRaises(DataError): self.at(f,'14:50')
        self.assertIsNone(f.view(self.market.now)['current'])
        self.market.fail=set();self.assertEqual(self.at(f,'14:51'),'list')

    def test_unpublished_session_costs_one_request(self):
        f=self.finder();m=self.market;m.now=datetime(2026,12,9,18,5,tzinfo=IST);original=m.daily
        m.daily={k:d[d.index<'2026-12-09'] for k,d in original.items()}
        try: f.tick(m.now)
        finally: m.daily=original
        self.assertIn('Waiting for Dhan',f.status);self.assertLessEqual(len(m.calls),3);self.assertIsNone(f.base)

    def test_existing_btst_candidates_only_gain_a_note(self):
        f=self.finder();self.afternoon(f);listed=f.view(self.market.now)['current']['rows'][2]
        before=dict(status='s',candidates=[dict(symbol='A',instrument_id=int(listed['id']),research_score=61,entry=10),dict(symbol='B',instrument_id=1)],confirmed=[])
        after=f.mark(before,self.market.now)
        self.assertEqual(after['candidates'],[dict(before['candidates'][0],gap_rank=3),before['candidates'][1]])
        self.assertEqual(f.mark(before,self.market.now+timedelta(days=1)),before)

    def test_evening_update_skips_shares_that_hardly_trade(self):
        m=self.market;key='1030';original=m.daily[key];m.daily[key]=original.assign(volume=original.volume/10000)
        try:
            f=self.finder();self.at(f,'08:00');self.assertEqual(m.calls.count('/charts/historical'),41);self.assertNotIn(key,f.base.index)
            m.calls=[];self.at(f,'18:05');self.assertEqual(f.base_day,date(2026,12,10));self.assertEqual(m.calls.count('/charts/historical'),40)
        finally: m.daily[key]=original

    def test_closed_day_and_missing_calendar_do_nothing(self):
        f=self.finder();self.at(f,'08:00',date(2026,12,12));self.assertEqual(f.base_day,date(2026,12,14))
        self.assertIsNone(self.at(f,'14:50',date(2026,12,12)))
        self.assertIsNone(GapFinder(self.market,self.root.name,lambda: None).tick(self.market.now))


if __name__=='__main__':
    unittest.main()