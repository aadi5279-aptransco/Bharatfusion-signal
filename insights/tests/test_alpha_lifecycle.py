from datetime import date, datetime, timedelta
from pathlib import Path
from dataclasses import asdict,replace
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock,patch
import json

from insights.alpha import model_lab
from insights.alpha.context_feed import ContextStore
from insights.alpha.corpus import Corpus, chunks, closed_periods, plan
from insights.alpha.exit_lab import ARMS, simulate as exit_result
from insights.alpha.forward_lab import Forward, metrics, public_decision
from insights.alpha.lab_api import Lab
from insights.alpha.lab_data import history
from insights.alpha.lab_registry import Registry
from insights.alpha.multi_validation import Member
from insights.alpha.portfolio import attention,conflict,returns
from insights.alpha.readiness import timestamp
from insights.alpha.research_program import Program
from insights.config import IST
from insights.tests.test_research_benchmarks import session

NOW=datetime(2026,12,3,16,tzinfo=IST)


class H(TestCase):
    def test_prior_exchange_year_retained_when_evaluation_crosses_january(self):
        with TemporaryDirectory() as root:
            reg=Registry(root)
            self.assertNotIn(2027,reg.calendars(2026))
            reg.calendars(2026,{'2026-12-15'},remember=True)
            periods=reg.calendars(2027,{'2027-01-26'},remember=True)
            self.assertIn('2026-12-15',periods[2026])
            self.assertIn('2026-11-24',periods[2026])
            self.assertEqual(periods[2027],{'2027-01-26'})
            self.assertEqual(Registry(root).calendars(2028),periods)

    def test_selection_runs_real_stores_and_saved_report_opens_offline(self):
        from insights.tests.test_multi_validation import StoredValidation
        fixture=StoredValidation()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        selected,_=fixture.source()
        with TemporaryDirectory() as root:
            lab=Lab(root,fixture.check)
            r=lab.run([selected],lambda _:None)
            self.assertEqual(r['status'],'MORE_HISTORY')
            self.assertEqual(lab.current(r['report_id'],r['receipt_id']),r)
            self.assertFalse(Registry(root).path.exists())

    def test_circuit_limits_and_prior_only_context(self):
        with TemporaryDirectory() as tmp:
            store=ContextStore(tmp)
            record=dict(isin='INE1',as_of='2026-11-18T09:30:00+05:30',published_at='2026-11-18T15:30:00+05:30',
                        expires_at='2026-11-19T16:00:00+05:30',source='https://example.com/data',source_hash='a'*64,
                        fields={'sector':'Energy','delivery_ratio':.8})
            original=store.save([record])
            self.assertEqual(store.save([record]),original)
            tape=store.load()
            self.assertEqual(tape.at('INE1',timestamp(record['as_of'])),{})
            self.assertEqual(tape.at('INE1',timestamp(record['published_at'])),record['fields'])
            self.assertEqual(tape.at('INE1',timestamp(record['expires_at'])),{})
            with self.assertRaises(ValueError):
                store.save([dict(record,fields={'sector':'IT'})])
            self.assertEqual(store.load(latest=timestamp(record['as_of'])).at('INE1',NOW),{})
        s=session('2026-11-18')
        r=returns(s.bars[:25])
        holding=dict(isin='I',price=100,quantity=50,atr=1,returns=r,sector='Energy')
        self.assertIsNone(conflict(holding,[],100000,model_lab.POLICY))
        self.assertIsNotNone(conflict(dict(holding,isin='J'),[holding],100000,model_lab.POLICY))
        arms=attention([dict(regime='RANGE',patterns=['Hammer'],rules=dict(status='RESOLVED',net_r=-1.))],'RANGE','test')
        self.assertAlmostEqual(arms[0]['success_mean'],1/3)

    def test_corpus_membership_and_no_partial_week(self):
        item=dict(id='13',segment='IDX_I',instrument='INDEX',symbol='NIFTY',listed_from='2026-10-01',listed_until='2027-01-01',
                  known_at='2026-09-30T16:00:00+05:30',source='https://example.com/list',source_hash='a'*64)
        request=dict(instruments=[item],intervals=[5,1440],through='2026-11-24',**{'from':'2026-11-01'})
        validated=plan(request,NOW)
        self.assertEqual(len(list(chunks(validated))),4)
        with self.assertRaises(ValueError):
            plan(dict(request,instruments=[dict(item,known_at='2026-11-05T16:00:00+05:30')]),NOW)
        first=date(2026,11,16);last=first+timedelta(days=6)
        days=[dict(time=str(first+timedelta(days=i)),open=2,close=3,high=4,low=1,volume=10) for i in range(5)]
        self.assertEqual(closed_periods(days,first,last,'weekly',NOW)[0]['volume'],50)
        self.assertEqual(closed_periods(days[:-1],first,last,'weekly',NOW),[])
        self.assertEqual(closed_periods(days,first,last-timedelta(days=2),'weekly',NOW),[])

    def test_rolling_option_archive_preserves_strike_and_oi(self):
        day=date(2026,11,18)
        times=[datetime(2026,11,18,11,m,tzinfo=IST).timestamp() for m in (0,5)]
        raw=dict(open=[2,2],high=[3,3],low=[1,1],close=[2,2],oi=[110,108],iv=[12,13],volume=[100,100],
                 spot=[24561,24607],strike=[24550,24600],timestamp=times)
        service=Mock()
        service.broker.transport.request.return_value={'data':{'ce':raw,'pe':None}}
        item=dict(id='13',segment='NSE_FNO',instrument='OPTIDX',symbol='NIFTY',side='CE',
                  rolling=dict(expiry_flag='WEEK',expiry_code=1,moneyness='ATM'))
        with TemporaryDirectory() as tmp:
            r=Corpus(service,tmp).collect(item,day,day,5)
        self.assertEqual(r['series_type'],'ROLLING_MONEYNESS')
        self.assertEqual([v['strike'] for v in r['rows']],[24550,24600])
        self.assertEqual(r['rows'][1]['open_interest'],108)
        self.assertFalse(r['training_approved'])
        service.broker._sdk.assert_not_called()

    def test_nightly_program_enrol_pause_and_idempotent_daily_capture(self):
        with TemporaryDirectory() as tmp:
            program=Program(Mock(),tmp)
            report=dict(receipt_id='a'*64,report_id='b'*64,securities={'I':dict(id='12')},lineage=[])
            with patch.object(program,'archive',return_value=('c'*64,None)) as archive:
                program.tick(NOW,set())
                archive.assert_not_called()
                program.switch(report,NOW,True)
                program.tick(NOW,set())
                self.assertEqual(archive.call_count,2)
                program.tick(NOW+timedelta(minutes=6),set())
                self.assertEqual(archive.call_count,2)
                self.assertTrue(program.registry.audit())
                program.switch(report,NOW+timedelta(minutes=7),False)
                self.assertIsNone(program.enabled())

    def test_expired_observation_cannot_be_backfilled_and_missing_date_stays_missing(self):
        with TemporaryDirectory() as tmp:
            f=Forward(Mock(),tmp,clock=lambda:NOW)
            key='a'*64
            frozen=dict(receipt=key,holdout_start='2026-11-10',paper_start='2026-11-25',paper_end='2027-01-25',
                        securities={'I':dict(ticker='EX',id='99')})
            res=f.close_day(frozen,'2026-11-18',set())
            self.assertEqual(res['observed'],0)
            self.assertFalse(res['complete'])
            self.assertEqual(res,f.close_day(frozen,'2026-11-18',set()))
            self.assertEqual(len(f.registry.records(('CLOSE',))),1)
            self.assertEqual(f.registry.track_record(),[])
            self.assertTrue(f.registry.audit())

    def test_walk_forward_exit_replays_do_not_accept_untraded_prices(self):
        s=session('2026-11-18')
        _,_,_,candidates=history([Member(dict(isin='I',ticker='TEST',report_id='A'),[s])],
                                   {'A':dict(instrument={'id':'1'})},lambda _:None)
        self.assertTrue(candidates)
        for signal in candidates:
            for arm in ARMS:
                out=exit_result(signal,s,arm)
                if out['status']=='RESOLVED':
                    self.assertGreater(timestamp(out['end']),signal.example.known)
                    self.assertTrue(-100<out['net_r']<100)

    def test_forward_records_before_fill_then_checks_source_and_expires_the_rank(self):
        from insights.tests.test_outcome_replay import DAY, IDENTITY, RULES, public_source
        from insights.tests.test_research_benchmarks import daily_data
        from insights.tests.test_session_evidence import cash, market_file, master_file
        rows=daily_data(DAY)
        slot=timestamp(rows[30]['closed_at'])
        received=slot+timedelta(seconds=6)
        model='a'*64
        isin=IDENTITY['isin']
        prediction=dict(raw=dict(direction='BUY',patterns=['Hammer'],rule_score=68),atr=1,prior_volume=1000000,
            close=rows[30]['close'],quantity=5,sector='Energy',returns={},
            estimate=dict(take=True,score_r=.2,expected_net_r=.3,probability=.7,probability_band=[.6,.8],
                          interval_r=[-.9,1.5],factors=[],regime='TREND'))
        frozen=dict(receipt=model,holdout_start='2026-04-01',paper_start='2026-06-01',paper_end='2026-11-01',
            created='2026-06-08T18:00:00+05:30',code_hash=model_lab.code_hash(),policy=asdict(model_lab.POLICY),securities={isin:IDENTITY})
        def fetch(url):
            if '20261118_F_' in url:
                record=cash(FinInstrmId=IDENTITY['id'],TckrSymb=IDENTITY['ticker'],ISIN=isin,HghPric=max(r['high'] for r in rows),
                            LwPric=min(r['low'] for r in rows),TtlTradgVol=sum(r['volume'] for r in rows))
                return market_file('CM',[record])
            if '18112026' in url:
                return master_file(FinInstrmId=IDENTITY['id'],TckrSymb=IDENTITY['ticker'],ISIN=isin)
            if 'corporateActions' in url:
                return b'[]'
            return public_source(url)
        with TemporaryDirectory() as tmp:
            f=Forward(Mock(),tmp,clock=lambda:received,fetch=fetch)
            with f.registry.transaction() as db:
                f.registry.append(db,'freeze','FROZEN',model,DAY,frozen)
                f.registry.append(db,'promotion','PROMOTED',model,DAY,{'from':None,'to':model})
            with patch.object(f,'artifact',return_value={}), patch('insights.alpha.forward_lab.snapshot',return_value={'rows':rows[:31]}), patch('insights.alpha.forward_lab.live_decision',return_value=prediction):
                f.observe(frozen,received,slot,model)
                self.assertEqual(f.registry.opportunities(received)['items'][0]['symbol'],IDENTITY['ticker'])
                self.assertEqual(f.registry.opportunities(slot+timedelta(minutes=5))['items'],[])
                f.clock=lambda:slot+timedelta(minutes=10)
                f.observe(frozen,received,slot,model)
                self.assertEqual(len(f.registry.records(('ISSUED',))),1)
            with patch('insights.alpha.forward_lab.snapshot',return_value={'rows':rows[:-1]}), self.assertRaisesRegex(ValueError,'continuous session'):
                f.close_day(frozen,DAY,set())
            with patch('insights.alpha.forward_lab.snapshot',return_value={'rows':rows}):
                close=f.close_day(frozen,DAY,set())
                self.assertEqual(close['observed'],1)
                self.assertFalse(close['complete'])
                self.assertEqual(close['outcomes'][0]['ticker'],IDENTITY['ticker'])
                self.assertEqual(close['source_evidence'][0]['grid']['present'],72)

    def test_held_out_metrics_sealed_and_paper_drift_computed(self):
        old=dict(dates=8,complete_dates=8,trades=10,net_r=-7,drawdown_r=5)
        with patch('insights.alpha.forward_lab.decision',return_value={'holdout':old,'paper':{}}):
            public=public_decision(Mock(),{'receipt':'r','paper_end':'2027-01-15'},NOW)
            self.assertEqual(public['holdout'],{'dates':8,'complete_dates':8,'sealed':True})
        trade=dict(isin='I',patterns=['Flag'],regime='RANGE',direction='BUY',probability=.8,
                   model={'status':'ABSTAIN'},rules={'status':'RESOLVED','net_r':-1})
        m=metrics([{'body':{'outcomes':[trade]*5,'complete':True}}])
        self.assertAlmostEqual(m['ece'],.8)
        self.assertEqual(m['failure_groups'][0]['trades'],5)

    def test_advanced_fold_scores_unseen_dates_with_real_models(self):
        from insights.alpha import challengers
        from insights.tests.test_alpha_lab import samples
        if challengers.tree_library() is None:
            self.skipTest('Install requirements-phase3.txt for LightGBM')
        days,examples,signals=samples(86)
        days=days[:-4]+days[-2:]
        test=days[-2:]
        all_sessions={}
        for day in test:
            ses=session(day)
            for s in [s for s in signals if s.day==day]:
                s.features=tuple(.007 if i==3 else v for i,v in enumerate(s.features))
                s.raw['known_at']=s.example.known.isoformat()
                s.outcome.update(net_inr=90,fees_inr=10)
                all_sessions[day,s.example.isin]=ses
        result=model_lab.evaluate_fold(days[:-2],test,signals,examples,all_sessions)
        self.assertIsNotNone(result)
        scores,trades,_=result
        self.assertEqual(set(scores),set(test))
        for day in test:
            self.assertTrue(set(challengers.TRIALS)<=set(scores[day]))
            self.assertIn('logistic_filter',scores[day])

    def test_fixed_option_uses_actual_premium_lot_margin_and_contemporaneous_oi(self):
        import csv,io,zipfile
        from insights.alpha.cash_costs import TARIFF
        from insights.alpha.contract_replay import replay,save,study
        from insights.alpha.nse_evidence import archive_url
        from insights.tests.test_research_benchmarks import daily_data
        day=date(2026,11,18)
        rows=[dict(r,open_interest=10000+i) for i,r in enumerate(daily_data(str(day)))]
        item=dict(id='123',instrument='OPTIDX',segment='NSE_FNO',ticker='NIFTY',side='CE',expiry='2026-12-01',strike=25000)
        chunk=dict(instrument=item,minutes=5,series_type='MAPPED_HISTORY',first=str(day),through=str(day),rows=rows)
        record=dict(TradDt=str(day),Src='NSE',Sgmt='FO',FinInstrmTp='IDO',FinInstrmId='123',TckrSymb='NIFTY',
            XpryDt=item['expiry'],FininstrmActlXpryDt=item['expiry'],NewBrdLotQty=25,HghPric=max(r['high'] for r in rows),
            LwPric=min(r['low'] for r in rows),TtlTradgVol=100000,OptnTp='CE',StrkPric=25000,OpnIntrst=25000)
        csv_file=io.StringIO()
        writer=csv.DictWriter(csv_file,fieldnames=record)
        writer.writeheader()
        writer.writerow(record)
        blob=io.BytesIO()
        with zipfile.ZipFile(blob,'w') as z:
            z.writestr(archive_url('FO',day).rsplit('/',1)[1][:-4],csv_file.getvalue())
        fetch=lambda url:blob.getvalue()
        rates=asdict(TARIFF)
        for k in ('version','source','valid_from','valid_until'):
            rates.pop(k)
        rules=dict(product='OPTIDX',published_at=str(day)+'T08:00:00+05:30',source='https://example.com/test-fixture',source_hash='c'*64,
            tick=.1,lot=25,volume_unit='UNITS',opening='09:15',session_close='15:15',exit_by='15:10',lower=1,upper=1000,
            margin_buy_per_lot=5000,margin_sell_per_lot=15000,capital=100000,eligible=True,fees=rates)
        replayed=replay(chunk,day,rules,fetch=fetch)
        self.assertEqual(replayed['status'],'REPLAY_SAVED')
        self.assertGreater(replayed['resolved'],0)
        for o in replayed['outcomes']:
            if o['status']=='RESOLVED':
                self.assertLess(o['entry'],item['strike'])
                self.assertEqual(o['quantity'],25)
                known=next(r for r in rows if r['closed_at']==o['known_at'])
                self.assertEqual(o['open_interest'],known['open_interest'])
                self.assertIn('model_input',o)
        poor=replay(chunk,day,dict(rules,capital=10),fetch=fetch)
        self.assertEqual(poor['resolved'],0)
        self.assertTrue(all(o['status']=='INSUFFICIENT_MARGIN' for o in poor['outcomes']))
        self.assertEqual(replay(dict(chunk,instrument=dict(item,side='PE')),day,rules,fetch=fetch)['status'],'REVIEW')
        with self.assertRaises(ValueError):
            replay(dict(chunk,series_type='ROLLING_MONEYNESS'),day,rules,fetch=fetch)
        with self.assertRaises(ValueError):
            replay(chunk,day,dict(rules,published_at=str(day)+'T15:00:00+05:30'),fetch=fetch)
        with TemporaryDirectory() as tmp,patch('insights.alpha.validation_reports.reserved_dates',return_value={}):
            corpus=Mock()
            corpus.read.return_value=chunk
            args=dict(chunk='a'*64,date=str(day),rules=rules)
            receipt=save(corpus,'b'*64,args,tmp,NOW,fetch=fetch)
            self.assertEqual(receipt,save(corpus,'b'*64,args,tmp,NOW,fetch=fetch))
            experiment=study(tmp,'b'*64)
            self.assertEqual(experiment['status'],'MORE_HISTORY')
            self.assertEqual(experiment['resolved'],replayed['resolved'])
            self.assertFalse(experiment['promotion_allowed'])
