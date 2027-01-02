"""Background, non-overlapping research scans. HTTP requests read cached snapshots."""
from __future__ import annotations
import json,os,re,threading,time
from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
import pandas as pd
from insights.config import IST,ROOT,WATCHLIST,MAX_SYMBOLS,is_market_session
from insights import holidays
from insights.exchange_calendar import closures
from insights.db import Journal
from insights import tab_evidence as te
from insights.tab_integration import TabIntegration, next_day
from insights.participant_refresh import ParticipantRefresh
from insights.fii_stock_deals import FIIStockDeals
from insights.fii_holdings import FIIHoldings
from insights.stock_scanner import StockScanner
from insights.job_lock import JobLock
from insights.positional import PositionalScanner
from insights.nifty500 import Nifty500Universe
from insights.orderflow import IndexOrderFlow
from insights.qglp import QGLPResearch
from insights.smart_money.live import SmartMoney
from insights.event_center import EventCenter
from insights.gap_finder import GapFinder
from insights.triple_ema_finder import TripleEma
from insights.option_retest_finder import OptionRetest
from insights.premarket_followthrough import PremarketFollowthrough,prior_session,completed_session
from insights.liquidity_shortlist import LiquidityShortlist, key as liquidity_key
from insights.brokers.dhan import DhanReadOnly,BrokerUnavailable
from insights.indicators import index_bias
from insights.dashboard_trend import dashboard_trend
from insights import premarket_setups,fo_selection,index_premium
from insights.strategies import equity,options,futures
from insights.scanner_quality import recent_frame,recent_context
from insights import advanced_smc
from insights.strategies import swing,multibagger,momentum_query,fib_smc,fib_oi,opening_redbar,premarket,btst_closing,swing_opportunities,swing_guide
from insights import ai_rank,cycle_wave,analyse_engine,swing_gann_wave

DISCLAIMER='Rule-based research, not investment advice. Signals are not guaranteed; trading can cause significant losses. No orders are placed.'


def _norm(symbol):
    return ''.join(ch for ch in symbol.upper() if ch.isalnum())


def _holiday_set():
    """NSE's closing days of this year and the ones beside it (insights/holidays.py reads them from NSE), plus the days of the user's
    own file when it is for this year. None, so the scheduled scans wait, only when this year is known from neither."""
    year=datetime.now(IST).year
    official=holidays.calendar(year)
    p=os.getenv('INSIGHTS_HOLIDAY_FILE','')
    if p and Path(p).is_file():
        try:
            obj=json.loads(Path(p).read_text('utf-8'))
            # An incomplete file can add closures but can never reopen a published one.
            if obj.get('year')==year and isinstance(obj.get('holidays'),list):return set(obj['holidays'])|closures(year)|(official or set())
        except (OSError,ValueError,TypeError,AttributeError):pass
    return official


def _sector_map():
    p=os.getenv('INSIGHTS_SECTOR_MAP_FILE','')
    try:
        raw=json.loads(Path(p).read_text('utf-8')) if p else {}
        return {_norm(str(k)):_norm(str(v)) for k,v in raw.items()}
    except (OSError,ValueError,TypeError):return {}


SCHEDULED_WAIT=30.   # Seconds a scheduled scan waits for the Dhan scan lock (insights/job_lock.py).


LATE_START=20.                                             # seconds


class Beside:
    """One scan that runs beside the round of the others. Asked for while it is still at work, it goes on with what it has: the next round asks again."""
    def __init__(self,job,stop,failed):
        self.job=job;self.stop=stop;self.failed=failed;self.now=None;self.wake=threading.Event();self.busy=False
        threading.Thread(target=self._loop,name='FnoScan',daemon=True).start()
    def ask(self,now):
        if self.busy or self.now is not None:return False
        self.now=now;self.wake.set();return True
    def _loop(self):
        while not self.stop.is_set():
            if not self.wake.wait(1):continue
            self.wake.clear();now,self.busy,self.now=self.now,True,None
            try:self.job(now)
            except Exception as exc:self.failed(exc)
            finally:self.busy=False


class InsightsService:
    def __init__(self,broker=None,root=None):
        self.broker=broker or DhanReadOnly();self.root=Path(root or ROOT)
        self.journal=Journal(self.root/'insights.sqlite')
        self.tab_integration=TabIntegration(self.root)
        from insights.tab_market import ContextRefresh
        self.tab_sources=ContextRefresh(self.tab_integration.store)
        self.participant_manager=ParticipantRefresh(self.root,_holiday_set,self._participant_expiries)
        self.fii_deals_manager=FIIStockDeals(self.root,_holiday_set)
        self.fii_holdings_manager=FIIHoldings(self.root)
        self._lock=threading.RLock();self._job_lock=JobLock()     # Scheduled scans are let in ahead of background batches.
        self._instruments=[];self._last_error='';self._timestamps={};self._snapshots={
          'dashboard':{'indices':[],'sectors':[],'status':'WAITING FOR DATA'},
          'intraday':{'signals':[],'buy_signals':[],'sell_signals':[],'status':'WAITING FOR 09:45 SHORTLIST'},
          'pre-market':{'gainers':[],'losers':[],'status':'WAITING for the last daily candles. The list is made from 15:40 on, also at night and at weekends.'},
          'btst':{'signals':[],'status':'WAITING FOR 15:00 IST SCAN'},
          'btst-closing':{'candidates':[],'confirmed':[], 'status':'WAITING FOR 14:30 IST PREVIEW'},
          'index-options':{'signals':[],'fib_setups':[],'opening_setups':[],'status':'WAITING FOR OPTION CHAIN'},
          'fo-stocks':{'signals':[],'fib_setups':[],'opening_setups':[],'status':'WAITING FOR FUTURES OI'},
          'swing-trades':{'signals':[],'status':'WAITING FOR COMPLETED DAILY SCAN'},
          'multibagger':{'candidates':[],'status':'WAITING FOR COMPLETED DAILY SCAN'}}
        # Restore a prior close's readonly watchlist across app restarts.
        # Never persist Dhan tokens, SDK objects or trading orders.
        self._premarket_path=self.root/'premarket_watch.json'
        self._born=time.monotonic()
        try:
            saved=json.loads(self._premarket_path.read_text(encoding='utf-8'))
            if (isinstance(saved,dict) and
                isinstance(saved.get('gainers'),list) and
                isinstance(saved.get('losers'),list) and
                isinstance(saved.get('previous_session'),str)):
                self._snapshots['pre-market']=saved
        except (OSError,ValueError,TypeError):
            pass
        self._restore_snapshots()
        self.stock_scanner=StockScanner(self.broker,self.root,_holiday_set,self._job_lock)
        self.stock_scanner.integration=self.tab_integration
        self.nifty500=Nifty500Universe(self.broker,self.root)
        self.positional_scanner=PositionalScanner(self.broker,self.root,_holiday_set,self._job_lock,universe=self.nifty500)
        self.positional_scanner.integration=self.tab_integration
        self.qglp_research=QGLPResearch(self.root)
        self.smart_money=SmartMoney(self.broker,self.root,_holiday_set)
        from insights.fundamentals.service import Fundamentals
        self.fundamentals=Fundamentals(self.root,self.broker)
        from insights.fundamentals.shortlist import Shortlists
        from insights.fundamentals.book import Book
        self.book=Book(self.fundamentals)               # Fundamentals of every share whose page was read, for the Strong stocks lists.
        self.shortlists=Shortlists(self.fundamentals,self.smart_money.daily,self._qglp_map,turn=self.book.turn)
        from insights.strong import Strong
        self._growth_build=False
        self.strong=Strong(self.root/'smart_money',self.root,self.book,live=self._quote_round,extra=self._intraday_lists,fno=self.fno_symbols)
        self.smart_money.jobs.append(self.strong.tick)
        from insights.my_rules import MyRules
        from insights.config import is_market_session
        self.my_rules=MyRules(self.root/'smart_money',self.book,self.strong.table,lambda:{s for s,_ in self.expiry.breadth.lists().get('NIFTY100',[])},self.broker,
            live=lambda now:is_market_session(now,self.smart_money.holidays()),fno=self._fno_or_none,tell=lambda *a:self.event_center.publish(*a))      # the user's own rules lead Swing Trades, Positional and Multibagger
        self.smart_money.jobs.append(self.my_rules.tick)
        from insights.fno_movers import Movers
        self.movers=Movers(self)                        # The likely big movers of the day, for the top of F&O Stocks.
        self.smart_money.jobs.append(self.movers.tick)
        from insights.technical.tab import TechnicalTab
        self.technical=TechnicalTab(self,_holiday_set)
        from insights.expiry.engine import ExpiryEngine
        self.expiry=ExpiryEngine(self,_holiday_set)     # Expiry tool on Index Options and F&O Stocks (insights/expiry).
        from insights.chart_link import ChartLink
        self.chart_link=ChartLink(self,_holiday_set)    # Read-only levels and candles for the AI Chart Reader.
        from insights.combined import Combined
        self.combined=Combined(self)                    # Technical + fundamental assessment: trading signals and investment decision kept apart.
        from insights.research_desk import ResearchDesk
        self.research_desk=ResearchDesk(self)           # INSTITUTIONAL RESEARCH dashboard: a company's history across the engines.
        from insights.sector_flow import SectorFlow
        from insights.technical import data as _ta_data
        self.sector_flow=SectorFlow(self,getattr(self.smart_money,'footprints',None),lambda now:_ta_data.market_open(now,_holiday_set(),dict(segment='IDX_I')))
        self.index_orderflow=IndexOrderFlow(self.broker,self.root,_holiday_set,self._job_lock)
        self.liquidity=LiquidityShortlist(self.broker,self.root,universe=self.nifty500)
        self.premarket_followthrough=PremarketFollowthrough(self,_holiday_set)
        self.event_center=EventCenter(self.root,self)
        from insights.desktop import Desktop
        from insights.config import API_PORT
        from insights.nextday.desk import NextDay
        self.next_day=NextDay(self,_holiday_set,tell=lambda *a:self.event_center.publish(*a))      # NIFTY and SENSEX of the next session, on Premarket analysis
        self.desktop=self.event_center.desktop=Desktop(self.root,API_PORT,watch=self.watch_token)      # Windows notifications, also when the browser is closed
        from insights.smart_money.weekly_watch import Weekly
        self.weekly=Weekly(self.root,lambda:self.smart_money.daily().get('asof'),self.smart_money.building,lambda *a:self.event_center.publish(*a))
        self.smart_money.jobs.append(self.weekly.tick)          # the weekly watchlist, on Saturday or Sunday
        self.gap_finder=GapFinder(self.broker,self.root,_holiday_set)
        self.triple_ema=TripleEma(self.broker,self.root,_holiday_set,busy=self._job_lock.locked)
        self.option_retest=OptionRetest(self.broker,self.root,_holiday_set,busy=self._job_lock.locked,notify=self.event_center.publish,backs=self.expiry.backs)
        self._done=set();self._thread=None;self._stop=threading.Event();self._beside=None
        self._shortlist_date=None
        self._shortlist_finalized=False
        self._shortlist=[]
        self._shortlist_up=[]
        self._shortlist_down=[]
        self._preview_buy=[]
        self._preview_sell=[]
        self._discovery_mode='NOT RUN'
        self._breadth_quotes=0
        self._discovery_scanned=0
        self._discovery_data_assessed=0
        self._discovery_stale=0
        self._discovery_errors=0
        self._discovery_missing_structure=0
        self._intraday_daily_cache={}
        self._analyse_choices_cache=(0,{})
        self._manual_requested_at=None
        self._manual_thread=None
        self._manual_refresh=dict(status='IDLE')

    def fii_stock_deals(self,now=None):
        """Stored, attributable NSE cash deal disclosures; read-only."""
        return self.fii_deals_manager.snapshot(now or datetime.now(IST))

    def request_fii_deals_refresh(self,now=None):
        return self.fii_deals_manager.start(now or datetime.now(IST),force=True)

    def _participant_expiries(self):
        """Ask Dhan for genuine current/future NIFTY expiry dates.

        Participant reports themselves are all-expiry aggregates. These
        dates label a tracking window only, not individual option chains.
        """
        if not callable(getattr(self.broker,'expiry_list',None)):
            return []
        try:
            index=next((x for x in self.instruments()
                if x.get('kind')=='index' and _norm(x['symbol']) in ('NIFTY','NIFTY50')),None)
            return list(self.broker.expiry_list(index)) if index else []
        except (BrokerUnavailable,ValueError,KeyError,TypeError):
            return []

    def participant_positioning(self,now=None):
        return self.participant_manager.summary(now or datetime.now(IST))

    def participant_trend(self,now=None):
        """FII / DII / Pro / Retail day changes as in the uploaded sheet, with the trend for each NIFTY expiry."""
        from insights.participant_trend import table
        from insights.participant_trend_results import RESULT
        store=self.participant_manager.store
        data=table(store.history(120),self.participant_manager.expiry_dates())
        data['tested']=RESULT
        return data

    def fno_symbols(self):
        """NSE symbols with stock futures, from the Dhan instrument list, or None when it cannot be read."""
        try:items=self.instruments()
        except Exception:return None
        out=set()
        for x in items:
            if x.get('kind')=='stock' and x.get('future'):
                out.add(_norm(str(x.get('symbol',''))))
                root=str((x.get('future') or {}).get('symbol','')).split('-')[0]
                if root:out.add(_norm(root))
        return out or None

    def opening_top5(self):
        op=getattr(self.smart_money,'opening',None)
        if op is None:return dict(note='The smart money engine is not running.')
        out=op.snapshot()
        # Shares with stock options are marked, so the F&O Stocks tab can show the same 09:30 and 09:40 reads for them.
        fno=self.fno_symbols() or set()
        for x in (out.get('picks') or [])+((out.get('early') or {}).get('picks') or []):x['fno']=_norm(str(x.get('symbol','')))in fno
        out['fno_known']=bool(fno)
        return out

    def stretch_0930(self):
        st=getattr(self.smart_money,'stretch',None)
        if st is None:return dict(note='The smart money engine is not running.')
        out=st.snapshot()
        fno=self.fno_symbols() or set()
        from insights.smart_money.stretch import annotate
        out['rows']=annotate(out.get('rows') or [],lambda s:_norm(str(s)) in fno)
        out['fno_known']=bool(fno)
        return out

    def _quote_round(self):
        """The last quote round of the 300 most traded shares (insights/smart_money/footprints.py), or None."""
        fp=getattr(self.smart_money,'footprints',None)
        return fp.everything() if fp else None

    def _intraday_lists(self):
        """(symbol, side, list) of today's other intraday lists, so the Strong stocks row can name them instead of repeating them."""
        out=[];today=datetime.now(IST).date().isoformat()
        try:
            top=self.smart_money.opening.snapshot()
            for name,d in (('09:30 footprint',top.get('early') or {}),('09:40 footprint',top)):
                if d.get('day')==today:out+=[(x['symbol'],x['side'],name) for x in d.get('picks') or [] if x.get('side')]
        except Exception:pass
        try:
            for side in ('buy','sell'):
                out+=[(x['symbol'],x['side'],'Leading sector' if side=='buy' else 'Falling sector') for x in self.sector_flow.snapshot().get(side) or [] if x.get('side')]
        except Exception:pass
        try:
            live=self.smart_money.live()
            if live.get('day')==today:out+=[(x['symbol'],x['side'],'11:15 strength signal') for x in live.get('signals') or []]
        except Exception:pass
        return out

    def stretch_swing(self):
        """The 25% rule held for a week, for Swing Trades: watch-only, a record of what each listed share did."""
        st=getattr(self.smart_money,'stretch',None)
        if st is None:return dict(note='The smart money engine is not running.')
        fno=self.fno_symbols() or set()
        return dict(st.swing(lambda s:_norm(str(s)) in fno),fno_known=bool(fno))

    def preopen_imbalance(self):
        pre=getattr(self.smart_money,'preopen',None)
        if pre is None:return dict(note='The smart money engine is not running.')
        return pre.snapshot()

    def chart_verdict(self,symbol):
        """Today's tested lists that include one share, for the AI Chart Reader's STRONG BUY / STRONG SELL / NO TRADE (the
        user, 21 Dec 2026). Only a rule whose back-test after costs had a profit factor of 1.1 or more on both periods is
        marked passes=True; the Chart Reader calls STRONG only from those. Read-only: nothing is ordered."""
        from insights.smart_money import results as R
        def passes(t):
            return all((t.get(p) or {}).get('pf') is not None and t[p]['pf']>=1.1 for p in ('EARLIER','LATER'))
        def tested(t):
            return ' · '.join(f"{p}: {t[p]['mean']:+.2f}% a trade, {t[p]['n']} trades, PF {t[p].get('pf','?')}" for p in ('EARLIER','LATER') if p in t)
        key=_norm(str(symbol));now=datetime.now(IST);today=now.date().isoformat()
        rules=[]
        top=self.opening_top5()
        for read,d,t in (('09:30',top.get('early') or {},R.OPENING_0930),('09:40',top,R.OPENING)):
            if d.get('day')!=today:continue
            for x in d.get('picks') or []:
                if _norm(str(x.get('symbol','')))!=key or x.get('skip'):continue
                two=(x.get('target') or 1.)>=2
                rules.append(dict(rule=f'Big money footprints at {read}',side=x['side'],entry=x.get('entry'),stop=x.get('stop'),
                                  target=x.get('target2') if two else x.get('target1'),state=x.get('state'),net=x.get('net'),
                                  exit_rule='Enter only on the break of the opening range by 11:15; out at the stop, the target or 15:15.',
                                  passes=passes(t),tested=tested(t)))
        st=self.stretch_0930()
        if st.get('day')==today:
            for x in st.get('rows') or []:
                if _norm(str(x.get('symbol','')))!=key:continue
                stuck=x.get('circuit')=='DO NOT TRADE'      # At its circuit there is no way in or out: never a STRONG call.
                rules.append(dict(rule='Stretched 25% from the 20-day average at 09:30',side=x['side'],entry=x.get('entry'),stop=None,
                                  target=None,state='DO NOT TRADE' if stuck else 'CLOSED' if st.get('closed') else 'OPEN',net=x.get('net'),
                                  exit_rule=x['circuit_text'] if stuck else 'Out at the close. No stop was tested.',
                                  passes=not stuck and passes(R.STRETCH),tested=tested(R.STRETCH),
                                  fno=x.get('fno')))
        return dict(symbol=str(symbol).upper(),day=today,checked=now.isoformat(timespec='seconds'),rules=rules,
                    note='Only the app\'s lists that passed their back-test after costs on both periods can make a STRONG call.')

    def swing_setups(self):
        from insights.smart_money import swing_edge
        from insights.config import IST,is_market_session
        now=datetime.now(IST)
        sm=getattr(self,'smart_money',None)
        live=sm is not None and is_market_session(now,sm.holidays())
        return swing_edge.snapshot(self.root/'smart_money',self.broker,now,live=live)

    def watch_token(self):
        """One message when the Dhan token is about to end, one when it has ended."""
        t=self.health().get('token') or {};until=t.get('expires_at')
        if not until:return
        try:when=datetime.fromisoformat(str(until)).astimezone(IST).strftime('%d %b, %H:%M')
        except ValueError:return
        if t.get('expired'):self.event_center.publish(f'token:{until}:ended','Dhan token expired',f'It ended on {when}. Live prices and scans are paused until you put a new token into the .env file and start the app again.','Dashboard','app')
        elif t.get('expires_soon'):self.event_center.publish(f'token:{until}:soon','Dhan token ends soon',f'It is valid until {when}. Renew it in Dhan Web, put it into the .env file and start the app again.','Dashboard','app')

    def _fno_or_none(self):
        try:return self.fno_symbols() or set()
        except Exception:return set()

    def rules_tab(self,name):
        """The list of the user's own rules on a tab (insights/my_rules.py)."""
        if name=='swing' and not getattr(self,'_base_build',False):
            from insights.smart_money import base_entry as BE
            home=self.root/'smart_money'
            if BE.load(home) is None and (home/'panel.npz').exists():
                self._base_build=True                  # The first time after an update; from then on the evening build writes it.
                import subprocess,sys
                subprocess.Popen([sys.executable,'-m','insights.smart_money.base_entry'],cwd=str(Path(__file__).resolve().parent.parent),env=dict(os.environ,BHARATSIGNAL_INSIGHTS_HOME=str(self.root)),
                                 stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)|getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
        return self.my_rules.tab(name)

    def hold_check(self,symbol):
        """Who holds the share and why, and whether its figures support holding it (insights/fundamentals/owners.py)."""
        row=next((r for r in self.strong.table().get('rows',[]) if r['symbol']==str(symbol).strip().upper()),{})
        return self.fundamentals.hold_check(symbol,traded=row.get('value_cr'),dma200=row.get('sma200'))

    def growth_swing(self):
        """Setups of companies whose sales growth is speeding up, on Positional (insights/smart_money/growth_swing.py)."""
        from insights.smart_money import growth_swing as GS
        home=self.root/'smart_money';now=datetime.now(IST)
        if GS.load(home) is None and (home/'panel.npz').exists() and not self._growth_build:
            self._growth_build=True                    # The first time after an update; from then on the evening build writes it.
            import subprocess,sys
            subprocess.Popen([sys.executable,'-m','insights.smart_money.growth_swing'],cwd=str(Path(__file__).resolve().parent.parent),env=dict(os.environ,BHARATSIGNAL_INSIGHTS_HOME=str(self.root)),
                             stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)|getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
        try:fno=self.fno_symbols() or set()
        except Exception:fno=set()
        try:strong={r['symbol'] for r in self.strong.tab('positional')['rows']}
        except Exception:strong=set()
        return GS.snapshot(home,self.book,self.strong.table(),self.broker,now,live=is_market_session(now,self.smart_money.holidays()),fno=fno,strong=strong)

    def weekly_watch(self):
        """The weekly Super Trend, EMA 34 band and MACD watchlist of Swing Trades (insights/smart_money/weekly_watch.py), made at the weekend."""
        from insights.smart_money import weekly_watch as WW
        now=datetime.now(IST);out=WW.snapshot(self.root/'smart_money',self.broker,now,live=is_market_session(now,self.smart_money.holidays()))
        try:fno=self.fno_symbols() or set()
        except Exception:fno=set()
        for r in out['rows']:r['fno']=_norm(r['symbol']) in fno
        return out

    def own_setups(self,tab):
        """The user's own strategies: inside candle and 9-21 EMA pullback (swing), Bollinger squeeze (positional); insights/smart_money/own_setups.py."""
        from insights.smart_money import own_setups as OS
        home=self.root/'smart_money';now=datetime.now(IST)
        if OS.load(home) is None and (home/'panel.npz').exists() and not getattr(self,'_own_build',False):
            self._own_build=True                       # The first time after an update; from then on the evening build writes it.
            import subprocess,sys
            subprocess.Popen([sys.executable,'-m','insights.smart_money.own_setups'],cwd=str(Path(__file__).resolve().parent.parent),env=dict(os.environ,BHARATSIGNAL_INSIGHTS_HOME=str(self.root)),
                             stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)|getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
        out=OS.snapshot(home,tab,self.book,self.broker,now,live=is_market_session(now,self.smart_money.holidays()))
        try:fno=self.fno_symbols() or set()
        except Exception:fno=set()
        for r in out['rows']:r['fno']=_norm(r['symbol']) in fno
        return out

    def _qglp_map(self):
        try:
            snap=self.qglp_research.snapshot()
            return {_norm(r.get('symbol') or ''):dict(status=r.get('status'),rank=r.get('rank'),score=r.get('score')) for r in snap.get('rows',[]) if r.get('symbol')}
        except Exception:return None

    def smart_money_tab(self,name):
        from insights.smart_money import view
        fno=self.fno_symbols() if name=='fno' else None
        qglp=None
        if name=='multibagger':
            try:
                snap=self.qglp_research.snapshot()
                qglp={_norm(r.get('symbol') or ''):dict(status=r.get('status'),rank=r.get('rank'),score=r.get('score'))
                      for r in snap.get('rows',[]) if r.get('symbol')}
            except Exception:qglp=None
        data=view.tab(self.smart_money.daily(),name,fno=fno if name=='fno' else None,qglp=qglp,live=self.smart_money.live() if name in ('intraday','fno') else None,
                      prints=self.smart_money.footprints.snapshot() if name in ('intraday','fno') and getattr(self.smart_money,'footprints',None) else None)
        if name=='fno' and fno is None:data['fno_note']='The F&O list needs the Dhan instrument list; showing nothing until it can be read.'
        if name=='multibagger':data['qglp']='Imported' if qglp else 'Import a Screener CSV in the QGLP section to see the fundamentals check here.'
        data['engine']=self.smart_money.status()
        return data

    def request_participant_refresh(self,now=None):
        """Local-only read-only asynchronous NSE archive request."""
        return self.participant_manager.start(now or datetime.now(IST),force=True)

    def instruments(self):
        with self._lock:
            if self._instruments:return list(self._instruments)
        if not self.broker.configured():raise BrokerUnavailable('Dhan credentials not configured')
        items=self.broker.instruments()
        with self._lock:self._instruments=list(items)
        return items

    def _lookup(self,name):
        """Resolve mapped F&O symbols, display names and futures roots.

        A Dhan cash instrument may be named e.g. 'BAJAJ FINANCE LIMITED'
        while the user types its exchange F&O root 'BAJFINANCE'.
        We only accept exact aliases grounded in the downloaded Dhan
        master, not fuzzy guesses or unrelated stock names.
        """
        target=_norm(name)
        if not target:return None
        items=self.instruments()
        for item in items:
            if target in (_norm(item.get('symbol','')),_norm(item.get('ticker',''))):
                return item
        matches=[]
        for item in items:
            if item.get('kind')!='stock':continue
            future=item.get('future') or {}
            display=str(future.get('symbol',''))
            # Dhan futures generally carry an underlying root before
            # the expiry delimiter. Only use a well-formed -FUT suffix.
            if '-FUT' in display.upper():
                root=display.split('-')[0]
                if _norm(root)==target:matches.append(item)
        return matches[0] if len(matches)==1 else None

    def _stock_list(self):
        all_items=[x for x in self.instruments() if x.get('kind')=='stock']
        if WATCHLIST:
            selected={_norm(n) for n in WATCHLIST}
            all_items=[x for x in all_items if _norm(x['symbol']) in selected or _norm(x.get('ticker','')) in selected]
        else:
            # The default universe must include mapped-sector stocks first.
            # Do not pretend an alphabetical first-30 sample covers all F&O.
            mapped=_sector_map()
            all_items.sort(key=lambda x:(
                _norm(x['symbol']) not in mapped and _norm(x.get('ticker','')) not in mapped,
                _norm(x['symbol'])
            ))
        return all_items[:MAX_SYMBOLS]

    def _update(self,name,payload,now):
        integration=getattr(self,'tab_integration',None)
        if integration:
            if name in ('intraday','btst','index-options','fo-stocks','swing-trades'):
                integration.publish(name,payload.get('signals',[]),now,_holiday_set())
            elif name=='btst-closing':
                integration.publish('btst',payload.get('candidates',[]),now,_holiday_set())
            elif name=='multibagger':
                integration.publish(name,payload.get('candidates',[]),now,_holiday_set())
            elif name=='pre-market':
                watches=payload.get('gainers',[])+payload.get('losers',[])+payload.get('bullish_setups',[])+payload.get('bearish_setups',[])
                integration.publish(name,watches,now,_holiday_set())
        with self._lock:
            payload=dict(payload)
            if name in ('intraday','fo-stocks','swing-trades') and hasattr(self,'liquidity'):payload['liquidity']=self.liquidity.metadata(now)
            payload['updated_at']=now.isoformat();payload['disclaimer']=DISCLAIMER
            self._snapshots[name]=payload;self._timestamps[name]=now.isoformat()
        self._save_snapshot(name,payload)

    SAVED_TABS=('dashboard','intraday','btst','btst-closing','index-options','fo-stocks','swing-trades','multibagger')

    def _save_snapshot(self,name,payload):
        """Each tab's last result is kept on disk, so a restart shows it at once instead of an empty tab."""
        if name not in self.SAVED_TABS:return
        try:
            text=json.dumps(payload,default=str)
            if len(text)>8_000_000:return
            folder=Path(self.root)/'tab_snapshots';folder.mkdir(parents=True,exist_ok=True)
            temp=folder/(name+'.json.tmp');temp.write_text(text,encoding='utf-8');temp.replace(folder/(name+'.json'))
        except (OSError,TypeError,ValueError):
            pass

    def _restore_snapshots(self):
        folder=Path(self.root)/'tab_snapshots'
        for name in self.SAVED_TABS:
            try:
                saved=json.loads((folder/(name+'.json')).read_text(encoding='utf-8'))
                stamp=datetime.fromisoformat(saved['updated_at'])
            except (OSError,ValueError,TypeError,KeyError):
                continue
            if not isinstance(saved,dict) or stamp.tzinfo is None:continue
            saved['restored_from']=stamp.isoformat()
            saved['restored_note']=('Saved result from '+stamp.astimezone(IST).strftime('%d %b %Y %H:%M')+
                                    ' IST, shown until the next scan replaces it.')
            self._snapshots[name]=saved;self._timestamps[name]=stamp.isoformat()

    def _current(self,name,session):
        """Whether a tab's saved result already covers the completed `session` (a date)."""
        snap=self.snapshot(name)
        # The dashboard also needs to be saved after the close: one taken mid-afternoon (the app stopped at 15:08, say)
        # has the right date but misses the session's last candles, and was never replaced.
        if name=='dashboard' and (snap.get('session_date')!=session.isoformat() or not snap.get('indices')):return False
        try:stamp=datetime.fromisoformat(snap['updated_at']).astimezone(IST)
        except (KeyError,TypeError,ValueError):return False
        return stamp>=datetime.combine(session,datetime.min.time(),IST).replace(hour=15,minute=40)

    def _reads_daily(self):
        return all(callable(getattr(self.broker,n,None)) for n in ('configured','instruments','daily'))

    def _refresh_dashboard(self,local,why):
        """The dashboard from the latest completed candles. It is an extra: a failure is recorded and never stops the scan after it."""
        if not self._reads_daily():return False
        try:
            self.dashboard(local);return True
        except Exception as exc:  # noqa: BLE001 - the Pre-Market and daily scans must still run.
            with self._lock:self._last_error=why+': '+str(exc)[:160]
            return False

    def _prepare_last_session(self,local,expected,longterm=True):
        """Outside market hours, fill the dashboard and the daily tabs from the last completed session straight away
        instead of waiting for the next scheduled scan. Each is done once per session; a dashboard that is still not
        current is tried again in the next half hour."""
        done=[];day=expected.isoformat();bucket=int(local.timestamp())//1800
        if not self._current('dashboard',expected) and ('prepare-dashboard',day,bucket) not in self._done:
            self._done.add(('prepare-dashboard',day,bucket))
            if self._refresh_dashboard(local,'prepare dashboard'):done.append('dashboard')
        if (longterm and self._reads_daily() and ('prepare-longterm',day) not in self._done
                and not (self._current('swing-trades',expected) and self._current('multibagger',expected))):
            self._done.add(('prepare-longterm',day))
            self.scan_longterm(local,swing_keys={liquidity_key(x) for x in self.liquidity.selected('swing-trades',local)})
            done.append('Swing Trades and Multibagger')
        return dict(status='PREPARED FROM THE LAST SESSION: '+' and '.join(done)) if done else None

    def _morning_prepare(self,local,calendar):
        """Before 09:15: the long daily scan only until 08:55, so it never delays the session's first jobs."""
        try:return self._prepare_last_session(local,completed_session(local,calendar),longterm=(local.hour,local.minute)<(8,55))
        except (BrokerUnavailable,ValueError,KeyError,TypeError) as exc:
            with self._lock:self._last_error='prepare: '+str(exc)[:160]
            return None

    def snapshot(self,name):
        with self._lock:out=dict(self._snapshots.get(name,{'status':'UNKNOWN TAB'}))
        if name=='index-options' and getattr(self,'expiry',None):
            # Setups found on the index are shown as option prices (the user, 30 Dec 2026).
            for key in ('opening_setups','fib_setups'):
                if out.get(key):out[key]=self.expiry.option_prices(out[key])
        return out

    def health(self):
        token=self.broker.token_state() if callable(getattr(self.broker,'token_state',None)) else {}
        with self._lock:return dict(status=('TOKEN EXPIRED' if token.get('expired') else 'CONNECTED' if getattr(self.broker,'_last_ok',None) and time.monotonic()-self.broker._last_ok<600 else 'CONFIGURED — UNVERIFIED') if self.broker.configured() else 'NEEDS_DHAN_CONFIGURATION',
          token=token,
          source='DHAN',read_only=True,orders_enabled=False,holidays=holidays.status(),data_layer=self.broker.data_status() if callable(getattr(self.broker,'data_status',None)) else {},updated_at=dict(self._timestamps),last_error=self._last_error,
          holiday_calendar='CONFIGURED' if _holiday_set() is not None else 'NOT CONFIGURED — scans blocked',
          manual_refresh=dict(self._manual_refresh),disclaimer=DISCLAIMER,
          scan_lock=self._job_lock.usage() if callable(getattr(self._job_lock,'usage',None)) else None)

    def _official_close(self,item,now,day):
        """The official close of `item` on `day` from Dhan's daily candles, read once per session day; None if not there."""
        cache=self.__dict__.setdefault('_official_closes',{})
        key=(str(item.get('segment')),str(item.get('id')),day.isoformat())
        if key in cache:return cache[key]
        try:
            d=self.broker.daily(item,now,days=12)
            d=d[[x==day for x in d.index.date]]
            value=float(d.close.iloc[-1]) if len(d) and float(d.close.iloc[-1])>0 else None
        except Exception:value=None
        if value:cache[key]=value
        return value

    def _beside_failed(self,exc):
        with self._lock:self._last_error='fo-liquidity-monitor: '+(str(exc)[:160] if isinstance(exc,(BrokerUnavailable,ValueError,KeyError,TypeError)) else type(exc).__name__)

    def keep_dashboard(self,now):
        """The Dashboard once for every five-minute candle of the session, ten seconds after it closed. True when it was made now."""
        now=now.astimezone(IST);minute=now.hour*60+now.minute;date=now.date().isoformat()
        keys={(date,'dashboard'),(date,'dashboard-refresh',minute//5)}
        if minute<560 or minute>=935 or minute%5==0 and now.second<10 or keys<=self._done or not self.broker.configured() or not is_market_session(now.replace(hour=12),_holiday_set() or ()):return False
        self._done|=keys                                   # the round of the scans leaves it out
        try:self.dashboard(now)
        except Exception:
            self._done-=keys;raise
        return True

    def dashboard(self,now):
        """Snapshot the most recent *completed* Dhan session, not assumed live prices."""
        now=now.astimezone(IST)
        items=[i for i in self.instruments() if i.get('kind') in ('index','sector','volatility')]
        observed_vix=None
        indices=[];sectors=[]
        for item in items:
            try:
                f=self.broker.history(item,now,minutes=5)
                f=f.copy()
                f.index=pd.DatetimeIndex(f.index)
                f.index=f.index.tz_localize(IST) if f.index.tz is None else f.index.tz_convert(IST)
                f=f.sort_index()
                # Defence in depth: never score a candle which hasn't finished yet.
                f=f[f.index+pd.Timedelta(minutes=5)<=pd.Timestamp(now)]
                if f.empty:continue
                last=f.index[-1]
                session=f[f.index.date==last.date()]
                if session.empty:continue
                change=round((float(session.close.iloc[-1])/float(session.open.iloc[0])-1)*100,2)
                metadata=dict(session_change=change,session_date=last.date().isoformat(),
                              asof=(last+pd.Timedelta(minutes=5)).isoformat())      # when the candle closed, not when it began
                # Day change against the previous session's close (the gap is included). The official close of an index
                # (Dhan's daily candle, as NSE and brokers show it) differs from its last five-minute candle: NIFTY closed at
                # 25,666.7 on 16 Dec 2026 while its 15:25 candle closed at 25,652.2. The candle is used only if the daily
                # close for that same session is not available.
                prior=f[f.index.date<last.date()]
                if not prior.empty and float(prior.close.iloc[-1])>0:
                    prev=float(prior.close.iloc[-1]);close=float(session.close.iloc[-1])
                    official=self._official_close(item,now,prior.index[-1].date())
                    if official:prev=official
                    metadata.update(prev_close=round(prev,2),day_points=round(close-prev,2),day_change=round((close/prev-1)*100,2),
                                    prev_date=prior.index[-1].date().isoformat())
                if item['kind']=='volatility':
                    observed_vix=dict(value=float(session.close.iloc[-1]),asof=(last+pd.Timedelta(minutes=5)).isoformat(),source='Dhan India VIX completed candle')
                elif item['kind']=='index':
                    result=index_bias(f,item['symbol']);result.update(metadata)
                    result['trend']=dashboard_trend(f)
                    result['session_points']=round(float(session.close.iloc[-1])-float(session.open.iloc[0]),2)
                    result['not_live']=(last.date()!=now.date() or not is_market_session(now,_holiday_set()) or (pd.Timestamp(now)-last).total_seconds()>900)      # from the start of the candle
                    indices.append(result)
                    if _norm(item['symbol']) in ('BANKNIFTY','NIFTYBANK'):
                        sectors.append(dict(symbol=item['symbol'],sector='Bank',**metadata))
                else:
                    sectors.append(dict(symbol=item['symbol'],sector=item.get('sector',item['symbol']),**metadata))
            except (BrokerUnavailable,ValueError,KeyError):continue
        nifty=next((x for x in indices if _norm(x['symbol']) in ('NIFTY','NIFTY50')),None)
        if nifty:
            for sector in sectors:
                # Never compare returns from two different trading sessions.
                if sector['session_date']==nifty['session_date']:
                    sector['relative_strength']=round(sector['session_change']-nifty['session_change'],2)
        sectors.sort(key=lambda x:x.get('relative_strength',x['session_change']),reverse=True)
        reference=nifty or (max(indices,key=lambda x:x['asof']) if indices else None)
        candle_at=pd.Timestamp(reference['asof']) if reference else None
        age_minutes=(pd.Timestamp(now)-candle_at).total_seconds()/60 if candle_at is not None else None
        not_live=(candle_at is None or candle_at.date()!=now.date()
                  or not is_market_session(now,_holiday_set()) or age_minutes>10)
        status=('HISTORICAL SNAPSHOT — NOT LIVE' if not_live else 'READY — SESSION DATA') if indices else 'NO VERIFIED INDEX DATA'
        payload=dict(indices=indices,sectors=sectors,status=status,
                     coverage=dict(indices=len(indices),sectors=len(sectors)),
                     session_date=reference['session_date'] if reference else None,
                     data_asof=reference['asof'] if reference else None,
                     data_age_minutes=round(age_minutes,1) if age_minutes is not None else None,
                     not_live=not_live,source='DHAN COMPLETED CANDLES',
                     vix=observed_vix['value'] if observed_vix else 'UNAVAILABLE',vix_observation=observed_vix,
                     breadth=self.liquidity.metadata(now).get('breadth') if hasattr(self,'liquidity') else None,fii_dii='UNAVAILABLE')
        self._update('dashboard',payload,now)
        return payload

    def request_dashboard_refresh(self,now=None):
        """Local read-only refresh; serialized with scheduled scans and rate limited."""
        if not self.broker.configured():
            return dict(status='UNAVAILABLE',error='Configure Dhan credentials first')
        now=now or datetime.now(IST)
        tick=time.monotonic()
        with self._lock:
            if self._manual_refresh.get('status')=='RUNNING':
                return dict(status='BUSY',error='A manual refresh is already running')
            if self._manual_requested_at is not None and tick-self._manual_requested_at<45:
                return dict(status='RATE_LIMITED',error='Please allow 45 seconds between refresh requests')
            if not self._job_lock.acquire(timeout=10,priority=True):
                return dict(status='BUSY',error='Scheduled scan is running; retry when it finishes')
            self._manual_requested_at=tick
            requested_at=now.isoformat()
            self._manual_refresh=dict(status='RUNNING',requested_at=requested_at)

        def work():
            state='SUCCEEDED';message='Completed Dhan market-data snapshot'
            try:
                result=self.dashboard(now)
                if not result['indices']:
                    state='NO_DATA'
                    message='No verified completed index candles available from Dhan'
            except (BrokerUnavailable,ValueError,KeyError) as exc:
                state='FAILED';message=str(exc)[:160]
            except Exception:
                state='FAILED';message='Unexpected market-data refresh error; see server logs'
            finally:
                with self._lock:
                    self._manual_refresh=dict(status=state,requested_at=requested_at,
                                              completed_at=datetime.now(IST).isoformat(),
                                              message=message)
                    if state in ('FAILED','NO_DATA'):
                        self._last_error='manual dashboard: '+message
                    elif self._last_error.startswith('manual dashboard:'):
                        self._last_error=''
                self._job_lock.release()
        self._manual_thread=threading.Thread(target=work,daemon=True,name='ManualDashboardRefresh')
        self._manual_thread.start()
        return dict(status='STARTED',requested_at=requested_at,
                    note='Fetching completed Dhan candles; no orders will be placed')

    def _context(self):
        snap=self.snapshot('dashboard');indices=snap.get('indices',[])
        nifty=next((x for x in indices if _norm(x['symbol']) in ('NIFTY','NIFTY50')),None)
        sec={_norm(x['sector']):x for x in snap.get('sectors',[])}
        return nifty,sec

    def refresh_liquidity(self,now):
        result=self.liquidity.refresh(now)
        self._shortlist_date=now.astimezone(IST).date().isoformat()
        self._shortlist=self.liquidity.selected('intraday',now)
        self._shortlist_up=[x for x in self._shortlist if x.get('liquidity_change',0)>=0]
        self._shortlist_down=[x for x in self._shortlist if x.get('liquidity_change',0)<0]
        self._shortlist_finalized=True
        self._discovery_mode='SCHEDULED SESSION TURNOVER RANKING'
        membership=result.get('nifty500')
        self._discovery_scanned=(membership.get('mapped') or 0) if membership is not None else (result.get('universe') or 0)
        self._breadth_quotes=(result.get('intraday_quoted') or 0) if membership is not None else (result.get('quoted') or 0)
        self._discovery_data_assessed=self._breadth_quotes
        return result

    def scan_swing_shortlist(self,now):
        return self.scan_longterm(now,selected=self.liquidity.selected('swing-trades',now),swing_only=True)

    def discover_shortlist(self,now,final=False):
        """One 09:45 preview and 10:00 final broad screen; no repeated universe scans."""
        now=now.astimezone(IST)
        date=now.date().isoformat()
        if self._shortlist_date!=date:
            self._shortlist_date=date
            self._shortlist_finalized=False
            self._shortlist=[]
            self._shortlist_up=[]
            self._shortlist_down=[]
            self._preview_buy=[]
            self._preview_sell=[]
        if self._shortlist_finalized:
            return dict(status='ALREADY FINALIZED',shortlist_size=len(self._shortlist))
        universe=self._stock_list()
        mode='CONFIGURED_UNIVERSE_FALLBACK'
        breadth_count=0
        if hasattr(self.broker,'market_quotes') and not WATCHLIST:
            all_stocks=[x for x in self.instruments() if x.get('kind')=='stock']
            try:quotes=self.broker.market_quotes(all_stocks[:500],now)
            except (BrokerUnavailable,ValueError,TypeError):quotes={}
            if quotes:
                breadth_count=len(quotes)
                valid=[x for x in all_stocks if str(x.get('id')) in quotes]
                gainers=sorted(valid,key=lambda x:quotes[str(x['id'])]['change_pct'],reverse=True)
                losers=sorted(valid,key=lambda x:quotes[str(x['id'])]['change_pct'])
                picks={}
                each=max(1,MAX_SYMBOLS//2)
                for x in gainers[:each]+losers[:each]:
                    picks[str(x['id'])]=x
                # Reserve part of the deep-analysis universe for symbols
                # with a verified sector mapping. Otherwise the strongest
                # quote movers may all be ineligible for relative-strength gates.
                mapped=_sector_map()
                mapped_stocks=[x for x in valid if
                    _norm(x['symbol']) in mapped or _norm(x.get('ticker','')) in mapped]
                reserve=max(1,min(len(mapped_stocks),MAX_SYMBOLS//3))
                for x in mapped_stocks[:reserve]:
                    picks[str(x['id'])]=x
                ranked=list(picks.values())
                # If we exceeded the deep cap, keep the mapped reserve and the
                # strongest movers rather than blindly trimming a dict.
                if len(ranked)>MAX_SYMBOLS:
                    ranked= mapped_stocks[:reserve]+[
                        x for x in ranked if x not in mapped_stocks[:reserve]][:MAX_SYMBOLS-reserve]
                universe=ranked[:MAX_SYMBOLS]
                mode='BATCHED_DHAN_QUOTE_PRESELECTION'
        ranked_up=[];ranked_down=[];available=0
        stale=0;missing_structure=0;errors=0
        for item in universe:
            try:
                candles=self.broker.history(item,now,minutes=5)
                if not recent_frame(candles,now,5,20):
                    stale+=1
                    continue
                score=advanced_smc.rank_early(candles,now)
                if score is None:
                    missing_structure+=1
                    continue
                available+=1
                # Discovery is a *watchlist* rather than a signal: favor
                # directional strength even before the breakout itself.
                # Strict >=2x RVOL/BOS/MTF are reserved for subsequent signals.
                change=score.get('session_change_pct',0)
                score['session_change_pct']=change
                if change>0 or score['up_breakout']:
                    ranked_up.append((score['up_score']+max(0,change)*8,
                                      score['rvol'],item,score))
                if change<0 or score['down_breakdown']:
                    ranked_down.append((score['down_score']+max(0,-change)*8,
                                        score['rvol'],item,score))
            except (BrokerUnavailable,ValueError,KeyError,TypeError):
                errors+=1
        ranked_up.sort(key=lambda x:(x[0],x[1]),reverse=True)
        ranked_down.sort(key=lambda x:(x[0],x[1]),reverse=True)
        self._shortlist_up=[x[2] for x in ranked_up[:8]]
        self._shortlist_down=[x[2] for x in ranked_down[:8]]
        chosen={str(x['id']):x for x in self._shortlist_up+self._shortlist_down}
        self._shortlist=list(chosen.values())
        self._discovery_scanned=len(universe)
        self._discovery_data_assessed=available
        self._discovery_stale=stale
        self._discovery_errors=errors
        self._discovery_missing_structure=missing_structure
        self._discovery_mode=mode
        self._breadth_quotes=breadth_count
        self._shortlist_finalized=bool(final)
        preview=lambda rows,side:[dict(symbol=x[2]['symbol'],rvol=x[3]['rvol'],
             ranking_score=round(x[0],1),direction=side,data_asof=x[3]['data_asof'],
             session_change_pct=x[3]['session_change_pct'],
             confirmed_break=bool(x[3]['up_breakout'] if side=='BUY' else x[3]['down_breakdown']),
             status='EARLY WATCH — NOT A TRADE') for x in rows[:8]]
        self._preview_buy=preview(ranked_up,'BUY')
        self._preview_sell=preview(ranked_down,'SELL')
        data=dict(status='FINAL SHORTLIST LOCKED — AWAITING 5m/15m/60m CONFIRMATION'
                   if final else '09:45 PRELIMINARY WATCHLIST — NOT TRADE SIGNALS',
                  signals=[],buy_signals=[],sell_signals=[],
                  preview_buy=list(self._preview_buy),
                  preview_sell=list(self._preview_sell),
                  scanned=len(universe),data_assessed=available,
                  discovery_mode=mode,breadth_quotes=breadth_count,
                  stale_data=stale,missing_structure=missing_structure,
                  unavailable_count=errors,
                  shortlist_size=len(self._shortlist),shortlist_finalized=bool(final),
                  shortlist_symbols=[x['symbol'] for x in self._shortlist],
                  note='Discovery ranks directional watch candidates, not confirmed breakouts. '+ 
                       'Dhan missing/stale bars are reported separately. No executable calls at 09:45. '+ 
                       'Later scans monitor only locked symbols.')
        self._update('intraday',data,now)
        return data

    def scan_intraday(self,now):
        """Exact cash daily + 15m momentum screen on the stored liquidity shortlist.

        No SMC/BOS/NIFTY/sector gate is silently added to the user's 11
        specified query conditions. Missing/old data fails closed.
        """
        now=now.astimezone(IST)
        date=now.date().isoformat()
        if self._shortlist_date!=date or not self._shortlist_finalized:
            data=dict(status='WAITING FOR 09:45 LIQUIDITY SHORTLIST',
                      signals=[],buy_signals=[],sell_signals=[],
                      preview_buy=list(self._preview_buy) if self._shortlist_date==date else [],
                      preview_sell=list(self._preview_sell) if self._shortlist_date==date else [],
                      scanned=0,shortlisted=0,shortlist_size=0,shortlist_finalized=False,
                      data_assessed=0,unavailable_count=0,stale_data=0,
                      missing_sector=0,rules_not_met=0,qualified_buy=0,qualified_sell=0,
                      note='Monitoring does not repeat the full-universe discovery.')
            self._update('intraday',data,now)
            return data
        if te.entry_closed(now):
            data=dict(status='INTRADAY ENTRY WINDOW CLOSED AT 14:45 IST',signals=[],buy_signals=[],sell_signals=[],
                      shortlist_finalized=True,shortlist_size=len(self._shortlist),square_off_review=te.square_off(now))
            self._update('intraday',data,now)
            return data
        selected=list(self._shortlist)
        stats=dict(scanned=len(selected),universe_scanned_at_discovery=self._discovery_scanned,
                   discovery_data_assessed=self._discovery_data_assessed,
                   discovery_stale=self._discovery_stale,
                   discovery_errors=self._discovery_errors,
                   discovery_missing_structure=self._discovery_missing_structure,
                   shortlisted=len(selected),data_assessed=0,unavailable_count=0,
                   stale_data=0,missing_sector=0,rules_not_met=0,
                   missing_daily=0,missing_15m=0,daily_rules_failed=0,
                   fifteen_rules_failed=0)
        buy=[];sell=[];risk_rejected=0
        # Dhan's prior daily bars are immutable during the session. Cache
        # once by symbol/day; never refetch all 100 days every 5 minutes.
        self._intraday_daily_cache={
           k:v for k,v in self._intraday_daily_cache.items() if k[0]==date
        }
        depths={}
        if hasattr(self.broker,'depth_snapshots'):
            try:depths=self.broker.depth_snapshots(selected,now)
            except (BrokerUnavailable,ValueError,TypeError):depths={}
        for item in selected:
            try:
                five=self.broker.history(item,now,minutes=5,lookback_days=8)
                if not recent_frame(five,now,5,20):
                    stats['stale_data']+=1
                    continue
                stats['data_assessed']+=1
                cal=_holiday_set()
                quarter=te.fifteen_from_five(five,now)
                charts=[te.chart(five.tail(320),'5m',item,now,cal),te.chart(quarter,'15m',item,now,cal)]
                for pattern in te.patterns(charts):
                    if pattern['pattern'] not in ('Opening Range Breakout','Inside Bar','Bull Flag','Bear Flag','Bull Pennant','Bear Pennant'):continue
                    frame=five if pattern['timeframe']=='5m' else quarter
                    pick=te.pattern_plan(pattern,item,frame,now,vwap_filter=True)
                    if pick:
                        te.attach(pick,item,charts)
                        pick['ai_score']=pick['confidence']
                        pick['stop_distance_pct']=round(100*abs(pick['entry']-pick['sl'])/pick['entry'],2)
                        (buy if pick['direction']=='BUY' else sell).append(pick)
                key=(date,str(item['segment']),str(item['id']))
                prior_daily=self._intraday_daily_cache.get(key)
                if prior_daily is None:
                    prior_daily=self.broker.daily(item,now,days=100)
                    if prior_daily is not None and len(prior_daily)>=20:
                        self._intraday_daily_cache[key]=prior_daily
                if prior_daily is None or len(prior_daily)<20:
                    stats['missing_daily']+=1
                    continue
                # Cheap daily gate before requesting costly HTF history.
                passes=[]
                for side in ('BUY','SELL'):
                    match=momentum_query.daily_gate(five,prior_daily,now,side)
                    if match and match['pass_all']:
                        passes.append(side)
                if not passes:
                    stats['daily_rules_failed']+=1
                    stats['rules_not_met']+=1
                    continue
                fifteen=self.broker.history(item,now,minutes=15,lookback_days=12)
                if not recent_frame(fifteen,now,15,35):
                    stats['missing_15m']+=1
                    continue
                qualified=False
                for side in passes:
                    m15=momentum_query.fifteen_gate(fifteen,now,side)
                    if not m15 or not m15['pass_all']:
                        stats['fifteen_rules_failed']+=1
                        continue
                    raw=depths.get(str(item['id'])) if isinstance(depths,dict) else None
                    flow=('RESTING BID/ASK DEPTH PROXY — NOT EXECUTED DELTA'
                          if raw and raw.get('verified') else
                          'NOT VERIFIED — candle volume is not aggressor order flow')
                    result=momentum_query.candidate(
                        five,prior_daily,fifteen,item['symbol'],now,side,flow)
                    if not result:continue
                    result=ai_rank.assess(result,five,fifteen,raw)
                    if not result:
                        risk_rejected+=1
                        continue
                    result.update(instrument_id=item['id'],segment=item['segment'],
                                  instrument_type=item['instrument'],
                                  quote_freshness='COMPLETED 5m+15m INPUTS; PROVISIONAL DAILY',
                                  data_asof=five.index[-1].isoformat(),
                                  backtest_status='UNVALIDATED')
                    result=cycle_wave.annotate(result,five,now)
                    te.attach(result,item,charts)
                    result['tick_size']=item.get('tick_size')
                    self.journal.record(result)
                    (buy if side=='BUY' else sell).append(result)
                    qualified=True
                if not qualified:stats['rules_not_met']+=1
            except (BrokerUnavailable,ValueError,KeyError,TypeError,IndexError):
                stats['unavailable_count']+=1
        buy=ai_rank.top_ten(buy)
        sell=ai_rank.top_ten(sell)
        top10=ai_rank.top_ten(buy+sell)
        status=('NO ELIGIBLE SHORTLIST — SEE DISCOVERY DIAGNOSTICS'
                if not selected else 'DAILY + 15m MOMENTUM QUERY SCAN COMPLETE — RESEARCH ONLY')
        data=dict(status=status,signals=buy+sell,
                  ai_top10=top10,ai_top10_count=len(top10),
                  buy_signals=buy,sell_signals=sell,
                  ranking_model=ai_rank.VERSION,
                  ranking_label='Explainable AI-ready heuristic; not a trained predictive model',
                  risk_rejected=risk_rejected,
                  preview_buy=list(self._preview_buy),preview_sell=list(self._preview_sell),
                  shortlist_symbols=[x['symbol'] for x in selected],
                  discovery_mode=self._discovery_mode,breadth_quotes=self._breadth_quotes,
                  qualified_buy=len(buy),qualified_sell=len(sell),**stats,
                  shortlist_finalized=True,
                  daily_candle_status='PROVISIONAL current-session OHLCV built from completed 5m candles',
                  query_rules='8 DAILY + 3 COMPLETED 15m MUST ALL PASS',
                  note='Top 10 are ranked across BUY and SELL using explainable evidence weights; not an AI win probability. All 11 momentum rules must pass first. Entry is a conditional 5m breakout/breakdown trigger; stop uses ATR and 3-bar structure, rejecting excessive risk. Running daily RSI and volume are provisional; no broker fills.')
        self._update('intraday',data,now)
        return data

    def _btst_closing_oi(self,item,now):
        """Optional F&O evidence, only for already promising candidates."""
        future=item.get('future')
        if not isinstance(future,dict) or not future.get('id'):
            return dict(status='UNAVAILABLE — NO MAPPED FUTURES INSTRUMENT',
                        classification='UNAVAILABLE')
        try:
            frame=self.broker.history(future,now,minutes=15,lookback_days=3,oi=True)
            today=frame[(frame.index.date==now.date()) &
                        (frame.index+pd.Timedelta(minutes=15)<=pd.Timestamp(now))]
            if len(today)<2 or 'oi' not in today.columns:
                return dict(status='UNAVAILABLE — COMPLETED SAME-DAY FUTURES OI INSUFFICIENT',
                            classification='UNAVAILABLE')
            recent=today.iloc[-1];previous=today.iloc[-2]
            age=(pd.Timestamp(now)-today.index[-1]).total_seconds()/60
            if age>45:return dict(status='UNAVAILABLE — STALE FUTURES OI',classification='UNAVAILABLE')
            oi_change=float(recent.oi)-float(previous.oi)
            price_change=float(recent.close)-float(previous.close)
            if oi_change>0 and price_change>0:position='LONG BUILD-UP'
            elif oi_change<0 and price_change>0:position='SHORT COVERING'
            elif oi_change>0 and price_change<0:position='SHORT BUILD-UP'
            elif oi_change<0 and price_change<0:position='LONG UNWINDING'
            else:position='MIXED'
            return dict(status='OBSERVED FUTURES OI, INTRADAY PROXY',
                classification=position,oi_change=round(oi_change,2),
                futures_price_change=round(price_change,2),
                candle_asof=today.index[-1].isoformat(),
                note='Two completed 15m futures bars only; not a verified full-day institution buildup')
        except (BrokerUnavailable,KeyError,ValueError,TypeError,IndexError):
            return dict(status='UNAVAILABLE — Dhan futures OI not verified',
                        classification='UNAVAILABLE')

    def scan_btst_closing(self,now):
        """Independent 14:30 / 15:05 / 15:20 BTST; old BTST is untouched."""
        now=now.astimezone(IST)
        minutes=now.hour*60+now.minute
        if minutes<14*60+30 or minutes>15*60+30:
            return dict(status='OUTSIDE BTST PRE-CLOSE WINDOW',candidates=[],confirmed=[])
        all_items={str(x['id']):x for x in self.instruments()
                   if x.get('kind')=='stock' and x.get('id')}
        selected=[];seen=set()
        def add(item):
            if not isinstance(item,dict):return
            key=str(item.get('id'))
            if key in all_items and key not in seen:
                seen.add(key);selected.append(all_items[key])
        # Quote selection is a single Dhan batch, not 200 historical scans.
        if callable(getattr(self.broker,'market_quotes',None)):
            try:
                quote_items=list(all_items.values())
                quotes=self.broker.market_quotes(quote_items[:500],now)
                for item in sorted(quote_items,key=lambda x:
                         quotes.get(str(x['id']),{}).get('change_pct',-999),reverse=True):
                    if quotes.get(str(item['id']),{}).get('change_pct',0)>0:add(item)
                    if len(selected)>=10:break
            except (BrokerUnavailable,ValueError,KeyError,TypeError):pass
        previous=self.snapshot('pre-market')
        mapped={_norm(x['symbol']):x for x in all_items.values()}
        for row in previous.get('gainers',[]):
            if isinstance(row,dict):
                item=mapped.get(_norm(row.get('symbol','')))
                add(item)
        if self._shortlist_date==now.date().isoformat():
            for item in self._shortlist_up:add(item)
        try:fallback=self._stock_list()
        except (BrokerUnavailable,ValueError,TypeError):fallback=[]
        for item in fallback:add(item)
        try:limit=max(1,min(25,int(os.getenv('INSIGHTS_BTST_CLOSING_MAX_SYMBOLS','16'))))
        except (ValueError,TypeError):limit=16
        selected=selected[:limit]
        nifty,sectors=self._context()
        mapping=_sector_map()
        nifty_ret=(nifty.get('session_change') if nifty and
           nifty.get('session_date')==now.date().isoformat() and
           recent_context(nifty,now) else None)
        path=os.getenv('INSIGHTS_LICENSED_DELIVERY_FILE','')
        try:delivery=json.loads(Path(path).read_text('utf-8')) if path else {}
        except (OSError,ValueError,TypeError):delivery={}
        delivery_current=delivery.get('date')==now.date().isoformat()
        previous_current=delivery.get('previous_date') is not None and isinstance(delivery.get('previous_values'),dict)
        values=(delivery.get('values') or {}) if delivery_current else {}
        previous_values=(delivery.get('previous_values') or {}) if previous_current else {}
        ranked=[];unavailable=0;missing_volume=0
        for item in selected:
            try:
                five=self.broker.history(item,now,minutes=5,lookback_days=50)
                # Last completed 5m bar must be from this session.
                if not recent_frame(five,now,5,20):unavailable+=1;continue
                daily=self.broker.daily(item,now,days=130)
                key=item['symbol'];ticker=item.get('ticker','')
                mapped_sector=mapping.get(_norm(key),mapping.get(_norm(ticker),''))
                sector=sectors.get(mapped_sector)
                sector_ret=(sector.get('session_change') if sector
                    and sector.get('session_date')==now.date().isoformat()
                    and recent_context(sector,now) else None)
                result=btst_closing.evaluate(five,daily,now,key,
                    nifty_change=nifty_ret,sector_change=sector_ret,
                    delivery_pct=values.get(key,values.get(ticker)),
                    previous_delivery_pct=previous_values.get(key,previous_values.get(ticker)),
                    context=dict(gift_nifty='UNAVAILABLE — NO VERIFIED FEED',
                      us_futures='UNAVAILABLE — NO VERIFIED FEED',
                      earnings_and_news='UNAVAILABLE — NO TIMESTAMPED CATALYST FEED',
                      sector_bias='OBSERVED' if sector_ret is not None else 'NOT VERIFIED',
                      weekend_risk='FRIDAY / WEEKEND' if now.weekday()==4 else 'OVERNIGHT'))
                if result['status']=='UNAVAILABLE':
                    unavailable+=1;continue
                if result['matched_volume']['count']<15:missing_volume+=1
                result.update(instrument_id=item.get('id'),segment=item.get('segment'),
                    instrument_type=item.get('instrument'))
                te.attach(result,item,[te.chart(five.tail(320),'5m',item,now,_holiday_set()),te.chart(daily,'daily',item,now,_holiday_set())])
                result.update(gap_risk=te.overnight_risk(daily,now),delivery_verified=delivery_current and te.number(values.get(key,values.get(ticker))) is not None,tick_size=item.get('tick_size'))
                ranked.append((result,item))
            except (BrokerUnavailable,ValueError,KeyError,TypeError,IndexError):
                unavailable+=1
        ranked.sort(key=lambda pair:pair[0]['research_score'],reverse=True)
        # Optional futures data for top research names only, not a
        # mandatory gate and not the source of a claimed 'trade probability'.
        for result,item in ranked[:5]:
            result['futures_oi']=self._btst_closing_oi(item,now)
        signals=[x for x,_ in ranked]
        confirmed=[x for x in signals if x['status'].startswith('CONFIRMED')]
        payload=dict(
            status=('CONFIRMED PRE-CLOSE RESEARCH — NOT ORDERS' if confirmed else
               'PRELIMINARY BTST WATCHLIST' if minutes<15*60+5 else
               'BTST WATCH — NO FULLY QUALIFIED CLOSE-STRENGTH SETUPS'),
            phase=('PRELIMINARY' if minutes<15*60+5 else
                    'FINAL PRE-CLOSE' if minutes>=15*60+20 else 'CONFIRMATION'),
            candidates=signals[:10],confirmed=confirmed[:5],
            inspected=len(selected),assessed=len(signals),unavailable_count=unavailable,
            missing_matched_volume=missing_volume,
            data_asof=now.isoformat(),
            note='Independent layer; previous strict BTST signals are unchanged. '
                 '5m candles are pre-close observations, not official exchange close. '
                 'Futures OI, delivery, sector, news and globals are optional and explicitly labelled.')
        self._update('btst-closing',payload,now)
        return payload

    def scan_btst(self,now):
        if not (15,0)<=(now.hour,now.minute)<(15,25):
            data=dict(signals=[],status='Outside the 15:00–15:25 IST BTST entry window')
            self._update('btst',data,now)
            return data
        _,sectors=self._context();mapping=_sector_map();picks=[];skipped=0
        if self._shortlist_date!=now.date().isoformat() or not self._shortlist_finalized:
            data=dict(signals=[],status='BTST WAITING FOR STORED LIQUIDITY SHORTLIST',
                      scanned=0,blocked=0)
            self._update('btst',data,now)
            return data
        stocks=list(self._shortlist)
        depth_snapshots={}
        if hasattr(self.broker,'depth_snapshots'):
            try:depth_snapshots=self.broker.depth_snapshots(stocks,now)
            except (BrokerUnavailable,ValueError,TypeError):pass
        path=os.getenv('INSIGHTS_LICENSED_DELIVERY_FILE','')
        try:delivery=json.loads(Path(path).read_text('utf-8')) if path else {}
        except (OSError,ValueError,TypeError):delivery={}
        current=delivery.get('date')==now.date().isoformat()
        for item in stocks:
            sec=sectors.get(mapping.get(_norm(item['symbol']),mapping.get(_norm(item.get('ticker','')),'')))
            vals=(delivery.get('values') or {})
            dp=vals.get(item['symbol'],vals.get(item.get('ticker',''))) if current else None
            if not sec or not recent_context(sec,now) or dp is None:
                skipped+=1
                continue
            try:
                f=self.broker.history(item,now,minutes=5,lookback_days=50)
                if not recent_frame(f,now,5,20):
                    skipped+=1
                    continue
                daily=self.broker.daily(item,now,days=120)
                h15=self.broker.history(item,now,minutes=15,lookback_days=12)
                h60=self.broker.history(item,now,minutes=60,lookback_days=30)
                if not recent_frame(h15,now,15,35) or not advanced_smc.btst_confirm(h15,h60,daily,now):
                    skipped+=1
                    continue
                # Historical intraday data is required to compare matching 15:00 volume.
                complete={}
                for day,g in f.groupby(f.index.normalize()):
                    matched=g[(g.index.hour*60+g.index.minute>=555)&(g.index.hour*60+g.index.minute<900)]
                    if len(matched)==69 and matched.index[0]==day+pd.Timedelta(hours=9,minutes=15) and matched.index[-1]==day+pd.Timedelta(hours=14,minutes=55):
                        complete[day.date()]=float(matched.volume.sum())
                daily['volume_1500']=[complete.get(d.date(),float('nan')) for d in daily.index]
                if daily.volume_1500.tail(20).isna().any():skipped+=1;continue
                signal=equity.btst(daily,f,item['symbol'],now,delivery_pct=dp,sector_return=sec['session_change'])
                if signal:
                    depth=depth_snapshots.get(str(item['id'])) if depth_snapshots else None
                    ratio=depth.get('bid_ask_ratio') if depth and depth.get('verified') else None
                    if ratio is not None and ratio<.83:
                        skipped+=1  # resting depth contradicts a long-side BTST scenario
                        continue
                    signal.update(backtest_status='UNVALIDATED',instrument_id=item['id'],
                        segment=item['segment'],instrument_type=item['instrument'],
                        mtf={'15m':'UP','60m':'UP','Daily':'UP','Weekly':'UP'},
                        order_flow_proxy='Resting five-level bid/ask depth — NOT executed trade delta'
                            if ratio is not None else 'UNAVAILABLE; dated delivery + matched-time volume only',
                        order_flow_ratio=ratio,quote_freshness='COMPLETED CASH CANDLES')
                    te.attach(signal,item,[te.chart(f.tail(320),'5m',item,now,_holiday_set()),te.chart(daily,'daily',item,now,_holiday_set())])
                    signal.update(gap_risk=te.overnight_risk(daily,now),delivery_verified=te.number(dp) is not None,tick_size=item.get('tick_size'))
                    self.journal.record(signal);picks.append(signal)
            except (BrokerUnavailable,ValueError,KeyError):skipped+=1
        picks.sort(key=lambda x:x['confidence'],reverse=True)
        status='RESEARCH ONLY — BACKTEST VALIDATION REQUIRED' if picks else 'NO QUALIFIED BTST: requires Dhan matched-time history + licensed dated delivery data'
        data=dict(signals=picks[:10],status=status,scanned=len(stocks),blocked=skipped,
                  shortlisted=len(stocks),mtf='15m+60m+Daily+completed Weekly',
                  order_flow_proxy='Relative volume/delivery; no true transaction delta')
        self._update('btst',data,now)
        return data

    def analyse_choices(self,now=None):
        """Cached one-batch mover selection, never a full-universe candle scan."""
        from insights import analyse_workflow
        now=now or datetime.now(IST)
        tick=time.monotonic()
        with self._lock:
            if self._analyse_choices_cache[1] and 0<=tick-self._analyse_choices_cache[0]<60:
                return dict(self._analyse_choices_cache[1])
        result=analyse_workflow.choices(self,now,_holiday_set())
        with self._lock:self._analyse_choices_cache=(tick,result)
        return dict(result)

    def analyse_renko(self,symbol,now=None,expiry=None,box=None):
        from insights import analyse_workflow
        return analyse_workflow.renko_chart(self,symbol,now or datetime.now(IST),expiry,_holiday_set(),box)

    def analyse_chart(self,symbol,tf,now=None):
        from insights import analyse_workflow
        return dict(analyse_workflow.price_chart(self,symbol,tf,now or datetime.now(IST),_holiday_set()),disclaimer=DISCLAIMER)

    def analyse(self,symbol,now=None,expiry=None,record=True):
        from insights import analyse_workflow
        now=now or datetime.now(IST)
        result=dict(analyse_workflow.analyse(
            self,symbol,now,expiry,_holiday_set(),_norm,record=record),
            disclaimer=DISCLAIMER)
        plan=result.get('entry_plan')
        if record and isinstance(plan,dict) and plan.get('entry'):
            self._update('analyse-notification',dict(signals=[dict(plan,symbol=result.get('symbol',symbol),strategy='Analyse conditional scenario',reasons=result.get('reasons',[]),status='CONDITIONAL UNDERLYING RESEARCH')]),now)
        return result

    def _start_premarket_rebuild(self,local,why='late start'):
        """Rebuild an old Pre-Market list outside the scheduler. Started at 09:12 on 22 Dec 2026, the rebuild ran inside the
        scheduler and held the scan lock past 09:15 for over 12 minutes: no Dashboard, Index Options or Intraday scan was
        saved until it ended. In the background it takes the lock one share at a time and steps aside for scheduled scans."""
        t=getattr(self,'_premarket_thread',None)
        if t is not None and t.is_alive():return False
        def run():
            try:self.scan_premarket(datetime.now(IST),background=True)
            except (BrokerUnavailable,ValueError,KeyError,TypeError,OSError) as exc:
                with self._lock:self._last_error='premarket (background): '+str(exc)[:160]
        self._premarket_thread=threading.Thread(target=run,name='PremarketRebuild',daemon=True)
        self._premarket_thread.start()
        with self._lock:self._manual_refresh['pre-market']=dict(status='REBUILDING IN THE BACKGROUND',reason=why,started=local.isoformat(timespec='seconds'))
        return True

    def _evening_table_coming(self,local,expected):
        """After a start in the evening or at a weekend the table of all prices is made first (two or three minutes): worth waiting for, up to twenty minutes."""
        sm=getattr(self,'smart_money',None)
        if sm is None or time.monotonic()-self._born>1200:return False
        try:
            want=sm.expected_day(local);have=(sm.daily() or {}).get('asof') or ''
            return bool(sm.has_history() and want and str(want)>=expected and have<expected)
        except Exception:return False

    def premarket_rebuilding(self):
        t=getattr(self,'_premarket_thread',None)
        return bool(t is not None and t.is_alive())

    def scan_premarket(self,now,background=False):
        """Dated latest-completed-session stock watchlist, never trade signals.

        No current-session quotes or future daily candle is used. Run on
        after hours or before open; bounded universe and no intraday
        scanner cap changes. Results persist in read-only snapshot memory.
        """
        now=now.astimezone(IST)
        all_stocks=[x for x in self.instruments() if x.get('kind')=='stock']
        if WATCHLIST:
            wanted={_norm(v) for v in WATCHLIST}
            all_stocks=[x for x in all_stocks if _norm(x['symbol']) in wanted
                        or _norm(x.get('ticker','')) in wanted]
        try:maximum=max(1,min(250,int(os.getenv('INSIGHTS_PREMARKET_MAX_SYMBOLS','220'))))
        except (ValueError,TypeError):maximum=220
        # Sort by symbol only for deterministic sampling; mapped NSE
        # F&O stock universe is small enough for near-complete coverage.
        universe=sorted(all_stocks,key=lambda x:_norm(x['symbol']))[:maximum]
        rows=[];unavailable=0;short=0;stale=0;audit=[]
        expected=completed_session(now,_holiday_set())
        table=premarket_setups.evening_table(self.root,expected)          # all shares at once, without a request; Dhan only until the evening table has the day
        for item in universe:
            try:
                known=table(item.get('ticker') or item['symbol']) if table else None
                if known is not None:daily=known
                elif background:                                 # one share at a time; scheduled scans go first
                    if not self._job_lock.acquire(timeout=120):
                        unavailable+=1;audit.append(dict(symbol=item['symbol'],ticker=item.get('ticker',''),status='SOURCE ERROR',reason='Scan lock busy for 2 minutes'));continue
                    try:daily=premarket_setups.fetch_daily(self.broker,item,now)
                    finally:self._job_lock.release()
                else:
                    self._breathe('premarket-scan')
                    daily=premarket_setups.fetch_daily(self.broker,item,now)
                try:premarket_setups.prepare(daily,now)
                except (ValueError,TypeError) as exc:
                    short+=1;audit.append(dict(symbol=item['symbol'],ticker=item.get('ticker',''),status='INVALID / SHORT HISTORY',reason=str(exc)));continue
                row=premarket.evaluate(daily,item['symbol'],now)
                if row is None:
                    short+=1;audit.append(dict(symbol=item['symbol'],ticker=item.get('ticker',''),status='INVALID HISTORY',reason='Daily validation failed'));continue
                if row['previous_session']!=expected.isoformat():
                    stale+=1;audit.append(dict(symbol=item['symbol'],ticker=item.get('ticker',''),status='STALE DAILY DATA',reason='Expected '+expected.isoformat()+'; got '+row['previous_session']));continue
                row['instrument_id']=str(item.get('id',''))
                row['ticker']=item.get('ticker',item['symbol'])
                audit.append(dict(symbol=item['symbol'],ticker=row['ticker'],status='SETUP MATCH' if row['setups'] else 'NO SETUP',reason='; '.join(s['strategy'] for s in row['setups']) or '; '.join(row['setup_exclusions'])))
                cal=_holiday_set()
                day_end=datetime.combine(expected,datetime.min.time(),IST).replace(hour=15,minute=40)
                te.attach(row,item,[te.chart(daily,'daily',item,min(now,day_end),cal)])
                rows.append(row)
            except (BrokerUnavailable,ValueError,KeyError,TypeError,IndexError):
                unavailable+=1
                audit.append(dict(symbol=item['symbol'],ticker=item.get('ticker',''),status='SOURCE ERROR',reason='Broker daily request or mapping failed; check data entitlement, connection and mapping'))
        ranked=premarket.rank(rows,now.isoformat(),limit=10)
        dates={x['previous_session'] for x in rows}
        payload=dict(ranked,universe=len(universe),available_instrument_master=len(all_stocks),
            assessed=len(rows),unavailable_count=unavailable,insufficient_history=short,stale_count=stale,
            scan_version=premarket_setups.VERSION,audit=audit,expected_session=expected.isoformat(),
            coverage_pct=round(100*len(rows)/len(universe),1) if universe else 0,
            previous_session=max(dates) if dates else None,
            mixed_data_dates=len(dates)>1,
            watchlist_date=expected.isoformat(),
            status='SAVED COMPLETED-SESSION WATCHLIST — NOT A TRADE' if rows
                 else 'NO VERIFIED PRIOR-SESSION WATCHLIST DATA',
            note='Setup candidates require liquidity and compression or volume-confirmed breaks. Prior-day momentum ranks remain separate. Watch levels are not entries; live confirmation is required.')
        if hasattr(self,'tab_integration'):
            cal=_holiday_set(); day=next_day(expected,cal)
            if day:
                cutoff=datetime.combine(day,datetime.min.time(),IST).replace(hour=8)
                for row in rows:
                    observed=self.tab_integration.store.observations('NSE_EQ:'+row['instrument_id'],min(now,cutoff))
                    row['preopen_risk']={k:observed[k] for k in ('fo_ban','corporate_action_in_window','result_in_window') if k in observed}
        kept=self.snapshot('pre-market')                                     # a later scan that got fewer shares never replaces a fuller list of the same session
        if (kept.get('previous_session')==payload['previous_session']==expected.isoformat() and kept.get('scan_version')==premarket_setups.VERSION
                and not kept.get('mixed_data_dates') and (kept.get('assessed') or 0)>len(rows)):return kept
        self._update('pre-market',payload,now)
        # Atomic local cache. A crash may leave the old watchlist, which
        # the morning scheduler validates against the expected session.
        try:
            temp=self._premarket_path.with_suffix('.json.tmp')
            temp.write_text(json.dumps(self.snapshot('pre-market'),
                ensure_ascii=False,allow_nan=False),encoding='utf-8')
            temp.replace(self._premarket_path)
            if rows and not payload['mixed_data_dates']:
                archive=self.root/'premarket_archive';archive.mkdir(parents=True,exist_ok=True)
                target=archive/(expected.isoformat()+'.json')
                saved=archive/(expected.isoformat()+'.tmp')
                saved.write_text(json.dumps(self.snapshot('pre-market'),ensure_ascii=False,allow_nan=False),encoding='utf-8');saved.replace(target)
        except (OSError,ValueError,TypeError):
            pass
        return payload

    def _opening_setups(self,item,now,cash_five=None):
        """First-5m and first-red-bar directional watches, independent of OI gates.

        Missing or contradicting option chain info never suppresses an
        observed completed-candle watch. It does prevent option-readiness.
        """
        now=now.astimezone(IST)
        try:
            five=cash_five if cash_five is not None else self.broker.history(
                item,now,minutes=5,lookback_days=3)
            if not recent_frame(five,now,5,20):
                return [dict(strategy=name,key=key,state='DATA_UNAVAILABLE',
                             underlying=item['symbol'],side=None,
                             reason='Missing fresh regular-session 5m underlying candles',
                             quote_freshness='NOT VERIFIED')
                        for key,name in (('first5',opening_redbar.FIRST),
                                         ('redbar',opening_redbar.REDBAR))]
        except (BrokerUnavailable,ValueError,KeyError,TypeError):
            return [dict(strategy=name,key=key,state='DATA_UNAVAILABLE',
                         underlying=item['symbol'],side=None,
                         reason='Dhan 5m underlying history unavailable',
                         quote_freshness='NOT VERIFIED')
                    for key,name in (('first5',opening_redbar.FIRST),
                                     ('redbar',opening_redbar.REDBAR))]
        rows=opening_redbar.evaluate(five,now)
        chart=five[(five.index.date==now.date())&
                   (five.index+pd.Timedelta(minutes=5)<=pd.Timestamp(now))]
        chart_candles=[dict(time=int(t.timestamp()),open=round(float(v.open),2),
                            high=round(float(v.high),2),low=round(float(v.low),2),
                            close=round(float(v.close),2))
                       for t,v in chart.tail(78).iterrows()]
        layer=cycle_wave.assess(five,now)
        for row in rows:
            row.update(underlying=item['symbol'],spot_candles=chart_candles,
                       gann_wave=layer,
                       premium_status='UNVERIFIED — SPOT LEVELS ARE NOT OPTION PREMIUM PRICES',
                       trade_status=('SPOT DIRECTION WATCH — OPTIONS UNVERIFIED'
                         if row.get('state')=='DIRECTION_READY'
                         else 'WAITING / NO TRADE — NO VERIFIED OPTION ENTRY'))
        qualified=[x for x in rows if x.get('state')=='DIRECTION_READY']
        if not qualified:return rows
        try:
            expiries=self.broker.expiry_list(item)
            expiry=next((x for x in sorted(expiries) if x>=now.date().isoformat()),None)
            if not expiry:return rows
            chain=self.broker.option_chain(item,expiry)
            oc=chain.get('oc') if isinstance(chain,dict) else None
            if not isinstance(oc,dict):return rows
            strikes=[]
            for strike,legs in oc.items():
                try:val=float(strike)
                except (ValueError,TypeError):continue
                if val>0 and isinstance(legs,dict):strikes.append((val,legs))
            if not strikes:return rows
            for row in qualified:
                near=min(strikes,key=lambda pair:abs(pair[0]-row['spot_price']))
                leg=near[1].get(row['side'].lower()) or {}
                if not isinstance(leg,dict) or not leg.get('security_id'):
                    row['trade_status']='SPOT DIRECTION WATCH — OPTION CONTRACT UNAVAILABLE'
                    continue
                row['option_contract']=dict(strike=near[0],expiry=expiry,side=row['side'],
                    security_id=str(leg['security_id']),symbol=item['symbol'])
                row['trade_status']='SPOT DIRECTION WATCH — ATM CONTRACT FOUND, PREMIUM AGE UNVERIFIED'
                row['oi']=fib_oi.chain_evidence(chain,row['side'],row['spot_price'])
        except (BrokerUnavailable,ValueError,KeyError,TypeError,IndexError):
            for row in qualified:
                row['trade_status']='SPOT DIRECTION WATCH — OPTION CHAIN UNAVAILABLE'
        return rows

    def _fib_setups(self,item,now,cash_five=None):
        """Independent 09:45 + 12:45 reference studies for spot/cash.

        At most one chain and one futures OI request per underlying, and
        ONLY after structural confirmation. Option quote age is unknown.
        Never use futures candles for the reference fib.
        """
        now=now.astimezone(IST)
        try:
            five=cash_five if cash_five is not None else self.broker.history(
                item,now,minutes=5,lookback_days=3)
            # Fail closed on old-session snapshots.
            if not recent_frame(five,now,5,20):return []
        except (BrokerUnavailable,ValueError,KeyError,TypeError):return []
        setups=[fib_smc.evaluate(five,now,key) for key in ('0945','1245')]
        layer=cycle_wave.assess(five,now)
        for setup in setups:setup['gann_wave']=layer
        # A compact SPOT/CASH candlestick chart, never a futures/options
        # proxy. Return completed current-session bars only.
        chart=five[(five.index.date==now.date())&
                   (five.index+pd.Timedelta(minutes=5)<=pd.Timestamp(now))]
        chart_candles=[dict(time=int(t.timestamp()),open=round(float(r.open),2),
                            high=round(float(r.high),2),low=round(float(r.low),2),
                            close=round(float(r.close),2))
                       for t,r in chart.tail(80).iterrows()]
        for setup in setups:setup['spot_candles']=chart_candles
        if not any(x.get('state')=='STRUCTURE_READY' for x in setups):
            return [dict(x,trade_status='WATCH_ONLY — NO CONFIRMED FIB/SMC',
                         underlying=item['symbol']) for x in setups]
        future=item.get('future')
        if not future and item.get('kind')=='index' and hasattr(self.broker,'index_future'):
            try:future=self.broker.index_future(item,now)
            except (BrokerUnavailable,ValueError,KeyError,TypeError):future=None
        fut=None
        if future:
            try:fut=self.broker.history(future,now,minutes=15,lookback_days=8,oi=True)
            except (BrokerUnavailable,ValueError,KeyError,TypeError):pass
        chain=None;expiry=None
        try:
            expiries=self.broker.expiry_list(item)
            expiry=next((x for x in sorted(expiries) if x>=now.date().isoformat()),None)
            if expiry:chain=self.broker.option_chain(item,expiry)
        except (BrokerUnavailable,ValueError,KeyError,TypeError):pass
        results=[]
        for row in setups:
            if row.get('state')=='STRUCTURE_READY':
                side=row.get('side')
                ev=fib_oi.futures_evidence(fut,side,now)
                verified=fib_oi.decide(row,chain,ev)
            else:
                verified=fib_oi.decide(row)
            verified['underlying']=item['symbol']
            verified['expiry']=expiry
            verified['premium_status']='UNVERIFIED — DO NOT USE SPOT LEVELS AS OPTION PREMIUM PRICES'
            results.append(verified)
        return results

    def request_index_refresh(self):
        now=datetime.now(IST)
        if not is_market_session(now,_holiday_set()):return dict(status='BLOCKED',error='Verified market session required')
        if not self._job_lock.acquire(timeout=10,priority=True):return dict(status='BUSY',error='Another Dhan scan is running; automatic index scan will catch up')
        def work():
            try:self.scan_index_options(datetime.now(IST))
            except Exception:
                with self._lock:self._last_error='index-options: manual refresh failed; check source data'
            finally:self._job_lock.release()
        threading.Thread(target=work,daemon=True,name='IndexManualRefresh').start()
        return dict(status='STARTED')

    def scan_index_options(self,now):
        now=now.astimezone(IST)
        d=self.snapshot('dashboard');indices=d.get('indices',[]);signals=[];fib_setups=[];opening_setups=[];scan_issues=[];premium_rows=[]
        # Independent of the previous trend score: an intraday Fib reversal
        # must not disappear simply because dashboard bias is Sideways.
        try:
            available=[x for x in self.instruments() if x.get('kind')=='index'
                       and _norm(x['symbol']) in
                       ('NIFTY','NIFTY50','BANKNIFTY','NIFTYBANK','SENSEX')]
        except BrokerUnavailable:
            available=[]
        seen=set()
        for item in available:
            norm=_norm(item['symbol'])
            if norm in seen:continue
            seen.add(norm)
            try:
                five=self.broker.history(item,now,minutes=5,lookback_days=8)
                if isinstance(five,pd.DataFrame) and isinstance(five.index,pd.DatetimeIndex) and five.index.tz is not None:
                    five=five.copy();five.index=five.index.tz_convert(IST)
                    five=five[five.index+pd.Timedelta(minutes=5)<=pd.Timestamp(now)]
                if five is None:raise ValueError('No five-minute history returned')
                opening_rows=self._opening_setups(item,now,cash_five=five)
                opening_setups.extend(opening_rows)
                fib_rows=self._fib_setups(item,now,cash_five=five)
                fib_setups.extend(fib_rows)
                premiums=index_premium.assess(self.broker,item,five,opening_rows+fib_rows,now,_holiday_set())
                charts=[te.chart(five.tail(320),'5m',item,now,_holiday_set())]
                for r in premiums:te.attach(r,item,charts)
                premium_rows.extend(premiums)
                if not fib_rows:scan_issues.append(item['symbol']+': Fibonacci input is missing or stale; opening rows explain candle readiness.')
            except (BrokerUnavailable,ValueError,KeyError,TypeError,IndexError):
                scan_issues.append(item['symbol']+': five-minute history unavailable; check Dhan data access and mapping.')
                for key,name in (('first5',opening_redbar.FIRST),('redbar',opening_redbar.REDBAR)):
                    opening_setups.append(dict(key=key,strategy=name,underlying=item['symbol'],state='DATA_UNAVAILABLE',reason='Dhan five-minute history failed; no entry inferred'))
        mapped={_norm(x['symbol']) for x in available}
        for label,aliases in [('NIFTY',{'NIFTY','NIFTY50'}),('BANKNIFTY',{'BANKNIFTY','NIFTYBANK'}),('SENSEX',{'SENSEX'})]:
            if not mapped.intersection(aliases):scan_issues.append(label+': index instrument mapping unavailable')
        signals=[r for r in premium_rows if r.get('entry') is not None and not r.get('blockers')]
        phase='INDEPENDENT MAPPED INDEX SCAN'
        self._update('index-options',dict(signals=signals,premium_rows=premium_rows,fib_setups=fib_setups,
              opening_setups=opening_setups,opening_ready=sum(x.get('state')=='DIRECTION_READY' for x in opening_setups),
              status=phase+(' — ATM PREMIUM SETUPS' if signals else ' — WAIT; SEE PREMIUM BLOCKERS'),
              phase=phase,scan_issues=scan_issues,scanned=len(available),qualified=len(signals),mtf='5m+15m+60m',
              note='Rechecked every 5 minutes. Strike identifies the ATM contract; entry/SL/targets are OPTION PREMIUMS. False-move checks are filters, not guarantees. No orders placed'),now)
        return signals

    def scan_fo(self,now):
        now=now.astimezone(IST)
        signals=[];unavailable=0;fib_setups=[];opening_setups=[]
        oi_rows=[];front_interest={}
        selected=self.liquidity.selected('fo-stocks',now)
        picks=list(selected)
        for item in picks:
            self._breathe('fo-liquidity-monitor')           # about ten Dhan reads a share: let waiting batches in between shares
            opening_setups.extend(self._opening_setups(item,now))
            fib_setups.extend(self._fib_setups(item,now))
            future=item.get('future')
            if not future:unavailable+=1;continue
            try:
                f=self.broker.history(future,now,minutes=15,lookback_days=8,oi=True)
                if not recent_frame(f,now,15,35):
                    unavailable+=1
                    continue
                f=f[f.index+pd.Timedelta(minutes=15)<=now]
                oi_class=te.oi_state(f)
                if oi_class:oi_rows.append(dict(symbol=item['symbol'],regime=oi_class,asof=(f.index[-1]+pd.Timedelta(minutes=15)).isoformat()))
                s=futures.buildup(f,item['symbol'],now)
                if not s:continue
                five=self.broker.history(item,now,minutes=5,lookback_days=8)
                if not recent_frame(five,now,5,20):continue
                smc=advanced_smc.structure(five,now)
                if not smc.get('available') or smc['rvol']<1.5:continue
                if s['direction']=='CE' and not smc['up_breakout']:continue
                if s['direction']=='PE' and not smc['down_breakdown']:continue
                h15=self.broker.history(item,now,minutes=15,lookback_days=12)
                h60=self.broker.history(item,now,minutes=60,lookback_days=30)
                if not recent_frame(h15,now,15,35) or not recent_frame(h60,now,60,125):continue
                expected='UP' if s['direction']=='CE' else 'DOWN'
                if advanced_smc.trend(h15)!=expected or advanced_smc.trend(h60)!=expected:continue
                exps=self.broker.expiry_list(item)
                expiry=next((x for x in sorted(exps) if x>now.date().isoformat()),None)
                if not expiry:continue
                chain=self.broker.option_chain(item,expiry)
                plan=options.option_plan(chain,item['symbol'],'Uptrend' if s['direction']=='CE' else 'Downtrend',expiry,now,side_override=s['direction'])
                if not plan:continue
                quality=fo_selection.quality(plan,chain,smc,s)
                if quality is None:continue
                plan.update(quality)
                plan.update(strategy=futures.NAME,version=futures.VERSION,
                   reasons=s['reasons']+plan['reasons'],backtest_status='UNVALIDATED',
                   status='HYPOTHETICAL — OPTION QUOTE AGE NOT VERIFIED',
                   instrument_id=plan['security_id'],segment='NSE_FNO',
                   instrument_type='OPTSTK',quote_freshness='NOT VERIFIED',
                   research_only=True,mtf={'5m':s['direction'],'15m':expected,'60m':expected},
                   smc=dict(bos_up=smc['bos_up'],bos_down=smc['bos_down'],
                            choch_up=smc['choch_up'],choch_down=smc['choch_down'],
                            fvg_up=smc['fvg_up'],fvg_down=smc['fvg_down'],rvol=smc['rvol']),
                   order_flow_proxy='FUTURES OI BUILDUP + CHAIN OI; NOT TRADE DELTA')
                plan['risk_context']={'oi_buildup':oi_class,'rollover_pct':None}
                if 'oi' in f and not f.empty:
                    front_interest[item['symbol']]=(item,future,f.index[-1],te.number(f.oi.iloc[-1]))
                chain_info=options.chain_metrics(chain)
                plan.update(pcr=chain_info['pcr'],max_pain=chain_info['max_pain'])
                term=getattr(self.broker,'option_terms',None)
                if callable(term):plan.update(term(item,plan['security_id'],expiry,plan['strike'],plan['direction']))
                contract={'id':plan['security_id'],'segment':'NSE_FNO','instrument':'OPTSTK','kind':'option','symbol':plan['symbol']}
                if callable(getattr(self.broker,'market_quotes',None)):
                    try:
                        quotes=self.broker.market_quotes([contract],now)
                        _,ask,stamp=index_premium.quote_values(quotes.get(str(contract['id'])),now)
                        plan['quote_verified']=abs(ask-plan['entry'])<=.001
                        plan['quote_asof']=stamp
                    except (BrokerUnavailable,ValueError,KeyError,TypeError):plan['quote_verified']=False
                te.attach(plan,item,[te.chart(five.tail(320),'5m',item,now,_holiday_set()),te.chart(h15.tail(320),'15m',item,now,_holiday_set())])
                signals.append(cycle_wave.annotate(plan,five,now))
            except (BrokerUnavailable,ValueError,KeyError):unavailable+=1
        eligible=len(signals)
        signals=fo_selection.top_eight(signals)
        resolve=getattr(self.broker,'next_stock_future',None)
        for row in signals:
            if not callable(resolve) or row['underlying'] not in front_interest:continue
            item,front,stamp,a=front_interest[row['underlying']]
            try:
                following=resolve(item,front,now)
                if not following or a is None or a<0:continue
                hist=self.broker.history(following,now,minutes=15,lookback_days=3,oi=True)
                if hist is None or hist.index.has_duplicates or stamp not in hist.index:continue
                b=te.number(hist.at[stamp,'oi'])
                if b is not None and b>=0 and a+b>0:
                    row['risk_context'].update(rollover_pct=round(100*b/(a+b),2),rollover_at=(stamp+pd.Timedelta(minutes=15)).isoformat())
            except (BrokerUnavailable,TypeError,ValueError,KeyError,AttributeError):continue
        chosen={p['underlying'] for p in signals}
        opening_setups=[r for r in opening_setups if r.get('underlying') in chosen]
        fib_setups=[r for r in fib_setups if r.get('underlying') in chosen]
        phase='TOP 8 QUALIFIED F&O RESEARCH PICKS'
        self._update('fo-stocks',dict(signals=signals,oi_regimes=oi_rows,fib_setups=fib_setups,
              opening_setups=opening_setups,opening_ready=sum(x.get('state')=='DIRECTION_READY' for x in opening_setups),
              status=f'{len(signals)}/8 QUALIFIED RESEARCH PICKS' if signals else 'NO F&O STOCKS PASS THE QUALITY FILTERS',
              phase=phase,scanned=len(picks),shortlisted=len(selected),shortlist_symbols=[x['symbol'] for x in selected],
              unavailable_count=unavailable,qualified=len(signals),eligible_before_cap=eligible,selection_limit=8,minimum_selection_score=75,mtf='15m+60m+Futures OI',
              note='At most 8 unique stocks, ranked by rule quality >=75/100; not a measured win rate. Requires futures OI, cash RVOL >=1.5, breakout, fresh 15m/60m trend agreement and option spread <=2%. Fewer appear when insufficient stocks qualify. Option quote age remains unverified; research scenarios only.'),now)
        return signals

    def reconcile_outcomes(self,now):
        # Observe completed 5m Dhan bars; both target and stop in one bar -> stop.
        # This is PAPER outcome observation, never broker fill confirmation.
        updated=0
        for record in self.journal.pending(limit=20):
            try:
                timestamp=pd.Timestamp(record['signal_at']).tz_convert(IST)
                if timestamp>=pd.Timestamp(now):continue
                item=dict(id=record['instrument_id'],segment=record['segment'],instrument=record['instrument_type'])
                if not all(item.values()):continue
                f=self.broker.history(item,now,minutes=5,lookback_days=min(75,max(6,(now.date()-timestamp.date()).days+2)))
                after=f[f.index>timestamp]
                if after.empty:continue
                entry=float(record['entry']);stop=float(record['sl']);target=float(record['t1']);sign=1 if record['direction'] in ('BUY','CE','PE') else -1
                # At most first 75 completed five-minute bars (intraday time exit).
                for ix,row in after.iloc[:75].iterrows():
                    stop_hit=(row.low<=stop if sign==1 else row.high>=stop)
                    target_hit=(row.high>=target if sign==1 else row.low<=target)
                    if stop_hit or target_hit:
                        outcome='SL' if stop_hit else 'T1';exit_price=stop if stop_hit else target
                        if self.journal.outcome(record['id'],outcome,str(ix),exit_price):updated+=1
                        break
                else:
                    if len(after)>=75:
                        last=after.iloc[74]
                        if self.journal.outcome(record['id'],'EXPIRED',str(after.index[74]),float(last.close)):updated+=1
            except (BrokerUnavailable,ValueError,TypeError,KeyError):continue
        return updated

    @staticmethod
    def _dated_research_bundle(environment_name):
        """Read only explicitly configured attributable local datasets."""
        name=os.getenv(environment_name,'')
        if not name:return None
        try:
            with Path(name).open(encoding='utf-8') as stream:
                source=json.load(stream)
            return source if isinstance(source,dict) else None
        except (OSError,ValueError,TypeError):
            return None

    def scan_longterm(self,now,selected=None,swing_only=False,swing_keys=None):
        """Swing-only shortlist checks, or the separate after-close research batch.

        Passing selected avoids broad discovery; swing_only preserves the
        Multibagger snapshot. Daily/weekly candle eligibility is unchanged.
        """
        now=now.astimezone(IST)
        if selected is None:
            all_stocks=(self.broker.longterm_instruments()
                        if hasattr(self.broker,'longterm_instruments')
                        else [x for x in self.instruments() if x.get('kind')=='stock'])
            if WATCHLIST:
                selected={_norm(v) for v in WATCHLIST}
                all_stocks=[x for x in all_stocks if
                    _norm(x['symbol']) in selected or _norm(x.get('ticker','')) in selected]
            # Separate limit from intraday's 30-stock deep analysis cap.
            # The available master may be only the F&O subset. Do not claim
            # comprehensive NSE/BSE coverage unless master supports that.
            try:maximum=max(1,min(500,int(os.getenv('INSIGHTS_LONGTERM_MAX_SYMBOLS','80'))))
            except (ValueError,TypeError):maximum=80
            fundamentals=self._dated_research_bundle('INSIGHTS_FUNDAMENTALS_FILE')
            funding_names=({_norm(k) for k in (fundamentals.get('symbols') or {})}
                           if isinstance(fundamentals,dict) else set())
            priority=lambda item:(
                _norm(item['symbol']) not in funding_names,
                _norm(item['symbol']),str(item['id']))
            nse=sorted((x for x in all_stocks if x.get('segment')=='NSE_EQ'),key=priority)
            bse=sorted((x for x in all_stocks if x.get('segment')=='BSE_EQ'),key=priority)
            if nse and bse and not WATCHLIST:
                nse_quota=max(1,round(maximum*.7))
                bse_quota=maximum-nse_quota
                selected=nse[:nse_quota]+bse[:bse_quota]
                extra=[x for x in nse[nse_quota:]+bse[bse_quota:] if x not in selected]
                universe=(selected+extra)[:maximum]
            else:
                universe=sorted(all_stocks,key=priority)[:maximum]
        else:
            all_stocks=list(selected);universe=list(selected)
            fundamentals=self._dated_research_bundle('INSIGHTS_FUNDAMENTALS_FILE')
        if swing_keys is not None:
            universe=list({liquidity_key(x):x for x in universe+self.liquidity.selected('swing-trades',now)}.values())
        surveillance=self._dated_research_bundle('INSIGHTS_SURVEILLANCE_FILE')
        # NIFTY 500 relative strength ranks must be independently sourced.
        rank_source=self._dated_research_bundle('INSIGHTS_RS_RANK_FILE')
        rank_rows=rank_source.get('ranks',{}) if isinstance(rank_source,dict) and str(rank_source.get('source','')).strip() else {}
        rank_date=rank_source.get('asof') if isinstance(rank_source,dict) else None
        if rank_date:
            try:
                age=(now.date()-datetime.strptime(rank_date,'%Y-%m-%d').date()).days
                if age<0 or age>45:rank_rows={}
            except (ValueError,TypeError):rank_rows={}
        swing_rows=[];multi_rows=[];opportunity_rows=[];guide_rows=[]
        # One historical NIFTY benchmark fetch per daily batch, not one
        # API request per candidate. Do not invent relative strength if
        # licensed benchmark candles are absent.
        benchmark=None
        try:
            benchmark_items=(self.instruments()
                if callable(getattr(self.broker,'instruments',None)) else [])
            nifty_item=next((x for x in benchmark_items
              if x.get('kind')=='index' and _norm(x['symbol']) in ('NIFTY','NIFTY50')),None)
            if nifty_item is not None:
                benchmark=self.broker.daily(nifty_item,now,days=1300)
        except (BrokerUnavailable,ValueError,KeyError,TypeError,IndexError):
            benchmark=None
        # Attributable disclosed NSE deals are optional *context* only:
        # no full-market FII flows are inferred from bulk/block trades.
        try:
            disclosed=self.fii_deals_manager.snapshot(now)
            verified_fpi_buys={_norm(x['symbol']) for x in disclosed.get('bought',[])
               if isinstance(x,dict) and
               0<=(now.date()-datetime.strptime(x['trade_date'],'%Y-%m-%d').date()).days<=20}
        except (OSError,ValueError,KeyError,TypeError):
            verified_fpi_buys=set()
        failures=0;insufficient=0
        for item in universe:
            self._breathe('longterm-scan')
            try:
                # At least 20 fully completed months for EMA20 and 300
                # completed sessions for 200-day/52w templates.
                daily=self.broker.daily(item,now,days=1300)
                if daily is None or len(daily)<260:
                    insufficient+=1
                    continue
                # Independent daily/weekly evidence; do not change existing
                # daily swing signal eligibility, entry, stop or 2R/3R.
                if swing_keys is None or liquidity_key(item) in swing_keys:
                    swing_matches=swing.scan(daily,item['symbol'],now)
                    opportunity=swing_opportunities.evaluate(daily,item['symbol'],now)
                    guide=swing_guide.evaluate(daily,item['symbol'],now,benchmark=benchmark)
                    if guide.get('matched_setups'):
                        guide_rows.append(guide)
                    include_opportunity=(opportunity['status']!='UNAVAILABLE' and
                        opportunity['setup']!='NO BULLISH SETUP')
                    if swing_matches or include_opportunity:
                        gann_layer=swing_gann_wave.assess(daily,now)
                        cal=_holiday_set()
                        charts=[te.chart(daily,tf,item,now,cal) for tf in ('daily','weekly')] if swing_matches or include_opportunity else []
                        rs=te.relative_strength(daily,benchmark,now,cal)
                        f=daily[daily.index.date<=completed_session(now,cal)]
                        atr_value=te.number((pd.concat([f.high-f.low,(f.high-f.close.shift()).abs(),(f.low-f.close.shift()).abs()],axis=1).max(axis=1)).ewm(alpha=1/14,adjust=False,min_periods=14).mean().iloc[-1]) if len(f) else None
                        for candidate in swing_matches:
                            enriched=dict(candidate)
                            enriched['swing_gann_wave']=gann_layer
                            enriched['gann_wave_alignment']=gann_layer['alignment']
                            te.attach(enriched,item,charts)
                            enriched.update(relative_strength_pct=rs,atr_stop=round(enriched['entry']-1.5*atr_value,2) if atr_value else None,
                                            tick_size=item.get('tick_size'),exit_rule='Review after 3 sessions and exit by session 15')
                            swing_rows.append(enriched)
                        if include_opportunity:
                            opportunity['swing_gann_wave']=gann_layer
                            opportunity['gann_wave_alignment']=gann_layer.get('alignment','UNAVAILABLE')
                            fno_root=str((item.get('future') or {}).get('symbol','')).split('-')[0]
                            aliases={_norm(item.get('symbol','')),
                                     _norm(item.get('ticker','')),_norm(fno_root)}
                            opportunity['verified_fpi_disclosed_buy_recent']=bool(
                                aliases & verified_fpi_buys)
                            opportunity['fii_evidence_scope']=(
                                'EXACT VERIFIED NSE BULK/BLOCK BUY ONLY — NOT TOTAL FII FLOW'
                                if opportunity['verified_fpi_disclosed_buy_recent'] else
                                'NO VERIFIED RECENT FPI BULK/BLOCK BUY EVIDENCE')
                            opportunity_rows.append(opportunity)
                if not swing_only:
                    rank=rank_rows.get(item['symbol']) if isinstance(rank_rows,dict) else None
                    result=multibagger.evaluate(
                        daily,item['symbol'],daily.index[-1].date().isoformat(),
                        fundamentals=fundamentals,surveillance=surveillance,rs_rank=rank)
                    if result is not None:
                        te.attach(result,item,[te.chart(daily,tf,item,now,_holiday_set()) for tf in ('weekly','monthly')])
                        multi_rows.append(result)
            except (BrokerUnavailable,ValueError,KeyError,TypeError,IndexError):
                failures+=1
        swing_guide.rank(guide_rows)
        guide_rows.sort(key=lambda x:(
            0 if x.get('readiness')=='CONDITIONAL RESEARCH' else 1,
            -(x.get('rs_score') if x.get('rs_score') is not None else -999),
            x['symbol']))
        opportunity_rows.sort(key=lambda x:(
            0 if x.get('readiness')=='READY' else 1,
            -(x.get('score') or 0),x['symbol']))
        ready_opps=[x for x in opportunity_rows if x.get('readiness')=='READY'][:20]
        watch_opps=[x for x in opportunity_rows if x.get('readiness')!='READY'][:20]
        swing_rows.sort(key=lambda row:(
            -row['risk_reward'],-row['trend_strength'],
            -(row['volume_ratio'] if row['volume_ratio'] is not None else 0),
            row['symbol']))
        multi_rows.sort(key=lambda row:(-row['score'],-row['verified_count'],row['symbol']))
        meta=dict(universe=len(universe),available_instrument_master=len(all_stocks),
                  limited_universe=len(all_stocks)>len(universe),
                  missing_or_short_history=insufficient,
                  unavailable_count=failures,asof=now.isoformat(),
                  note='Completed daily candles only; no live orders or fill assumptions.')
        self._update('swing-trades',dict(
            signals=swing_rows[:100],
            opportunity_ready=ready_opps,
            opportunity_watch=watch_opps,
            opportunity_count=len(opportunity_rows),
            opportunity_version=swing_opportunities.VERSION,
            guide_layer=guide_rows[:50],
            guide_layer_count=len(guide_rows),
            guide_layer_conditional=sum(x.get('readiness')=='CONDITIONAL RESEARCH' for x in guide_rows),
            guide_layer_version=swing_guide.VERSION,
            guide_benchmark_status='NIFTY DAILY HISTORY AVAILABLE' if benchmark is not None else 'NIFTY BENCHMARK UNAVAILABLE',
            guide_rs_universe='RANKED ONLY WITHIN SAMPLED MAPPED CASH UNIVERSE',
            status='DAILY SWING RESEARCH COMPLETE',
            **meta),now)
        if not swing_only:
            self._update('multibagger',dict(
                candidates=multi_rows[:100],
                status='COMPLETED-CANDLE MULTIBAGGER RESEARCH; NOT A RETURN FORECAST',
                fundamentals_source='LOCAL DATED ATTRIBUTABLE FILE' if fundamentals else 'UNVERIFIED',
                surveillance_source='LOCAL DATED ATTRIBUTABLE FILE' if surveillance else 'UNVERIFIED',
                rs_rank_source='LOCAL DATED REFERENCE' if rank_rows else 'UNVERIFIED',
                available_eligibility=sum(row['eligible'] for row in multi_rows),
                **meta),now)
        return dict(swing_count=len(swing_rows),swing_guide_matches=len(guide_rows),
                    swing_opportunity_ready=len(ready_opps),
                    swing_opportunity_watch=len(watch_opps),
                    multibagger_count=len(multi_rows),
                    unavailable_count=failures,insufficient_history=insufficient)

    def run_due(self,now=None):
        now=now or datetime.now(IST)
        calendar=_holiday_set()
        local=now.astimezone(IST);now=local
        # Reuse the central exchange-session/holiday guard, including the
        # built-in known closures. The off-hours window alone must never
        # bypass an exchange holiday excluded from a user-provided calendar.
        regular_session=is_market_session(local.replace(hour=15,minute=20,second=0,microsecond=0),calendar)
        after_close=(regular_session
                     and (15,40)<=(local.hour,local.minute))
        # Whenever the app is open between two sessions the list is made; at 08:00 or a later morning startup, use only PRIOR COMPLETED
        # daily candles. No live 08:00 quote or pre-open trading is implied.
        is_trading_day=is_market_session(local.replace(hour=10,minute=0,second=0,microsecond=0),calendar)
        morning=(8,0)<=(local.hour,local.minute)<(9,15) and is_trading_day
        if not is_market_session(now,calendar) and not after_close and not morning:
            # Evening, overnight and weekend startup can prepare the latest actual
            # completed session. 15:30–15:39 waits for final daily data settlement.
            if calendar is None or (regular_session and (15,30)<=(local.hour,local.minute)<(15,40)):
                return dict(status='BLOCKED — calendar unavailable or waiting for final daily candles')
            if not callable(getattr(self.broker,'daily',None)) or not callable(getattr(self.broker,'instruments',None)):
                return dict(status='BLOCKED — daily source unavailable')
            if not self._job_lock.acquire(timeout=SCHEDULED_WAIT,priority=True):return dict(status='SCAN ALREADY RUNNING')
            try:
                session=completed_session(local,calendar);expected=session.isoformat();cached=self.snapshot('pre-market')
                if cached.get('previous_session')==expected and premarket_setups.complete(cached):
                    return self._prepare_last_session(local,session) or dict(status='PRE-MARKET WATCHLIST SAVED',watchlist_date=expected)
                if self._evening_table_coming(local,expected):return dict(status='WAITING FOR THE EVENING PRICE TABLE')
                key=('offhours-premarket',int(local.timestamp())//(300 if cached.get('previous_session')!=expected else 1800))
                if key in self._done:return dict(status='WAITING FOR SOURCE RETRY')
                self._done.add(key);result=self.scan_premarket(local)
                return dict(status='PRE-MARKET OFF-HOURS SCAN COMPLETE',assessed=result.get('assessed',0))
            except (BrokerUnavailable,ValueError,KeyError,TypeError) as exc:
                self._last_error='premarket: '+str(exc)[:160]
                return dict(status='PRE-MARKET WATCHLIST UNAVAILABLE')
            finally:self._job_lock.release()
        # Waits for the lock (background batches step aside) instead of giving up while a long batch runs.
        if not self._job_lock.acquire(timeout=SCHEDULED_WAIT,priority=True):
            return dict(status='SCAN ALREADY RUNNING')
        self._tick_holds=True;self._tick_thread=threading.get_ident()
        if morning:
            try:
                key=(local.date().isoformat(),'premarket-8am')
                if key in self._done:
                    return self._morning_prepare(local,calendar) or dict(status='PRE-MARKET WATCHLIST ALREADY COMPLETE')
                # Reuse an after-close batch only if it belongs to the most
                # recent actual eligible trading day. Weekends and configured
                # holidays are skipped, without assuming calendar-day minus 1.
                prior=local-timedelta(days=1)
                for _ in range(15):
                    at=prior.replace(hour=10,minute=0,second=0,microsecond=0)
                    if is_market_session(at,calendar):break
                    prior-=timedelta(days=1)
                else:prior=None
                cached=self.snapshot('pre-market')
                if (prior is not None and cached.get('previous_session')==prior.date().isoformat()
                    and cached.get('scan_version')==premarket_setups.VERSION
                    and premarket_setups.complete(cached)):
                    self._done.add(key)
                    out=dict(status='PRE-MARKET WATCHLIST READY FROM PRIOR CLOSE',assessed=cached['assessed'])
                elif (local.hour,local.minute)>=(9,0):
                    self._done.add(key)
                    self._start_premarket_rebuild(local,'the app started at '+local.strftime('%H:%M')+' with an older list')
                    out=dict(status='PRE-MARKET WATCHLIST REBUILDING IN THE BACKGROUND')
                else:
                    result=self.scan_premarket(local)
                    self._done.add(key)
                    out=dict(status='PRE-MARKET WATCHLIST COMPLETE',assessed=result.get('assessed',0))
                prepared=self._morning_prepare(local,calendar)       # In the same tick, so a repeat call finds nothing left to do.
                if prepared:out['prepared']=prepared['status']
                return out
            except (BrokerUnavailable,ValueError,KeyError,TypeError) as exc:
                with self._lock:self._last_error='premarket: '+str(exc)[:160]
                return dict(status='PRE-MARKET WATCHLIST UNAVAILABLE')
            finally:self._tick_holds=False;self._job_lock.release()
        if after_close:
            try:
                retry_key=(local.date().isoformat(),'phase4-close-replay',int(local.timestamp())//300)
                if retry_key not in self._done and getattr(self,'tab_integration',None):
                    self._done.add(retry_key)
                    from insights.tab_outcomes import reconcile
                    reconcile(self,local,calendar)
                key=(local.date().isoformat(),'longterm-daily')
                prepared_count=0
                cached=self.snapshot('pre-market')
                ready=cached.get('previous_session')==local.date().isoformat() and premarket_setups.complete(cached)
                attempt=('close-premarket',int(local.timestamp())//(300 if cached.get('previous_session')!=local.date().isoformat() else 1800))
                if not ready and attempt not in self._done and callable(getattr(self.broker,'instruments',None)) and callable(getattr(self.broker,'daily',None)):
                    self._done.add(attempt)
                    try:prepared_count=self.scan_premarket(local).get('assessed',0)
                    except (BrokerUnavailable,ValueError,KeyError,TypeError) as exc:self._last_error='premarket-prep: '+str(exc)[:160]
                if not self._current('dashboard',local.date()):     # The whole session, once Dhan or NSE has the day's candle.
                    dash_key=(local.date().isoformat(),'dashboard-close',int(local.timestamp())//1800)
                    if dash_key not in self._done:
                        self._done.add(dash_key);self._refresh_dashboard(local,'dashboard')
                if key in self._done:return dict(status='DAILY LONGTERM ALREADY COMPLETE',premarket_prepared=prepared_count)
                result=self.scan_longterm(local,swing_keys={liquidity_key(x) for x in self.liquidity.selected('swing-trades',local)})
                result['premarket_prepared']=prepared_count
                result['premarket_prep_status']='SAVED' if ready or prepared_count else 'UNAVAILABLE — SOURCE OR DAILY DATA NOT READY'
                self._done.add(key)
                return dict(status='DAILY LONGTERM COMPLETE',**result)
            except (BrokerUnavailable,ValueError,KeyError,TypeError) as exc:
                with self._lock:self._last_error='longterm: '+str(exc)[:160]
                return dict(status='DAILY LONGTERM UNAVAILABLE')
            finally:
                self._tick_holds=False;self._job_lock.release()
        completed=[]
        try:
            date=now.date().isoformat()
            pm=self.snapshot('pre-market')
            try:want=completed_session(local,calendar).isoformat()
            except (ValueError,TypeError):want=None
            if want and pm.get('previous_session')!=want and ('premarket-catchup',date,(now.hour*60+now.minute)//15) not in self._done:
                self._done.add(('premarket-catchup',date,(now.hour*60+now.minute)//15))
                self._start_premarket_rebuild(local,'the list was from '+str(pm.get('previous_session'))+', not '+want)
            # Catch up once in every five-minute bucket, even at 09:31/09:36.
            # Run the small mapped-index universe before broad stock discovery.
            # The Dashboard comes before all of them: after a start it used to wait for the liquidity scan, over two minutes (1 January 2027).
            if (now.hour,now.minute)>=(9,20) and (date,'dashboard') not in self._done:
                try:
                    self._breathe('dashboard')
                    self.dashboard(now);completed.append('dashboard')
                    self._done|={(date,'dashboard'),(date,'dashboard-refresh',(now.hour*60+now.minute)//5)}
                except (BrokerUnavailable,ValueError,KeyError,TypeError) as exc:
                    with self._lock:self._last_error='dashboard: '+str(exc)[:160]
            if (now.hour,now.minute)>=(9,20):
                index_key=(date,'index-options-monitor',(now.hour*60+now.minute)//5)
                if index_key not in self._done:
                    try:
                        self._breathe('index-options-monitor')
                        self.scan_index_options(now);completed.append('index-options-monitor')
                        self._done.add(index_key)
                    except (BrokerUnavailable,ValueError,KeyError,TypeError) as exc:
                        with self._lock:self._last_error='index-options: '+str(exc)[:160]
            if (now.hour,now.minute)>=(9,20):
                dash_key=(date,'dashboard-refresh',(now.hour*60+now.minute)//5)
                if dash_key not in self._done and (date,'dashboard') in self._done:
                    try:
                        self._breathe('dashboard-refresh')
                        self.dashboard(now);completed.append('dashboard-refresh')
                        self._done.add(dash_key)
                    except (BrokerUnavailable,ValueError,KeyError,TypeError) as exc:
                        with self._lock:self._last_error='dashboard: '+str(exc)[:160]
            if (local.hour,local.minute)>=(9,45):
                self._breathe('liquidity-refresh')
                self.refresh_liquidity(local)
            jobs=[
                ('dashboard',(9,20),self.dashboard),
                ('btst-closing-preview',(14,30),self.scan_btst_closing),
                ('btst',(15,0),self.scan_btst),
                ('btst-closing-confirm',(15,5),self.scan_btst_closing),
                ('btst-closing-final',(15,20),self.scan_btst_closing)]
            for name,clock,job in jobs:
                key=(date,name)
                if (now.hour,now.minute)<clock or key in self._done:
                    continue
                # A late startup must not replay a fictitious 09:45 preview
                # and then repeat the full scan at 10:00.
                if name=='btst-closing-preview' and (now.hour,now.minute)>=(15,5):
                    self._done.add(key)
                    continue
                if name=='btst-closing-confirm' and (now.hour,now.minute)>=(15,20):
                    self._done.add(key)
                    continue
                if name.endswith('-preview') and name!='btst-closing-preview' and (now.hour,now.minute)>=(10,0):
                    # Do not run a fictitious 09:45 preview at a late
                    # startup: the 10:00 final and option monitor take
                    # over at their scheduled completed-candle times.
                    self._done.add(key)
                    continue
                try:
                    self._breathe(name)
                    job(now)
                    completed.append(name)
                    self._done.add(key)
                except (BrokerUnavailable,ValueError,KeyError,TypeError) as exc:
                    with self._lock:
                        self._last_error=f'{name}: {str(exc)[:160]}'
            minute=now.hour*60+now.minute
            if minute>=9*60+45:
                for name,job in (('intraday-liquidity-monitor',self.scan_intraday),('fo-liquidity-monitor',self.scan_fo),('swing-liquidity-monitor',self.scan_swing_shortlist)):
                    monitor_key=(date,name,minute//5)
                    if monitor_key in self._done:continue
                    self._done.add(monitor_key)
                    if name=='fo-liquidity-monitor' and self._beside:
                        # Thirty option lists at one in three seconds: the other scans do not wait for that.
                        if self._beside.ask(now):completed.append(name+' (beside)')
                        continue
                    try:
                        self._breathe(name)
                        job(now);completed.append(name)
                    except (BrokerUnavailable,ValueError,KeyError,TypeError) as exc:
                        with self._lock:self._last_error=f'{name}: {str(exc)[:160]}'
            if minute%5==0:
                key=(date,'dashboard-refresh',minute//5)
                if key not in self._done:
                    if 'dashboard' not in completed:
                        try:
                            self._breathe('dashboard-refresh')
                            self.dashboard(now)
                            completed.append('dashboard-refresh')
                        except (BrokerUnavailable,ValueError,KeyError,TypeError) as exc:
                            with self._lock:self._last_error=f'dashboard: {str(exc)[:160]}'
                    self._done.add(key)
                key=(date,'outcomes',minute//5)
                if key not in self._done:
                    try:
                        self._breathe('outcomes')
                        self.reconcile_outcomes(now)
                        from insights.tab_outcomes import reconcile
                        reconcile(self,now,calendar)
                    except (BrokerUnavailable,ValueError,KeyError,TypeError):pass
                    self._done.add(key)
            return dict(status='OK',completed=completed,
                        shortlist_count=len(self._shortlist),
                        shortlist_finalized=self._shortlist_finalized)
        finally:
            if self._tick_holds:
                self._tick_holds=False
                self._job_lock.release()

    def _breathe(self,doing=None):
        """Between two scheduled jobs, let a waiting background batch (Positional, the 09:30 follow-up, index order flow)
        make one request, then take the lock back with priority. A tick held the lock through every job, 2.5 of every 5
        minutes and over 4 minutes after a mid-session start, and the Positional scan got no turn all session (21 Dec 2026)."""
        if getattr(self,'_tick_thread',None) not in (None,threading.get_ident()):return      # a scan beside the round does not hold the lock
        lock=self._job_lock
        lock.doing=doing                       # shown in the health report's scan_lock, to find a job that holds it long
        if not getattr(self,'_tick_holds',False) or not callable(getattr(lock,'others_waiting',None)) or not lock.others_waiting():
            return
        self._tick_holds=False
        lock.release()
        time.sleep(.5)
        lock.acquire(priority=True)            # a background batch holds it for one request at a time
        self._tick_holds=True

    def start(self):
        if self._thread:return
        def later():
            # These three work through hundreds of shares at once. Started with the rest they held up the first page for 5 to 20 seconds
            # (measured on 1 January 2027), so the page comes first.
            if self._stop.wait(LATE_START):return
            for part in (self.positional_scanner,self.gap_finder,self.triple_ema):part.start()
            try:self.fundamentals.read_funds(datetime.now(IST).date())      # the fund portfolios of the hold check, once a month
            except Exception:pass
        threading.Thread(target=later,name='LateStarts',daemon=True).start()
        self.index_orderflow.start()
        self.smart_money.start()
        def context_worker():
            while not self._stop.is_set():
                try:
                    clock=datetime.now(IST)
                    self.tab_sources.refresh(clock)
                    self.tab_sources.local_cues(self,clock)
                except (OSError,ValueError,RuntimeError,KeyError,TypeError) as exc:
                    self._last_error='Dashboard context: '+type(exc).__name__
                self._stop.wait(60)
        threading.Thread(target=context_worker,name='MarketContext',daemon=True).start()
        self._beside=Beside(self.scan_fo,self._stop,self._beside_failed)
        def dashboard_worker():
            # Its own rhythm: in the round of the scans, which take longer than five minutes together, the Dashboard came late (1 January 2027).
            from insights.data_layer.transport import first
            first()
            while not self._stop.wait(5):
                try:self.keep_dashboard(datetime.now(IST))
                except Exception as exc:
                    with self._lock:self._last_error='dashboard: '+type(exc).__name__
        threading.Thread(target=dashboard_worker,name='DashboardRounds',daemon=True).start()
        threading.Thread(target=holidays.keep,args=(self._stop,self.event_center.publish),name='Holidays',daemon=True).start()
        self.event_center.start()
        self.desktop.start()
        self.next_day.start()
        self.option_retest.start()
        self.expiry.start()
        self.premarket_followthrough.start()
        from insights.alpha.forward_lab import Forward
        import logging
        forward=Forward(self)
        from insights.alpha.research_program import Program
        program=Program(self,self.root)
        def research_loop(name,task):
            while not self._stop.is_set():
                calendar=_holiday_set()
                now=datetime.now(IST)
                try:
                    task(now,calendar)
                except Exception as exc:
                    with self._lock:
                        self._last_error=name+' delayed ('+type(exc).__name__+')'
                    logging.getLogger(__name__).warning('%s delayed (%s)',name,type(exc).__name__)
                    program.note_delay(name,now,exc)
                self._stop.wait(30)
        self._forward_thread=threading.Thread(target=research_loop,args=('Forward observation',lambda now,calendar:forward.tick(calendar)),name='ModelHealthForward',daemon=True)
        self._forward_thread.start()
        self._program_thread=threading.Thread(target=research_loop,args=('After-close research',program.tick),name='ModelHealthAfterClose',daemon=True)
        self._program_thread.start()
        def loop():
            while not self._stop.is_set():
                # Official participant CSV download is independent from
                # Dhan scans; it cannot delay an intraday order/scan loop.
                try:self.participant_manager.start()
                except Exception:pass
                # Optional NSE bulk/block deal archive refresh is an
                # independent worker; no intraday scanner lock/network.
                try:self.fii_deals_manager.start()
                except Exception:pass
                # After the close the Scanner reloads the F&O shares' daily candles once (its own worker and lock).
                try:self.stock_scanner.daily_refresh(datetime.now(IST))
                except Exception:pass
                try:
                    if callable(getattr(self.broker,'check_profile',None)):self.broker.check_profile()
                    self.run_due()
                except Exception:
                    with self._lock:self._last_error='Unexpected scan error (no orders sent)'
                self._stop.wait(20)
        self._thread=threading.Thread(target=loop,daemon=True,name='MarketInsightsScheduler');self._thread.start()

    def stop(self):
        if getattr(self, "ai_dashboard", None) is not None:
            self.ai_dashboard.lab.cancel.set()
        self.gap_finder.stop()
        self.triple_ema.stop()
        self.option_retest.stop()
        self.expiry.stop()
        self._stop.set()
        self.stock_scanner.cancel()
        self.positional_scanner.stop()
        self.index_orderflow.stop()
        self.smart_money.stop()
        self.event_center.stop()
        self.desktop.stop()
        self.next_day.stop()
        self.premarket_followthrough.stop()

