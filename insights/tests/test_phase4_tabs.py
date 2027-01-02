"""Offline integration regressions for Market Insights tabs and the paper ledger."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import sqlite3

import pandas as pd

from insights.config import IST
from insights.data_layer.tab_terms import contract_terms, next_stock_future, tick_rupees
from insights.stock_scanner import matches, validate_filters
from insights.tab_api import describe
from insights.tab_evidence import entry_closed, fifteen_from_five, levels, oi_state, square_off
from insights.tab_integration import TABS, TabIntegration
from insights.tab_market import FLOW, GIFT, packets
from insights.tab_outcomes import replay
from insights.tab_store import performance

NOW=datetime(2026,11,20,11,0,tzinfo=IST)
CASH=dict(id='2885',segment='NSE_EQ',instrument='EQUITY',symbol='RELIANCE')
EMPTY_MODEL=dict(status='RULES_ONLY',model=None,items=[])


def pattern(tf='5m',name='Inside Bar',direction='BUY',score=80):
    return dict(pattern=name,direction=direction,geometry_confirmed=True,timeframe=tf,score=score,
                available_at=NOW.isoformat(),time=(NOW-timedelta(minutes=5)).isoformat(),context=['Closed above range'])


def plan(tf='5m',at=NOW):
    return dict(symbol='RELIANCE',direction='BUY',strategy='Breakout',entry=100,sl=98,t1=103,t2=105,tick_size=.05,
                charts=[dict(timeframe=tf,asof=at.isoformat(),patterns=[pattern(tf)])],chart_instrument=dict(CASH))


def observation(fields,t=NOW,subject='NSE_EQ:2885',end=None):
    return dict(subject=subject,fields=fields,asof=t.isoformat(),published_at=t.isoformat(),
                expires_at=(end or t+timedelta(days=3)).isoformat(),source='https://www.nseindia.com')


def candles(start,rows):
    return pd.DataFrame(rows,columns=['open','high','low','close','volume'],
                        index=pd.date_range(start,periods=len(rows),freq='5min'))


class Phase4Tabs(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.layer=TabIntegration(self.root)
        self.layer.clock=lambda:NOW
        self.svc=SimpleNamespace(root=self.root,tab_integration=self.layer,
            tab_sources=SimpleNamespace(state={}),liquidity=SimpleNamespace(metadata=lambda now:{}),
            snapshot=lambda tab:{})

    def view(self,tab,row,now=NOW):
        return self.layer.prepare(tab,row,now,set(),EMPTY_MODEL)

    def test_cutoff_uses_ist_and_fresh_chart(self):
        before=NOW.replace(hour=14,minute=44)
        self.assertFalse(entry_closed(before))
        self.assertTrue(self.view('intraday',plan(at=before),before)['levels'])
        self.assertTrue(entry_closed(before+timedelta(minutes=1)))
        self.assertIsNone(self.view('intraday',plan(at=before),before+timedelta(minutes=1))['levels'])
        self.assertIsNone(self.view('intraday',plan(at=NOW-timedelta(minutes=11)))['levels'])
        self.assertTrue(square_off(NOW.replace(hour=15,minute=0)))
        self.assertFalse(square_off(NOW.replace(hour=15,minute=15)))

    def test_immutable_issue_settlement_and_net_only_statistics(self):
        self.view('intraday',plan())
        self.view('intraday',plan())
        key,_,_=self.layer.store.pending()[0]
        self.layer.store.settle(key,NOW,{'status':'SL','net_r':-1.1,'exit_at':NOW.isoformat()})
        self.layer.store.settle(key,NOW,{'status':'T1','net_r':2,'exit_at':NOW.isoformat()})
        with self.assertRaises(sqlite3.IntegrityError),self.layer.store.db() as db:
            db.execute('DELETE FROM issues')
        data=self.layer.store.track()
        self.assertEqual((data['total'],data['groups'][0]['expectancy_r'],data['groups'][0]['win_rate_pct']),(1,-1.1,0))
        self.assertEqual(performance([{},dict(status='NO FILL')])['net_resolved'],0)

    def test_source_time_and_expiry_no_resurrection(self):
        store=self.layer.store
        store.import_records([observation({'gift_nifty':100},NOW,subject='MARKET')])
        t=NOW+timedelta(minutes=2)
        update=observation({'gift_nifty':103},t,'MARKET',t+timedelta(minutes=1))
        store.import_records([update]);self.assertEqual(store.import_records([update]),0)
        self.assertEqual(self.layer.market(t,NOW)['observations']['gift_nifty']['value'],100)
        self.assertIsNone(self.layer.market(t+timedelta(minutes=1))['observations']['gift_nifty'])
        with self.assertRaises(ValueError):
            store.import_records([observation({'asm':'false'})])

    def test_preopen_receipt_after_cutoff_hidden(self):
        t=NOW.replace(hour=8,minute=1)
        row=observation({'news':'Example source'},t,'MARKET')
        row['asof']=(t-timedelta(hours=2)).isoformat()
        self.layer.store.import_records([row])
        result=describe(self.svc,'pre-market',{'previous_session':'2026-11-19'},NOW,set())
        self.assertIsNone(result['phase4']['observations']['news'])
        self.assertTrue(result['phase4']['cutoff'].endswith('08:00:00+05:30'))

    def test_public_observations_require_source_timestamp(self):
        data={'giftnifty':{'SYMBOL':'NIFTY','INSTRUMENTTYPE':'FUTIDX','TIMESTMP':'20-Nov-2026 10:59','LASTPRICE':'25001'}}
        self.assertEqual(packets(GIFT,data,NOW)[0]['fields']['gift_nifty'],25001)
        self.assertEqual(packets(GIFT,data,NOW+timedelta(hours=1)),[])
        categories=[dict(category=k,netValue=v,date='19-Nov-2026') for k,v in [('DII','111'),('FII/FPI','-3')]]
        self.assertEqual(packets(FLOW,categories,NOW)[0]['fields']['fii_net_cr'],-3)
        self.assertEqual(packets(FLOW,categories[:1],NOW),[])

    def test_scanner_uses_same_detection_for_all_filters(self):
        r=dict(evidence_version=1,detections=[dict(pattern('daily'),probability=.73),pattern('15m','Hammer','SELL',92)])
        self.assertFalse(matches(r,validate_filters(dict(direction='SELL',ai_probability_min=60))))
        self.assertTrue(matches(r,validate_filters(dict(timeframe='daily',direction='BUY',ai_probability_min=73))))
        self.assertFalse(matches(r,validate_filters(dict(timeframe='daily',rule_score_min=81))))
        with self.assertRaises(ValueError):validate_filters(dict(ai_probability_min=101))

    def test_csv_exports_last_stock_beyond_ten_thousand(self):
        import csv,io
        from insights.api import create_app
        from insights.service import InsightsService
        service=InsightsService(Mock(),self.root)
        rows=[dict(key='NSE_EQ:'+str(i),symbol=f'STOCK{i:05}',asof='2026-11-20') for i in range(10012)]
        service.stock_scanner._write('snapshot',dict(rows=rows,coverage={}))
        client=create_app(service).test_client()
        base='/api/v1/market-insights/scanner'
        export=client.get(base+'/export')
        self.assertEqual(export.status_code,200)
        items=list(csv.DictReader(io.StringIO(export.data.decode('utf-8-sig'))))
        self.assertEqual((len(items),items[-1]['symbol']),(10012,'STOCK10011'))
        page=client.get(base+'?page=10012&page_size=1').get_json()
        self.assertEqual(page['rows'][0]['symbol'],'STOCK10011')

    def test_overnight_requires_checks_through_horizon(self):
        r=dict(plan('daily'),relative_strength_pct=2,atr_stop=97)
        self.assertIsNone(self.view('swing-trades',r)['levels'])
        flags=dict(asm=False,gsm=False,circuit_locked=False,result_in_window=False,corporate_action_in_window=False,coverage_through='2026-12-31')
        self.layer.store.import_records([observation(flags)])
        view=self.view('swing-trades',r)
        self.assertEqual(view['levels']['stop'],97)
        self.assertAlmostEqual(view['levels']['target1'],104.5)
        self.assertIsNone(view['ai']['probability'])
        r['status']='READY — REVIEW ENTRY';r['age_sessions']=2
        self.assertIsNone(self.view('positional',r)['levels'])
        self.assertIsNone(self.view('btst',dict(plan(),delivery_verified=True,gap_risk={'sessions':40}))['levels'])

    def test_multibagger_requires_base_and_fundamentals(self):
        r=plan('weekly');r['charts'][0]['patterns']=[pattern('weekly','Darvas Box')]
        r.update(eligible=True,criteria=[dict(id=x,status='PASS') for x in ('roce','debt_equity','promoter_holding','promoter_pledging','operating_cash_flow')])
        self.assertEqual(self.view('multibagger',r)['state'],'Combined research candidate')
        r['criteria'].pop()
        self.assertEqual(self.view('multibagger',r)['state'],'Watch')

    def test_option_uses_exact_lot_premium_and_expiry(self):
        row=dict(plan(),direction='CE',instrument_id='777',segment='NSE_FNO',instrument_type='OPTIDX',
                 expiry='2026-11-23',strike=25000,lot_size=25,quote_asof=NOW.isoformat())
        view=self.view('index-options',row)
        self.assertEqual(view['execution_instrument']['id'],'777')
        self.assertEqual(view['risk']['max_premium_risk_inr'],2500)
        self.assertEqual(view['levels']['entry'],100)
        self.assertIsNone(view['risk']['iv_percentile'])
        self.assertIsNone(self.view('index-options',dict(row,lot_size=None))['levels'])
        self.assertIsNone(self.view('fo-stocks',row)['levels'])
        self.assertIsNone(self.view('index-options',dict(row,quote_asof=(NOW-timedelta(minutes=4)).isoformat()))['levels'])

    def test_timeframe_requires_three_completed_fives(self):
        data=candles(NOW,[(10,12,9,11,500)]*6)
        self.assertEqual(len(fifteen_from_five(data,NOW+timedelta(minutes=24))),1)
        self.assertTrue(fifteen_from_five(data.drop(data.index[1]),NOW+timedelta(minutes=24)).empty)

    def test_oi_quadrants_exact_tick_and_lot(self):
        for price,oi,expected in [(11,4,'Long buildup'),(9,4,'Short buildup'),(11,2,'Short covering'),(9,2,'Long unwinding')]:
            self.assertEqual(oi_state(pd.DataFrame({'close':[10,price],'oi':[3,oi]})),expected)
        master=pd.DataFrame([dict(SECURITY_ID='1',UNDERLYING_SECURITY_ID='25',EXCH_ID='NSE',INSTRUMENT='OPTIDX',OPTION_TYPE='PE',
                                  STRIKE_PRICE=40000,SM_EXPIRY_DATE='2026-11-23',LOT_SIZE=30,TICK_SIZE=5)])
        item=dict(kind='index',symbol='BANKNIFTY',id='25')
        self.assertEqual(contract_terms(master,item,'1','2026-11-23',40000,'PE'),dict(lot_size=30,tick_size=.05))
        self.assertEqual(contract_terms(master,item,'1','2026-11-23',40000,'CE'),{})
        # In Dhan's real file BANKNIFTY options carry 26009, not the 25 of the price feed.
        real=master.assign(UNDERLYING_SECURITY_ID='26009',UNDERLYING_SYMBOL='BANKNIFTY')
        self.assertEqual(contract_terms(real,item,'1','2026-11-23',40000,'PE'),dict(lot_size=30,tick_size=.05))
        self.assertEqual(contract_terms(real.assign(UNDERLYING_SYMBOL='NIFTY'),item,'1','2026-11-23',40000,'PE'),{})
        self.assertIsNone(tick_rupees(0))

    def test_iv_uses_prior_session_closes_for_the_exact_contract(self):
        store=self.layer.store
        for i in range(20):
            t=NOW-timedelta(days=20-i)
            store.observed_iv('NSE_FNO:777',t,10+i)
            store.observed_iv('NSE_FNO:777',t-timedelta(minutes=1),80)
        value,sessions=store.observed_iv('NSE_FNO:777',NOW,19.5)
        self.assertEqual((value,sessions),(50,20))
        self.assertEqual(store.observed_iv('NSE_FNO:778',NOW,19.5),(None,0))

    def test_next_future_requires_exact_front_and_unique_following_expiry(self):
        rows=[dict(EXCH_ID='NSE',INSTRUMENT='FUTSTK',UNDERLYING_SECURITY_ID='2885',SECURITY_ID=s,SM_EXPIRY_DATE=d)
              for s,d in [('10','2026-11-23'),('11','2026-12-29'),('12','2027-01-25')]]
        self.assertEqual(next_stock_future(pd.DataFrame(rows),CASH,{'id':'10'},NOW)['id'],'11')
        self.assertIsNone(next_stock_future(pd.DataFrame(rows),CASH,{'id':'11'},NOW))
        self.assertIsNone(next_stock_future(pd.DataFrame(rows+[rows[1]]),CASH,{'id':'10'},NOW))

    def test_options_retain_dated_fees_and_contract_tick(self):
        from dataclasses import asdict
        from insights.alpha.cash_costs import TARIFF
        schedule=dict(asdict(TARIFF),version='illustrative-option-test',valid_from='2026-11-01',valid_until='2026-11-30')
        self.layer.store.import_records([observation({'fees':schedule},subject='NSE_FNO:777')])
        row=dict(plan(),direction='PE',instrument_id='777',segment='NSE_FNO',instrument_type='OPTIDX',
                 expiry='2026-11-23',strike=25000,lot_size=25,quote_asof=NOW.isoformat(),sl=97.981,t1=103.01)
        view=self.view('index-options',row)
        self.assertGreater(view['risk']['round_trip_cost_inr'],0)
        self.assertEqual(view['levels']['target1'],103.05)
        self.assertEqual(view['levels']['stop'],97.95)
        self.assertIsNone(self.view('index-options',dict(row,entry=100.03))['levels'])

    def test_dashboard_deduplicates_by_execution_identity(self):
        view=self.view('intraday',plan());snap=dict(updated_at=NOW.isoformat(),signals=[{'tab_evidence':view}])
        self.svc.snapshot=lambda _:snap
        self.assertEqual(len(self.layer.dashboard(self.svc,NOW)['opportunities']),1)
        self.assertFalse(self.layer.dashboard(self.svc,NOW+timedelta(minutes=11))['opportunities'])

    def test_disclosures_tied_to_the_trade_session(self):
        r=dict(trade_date='2026-11-19',symbol='RELIANCE',client='Disclosed investor',side='SELL')
        self.layer.store.save_day('RELIANCE','2026-11-20',plan()['charts'])
        v=self.layer.deals(dict(bought=[],sold=[r]),NOW)['sold'][0]
        self.assertEqual(v['lag_days'],1)
        self.assertIsNone(v['tab_evidence']['known_at'])
        self.assertIsNone(v['tab_evidence']['ai']['probability'])
        self.assertEqual(v['tab_evidence']['direction'],'SELL')

    def test_stop_first_requires_next_bar_and_charges(self):
        view=self.view('intraday',plan())
        f=candles(NOW,[(100,120,90,102,10000),(100,104,97,100,10000)])
        self.assertIsNone(replay(view,NOW,f,NOW+timedelta(minutes=9),set()))
        got=replay(view,NOW,f,NOW+timedelta(minutes=10),set())
        self.assertEqual(got['status'],'SL')
        self.assertGreater(got['costs_inr'],0)
        self.assertLess(got['net_r'],-1)
        with self.assertRaisesRegex(ValueError,'Missing execution candle'):
            replay(view,NOW,f.iloc[:1],NOW+timedelta(minutes=10),set())

    def test_expired_fee_schedule_is_carried_forward_and_labelled(self):
        # Changed 21 Dec 2026: the bundled schedule ended on 1 Dec and the hard stop left every Track Record outcome since
        # then unsettled. The last reviewed schedule is carried forward, and the result says so in its fee versions.
        at=NOW.replace(month=12,day=7)
        v=self.view('intraday',plan(at=at),at)
        f=candles(at+timedelta(minutes=5),[(100,105,97,102,10000)])
        with patch('insights.alpha.tariff_book.read_record',return_value=None):
            got=replay(v,at,f,at+timedelta(minutes=10),set())
        self.assertGreater(got['costs_inr'],0)
        self.assertTrue(all(x.endswith('+carried-forward') for x in got['fee_versions']))

    def test_cash_auction_tail_must_be_known_for_overnight_replay(self):
        at=NOW.replace(hour=15,minute=4)
        v=dict(self.view('intraday',plan()),source_tab='btst',horizon='2026-11-23')
        f=candles(at.replace(minute=5),[(100,101,99,100,10000)]*2+[(100,103,97,101,10000)])
        with self.assertRaisesRegex(ValueError,'closing-auction'):
            replay(v,at,f,at.replace(minute=25),set())
        self.assertEqual(replay(v,at,f,at.replace(minute=25),set(),{'2026-11-20':False})['status'],'SL')
        self.assertIsNone(replay(v,at,f,at.replace(minute=25),set(),{'2026-11-20':True}))

    def test_aged_rows_are_watches_and_source_snapshot_is_immutable(self):
        row=plan();self.view('intraday',row)
        src=dict(signals=[row])
        out=describe(self.svc,'intraday',src,NOW+timedelta(minutes=11),set())
        self.assertFalse(out['signals'])
        self.assertIsNone(out['phase4']['rows'][0]['levels'])
        self.assertEqual(src['signals'][0]['tab_evidence']['levels']['entry'],100)
        out=describe(self.svc,'positional',dict(rows=[plan()]),NOW,set())
        self.assertIsNone(out['rows'][0]['entry'])

    def test_empty_routes_and_import_guard(self):
        from insights.api import create_app
        from insights.service import InsightsService
        svc=InsightsService(Mock(),self.root)
        client=create_app(svc).test_client()
        for tab in TABS:
            if tab=='analyse':continue  # Inspected separately, with the requested symbol.
            with self.subTest(tab=tab):
                res=client.get('/api/v1/market-insights/'+tab)
                self.assertEqual(res.status_code,200)
                self.assertIn('rows' if tab=='scanner' else 'phase4',res.get_json())
        url='/api/v1/market-insights/tab-context'
        self.assertEqual(client.post(url,json=[observation({'asm':True})],headers={'Origin':'https://example.org'}).status_code,403)
        self.assertEqual(client.post(url,json=[observation({'asm':True})]).get_json(),{'saved':1})
        self.assertEqual(describe(self.svc,'analyse',dict(evidence_rows=[],model_identity='NSE_EQ:2885'),NOW,set())['phase4']['items'],[])
