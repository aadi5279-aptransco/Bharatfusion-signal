from dataclasses import asdict, replace
from datetime import date, datetime, time, timedelta
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from insights.alpha import book_forward, market_book as mb
from insights.alpha.book_sources import PortfolioLab, choose, register_calendar, register_mapping
from insights.alpha.book_study import Book, reference
from insights.alpha.cash_costs import TARIFF
from insights.alpha.context_feed import ContextTape
from insights.alpha.forward_lab import Forward
from insights.alpha.lab_api import Lab
from insights.alpha.lab_registry import Registry
from insights.alpha.model_lab import CAPITAL, POLICY, code_hash
from insights.alpha.portfolio import conflict
from insights.alpha.readiness import timestamp
from insights.alpha.research_program import Program
from insights.config import IST
from insights.tests.test_outcome_replay import DAY, IDENTITY, RULES
from insights.tests.test_research_benchmarks import daily_data, session


def option(day=DAY):
    rates=asdict(TARIFF)
    for k in ('version','source','valid_from','valid_until'):
        rates.pop(k)
    item=dict(symbol='NIFTY NOV 25000 CE',ticker='NIFTY',id='123',underlying='13',segment='NSE_FNO',
        instrument='OPTIDX',side='CE',expiry='2026-12-01',strike=25000,known_at='2026-11-01T10:15:00+05:30',
        listed_from='2026-11-01',listed_until='2026-12-01',source='https://example.com/test',source_hash='a'*64)
    rules=dict(product='OPTIDX',published_at=day+'T08:00:00+05:30',source=item['source'],source_hash='b'*64,
        tick=.1,lot=25,volume_unit='UNITS',opening='09:15',session_close='15:15',exit_by='15:10',lower=1,upper=200,
        margin_buy_per_lot=5000,margin_sell_per_lot=15000,capital=CAPITAL,eligible=True,fees=rates)
    rows=[dict(r,open_interest=1000+i) for i,r in enumerate(daily_data(day))]
    return mb.contract_bars(rows,item,rules,day,complete=True)


def cash(day=DAY):
    historical=session(day)
    return mb.Session(day,IDENTITY,RULES,historical.bars,TARIFF,timestamp(day+'T15:05:00+05:30'))


def available(s):
    prior={k:[] for k in mb.FRAMES}
    return next(r for i in range(len(s.bars)) if (r:=mb.decision_input(s,i,prior,['5m'],{'sector':'Test','cap_group':'Large'})))


class PortfolioTests(TestCase):
    def test_panel_selection_source_integrity_and_short_history(self):
        from insights.tests.test_multi_validation import StoredValidation
        fixture=StoredValidation()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        source,_=fixture.source()
        with TemporaryDirectory() as tmp:
            p=PortfolioLab(Lab(tmp,fixture.check),Mock(),tmp)
            proposal=dict(reports=[source],plan=None,frames=['15m','5m'])
            r=p.run(proposal,lambda _:None)
            self.assertEqual(r['status'],'MORE_HISTORY')
            self.assertEqual(r['frames'],['5m','15m'])
            self.assertEqual(r['research_dates'],['2026-11-18','2026-11-19','2026-11-20'])
            self.assertGreater(r['resolved_labels'],0)
            self.assertEqual(r,p.current(r))
            self.assertIsNone(r['model'])
            with self.assertRaises(ValueError):
                p.lab.registry.freeze(r,timestamp(DAY+'T16:10:00+05:30'))
            with self.assertRaises(ValueError):
                choose(dict(proposal,frames=['5m','5m']))

    def test_regular_buckets_roll_and_incomplete_week(self):
        days=['2026-11-'+str(n) for n in range(16,21)]
        summaries=[mb.history_summary(option(d)) for d in days]
        item=option().instrument
        monday='2026-11-23'
        pc=mb.prior_charts(summaries,monday,item,{2026:set()})
        self.assertEqual(len(pc['weekly']),1)
        self.assertEqual(len(pc['daily']),5)
        self.assertEqual(len(pc['1h']),30)
        self.assertEqual(pc['weekly'][0].closed_at,timestamp(monday+'T00:00:00+05:30'))
        self.assertFalse(mb.prior_charts(summaries[:-1],monday,item,{})['weekly'])
        self.assertFalse(mb.prior_charts(summaries,monday,dict(item,id='124'),{})['daily'])
        self.assertFalse(mb.prior_charts(summaries,days[-1],item,{})['weekly'])
        self.assertEqual(len(mb.chunks(cash().bars[:14],3)),4)

    def test_fixed_premium_fill_clock_cost_stress_margin_and_causal_features(self):
        s=option()
        sig=available(s)
        forward=mb.resolve(s,sig,reference(s),capital=CAPITAL)
        self.assertEqual(forward['start'],(sig.example.known+mb.STEP).isoformat())
        self.assertLess(forward['entry'],s.instrument['strike'])
        self.assertGreater(forward['fees']['entry']['total'],0)
        modified=replace(s,bars=s.bars[:sig.bar+1]+tuple(replace(b,close=b.high,volume=b.volume*25) for b in s.bars[sig.bar+1:]))
        self.assertEqual(sig.features,available(modified).features)
        delayed=mb.resolve(s,sig,25,stress='delay',capital=CAPITAL)
        self.assertEqual(delayed['start'],(sig.example.known+2*mb.STEP).isoformat())
        self.assertLess(mb.resolve(s,sig,25,stress='cost_x2',capital=CAPITAL)['net_r'],forward['net_r'])
        self.assertEqual(mb.resolve(s,sig,25,capital=1)['status'],'REJECTED_CAPACITY')
        p=dict(take=True,score_r=1,probability=.8,probability_band=[.75,.9])
        qty=mb.quantity_for(s,sig,p,dict(win=1.5,loss=-1.),CAPITAL,POLICY)
        self.assertGreater(qty,0)
        self.assertEqual(qty%25,0)
        self.assertEqual(mb.quantity_for(s,sig,dict(p,score_r=-1),dict(win=1.5,loss=-1.),CAPITAL,POLICY),0)
        cost=mb.estimated_friction(s,sig,qty)
        model=dict(win=1.5,loss=-1.,embedded_friction_r=cost)
        self.assertEqual(mb.priced_decision(s,sig,p,model,CAPITAL,POLICY)[0]['score_r'],p['score_r'])
        expensive=dict(p,score_r=cost/2)
        revised,size=mb.priced_decision(s,sig,expensive,dict(model,embedded_friction_r=0.),CAPITAL,POLICY)
        self.assertFalse(revised['take'])
        self.assertEqual(size,0)

    def test_overlapping_cash_contract_and_timeframes_get_one_balance(self):
        s=option()
        a=available(s)
        twin=replace(a,raw=dict(a.raw,timeframes=['15m']))
        key=mb.sleeve(s.instrument)
        sessions={(s.day,key):s}
        b=Book(sessions,{key:mb.descriptor(s.instrument)},['5m','15m'],{},ContextTape(),lambda _:None)
        estimates=[dict(score_r=2,probability=.7),dict(score_r=1,probability=.7)]
        _,trades=b.execute([a,twin],estimates,sessions,{},policy='rules')
        self.assertEqual(len(trades),1)
        self.assertEqual(trades[0]['timeframes'],['5m'])
        h=mb.reservation(s,a,25)
        self.assertEqual(conflict(h,[dict(h,isin='NIFTY')],CAPITAL,POLICY),'Existing position')
        self.assertEqual(conflict(h,[dict(h,isin='DIFFERENT',margin=CAPITAL)],CAPITAL,POLICY),'Capital allocated')
        self.assertFalse(b.support(trades,POLICY)['timeframe_15m'])

    def test_mapping_preopen_immutable_and_rejects_wrong_product(self):
        s=option()
        key='f'*64
        before=timestamp(DAY+'T08:30:00+05:30')
        req=dict(date=DAY,instrument=s.instrument,rules=s.rules)
        frozen=dict(receipt=key,book_version=mb.VERSION,securities={mb.sleeve(s.instrument):mb.descriptor(s.instrument)},holdout_start=DAY)
        with TemporaryDirectory() as tmp:
            reg=Registry(tmp)
            with reg.transaction() as db:
                reg.append(db,'f','FROZEN',key,DAY,frozen)
            self.assertEqual(register_mapping(reg,key,req,before),register_mapping(reg,key,req,before))
            with self.assertRaisesRegex(ValueError,'Conflicting'):
                register_mapping(reg,key,dict(req,instrument=dict(s.instrument,id='124')),before)
            with self.assertRaises(ValueError):
                register_mapping(reg,key,dict(req,instrument=dict(s.instrument,side='PE')),before)
            with self.assertRaises(ValueError):
                register_mapping(reg,key,req,before.replace(hour=9,minute=15))
            with self.assertRaises(ValueError):
                register_mapping(reg,key,dict(req,rules=dict(s.rules,published_at=DAY+'T09:00:00+05:30')),before)
            self.assertEqual(len(reg.records(('CONTRACT_MAPPING',))),1)
            self.assertTrue(reg.audit())

    def test_forward_book_replays_identical_trade_and_rejects_revision(self):
        s=option()
        sig=available(s)
        slot=sig.example.known
        now=slot+timedelta(seconds=5)
        key='e'*64
        k=mb.sleeve(s.instrument)
        frozen=dict(receipt=key,study='a'*64,book_version=mb.VERSION,code_hash=code_hash(),data_hash='d'*64,
                    securities={k:mb.descriptor(s.instrument)},frames=['5m'],holdout_start='2026-11-01',paper_start='2026-11-10',paper_end='2026-12-01')
        data=dict(instrument=s.instrument,rules=s.rules,slot=k)
        candidate=dict(win=1.5,loss=-1.)
        estimate=dict(take=True,score_r=1.,probability=.8,probability_band=[.7,.9],regime='RANGE',patterns=sig.raw['patterns'])
        with TemporaryDirectory() as tmp:
            w=Forward(Mock(),tmp,clock=lambda:now)
            w.store=Mock()
            w.store.read_receipt.return_value=dict(model=candidate,data_hash=frozen['data_hash'],history_seed={})
            partial=replace(s,bars=s.bars[:sig.bar+1],oi=s.oi[:sig.bar+1])
            with patch.object(book_forward,'assignment',return_value={k:data}),patch.object(book_forward,'observe_session',return_value=(partial,{})),patch.object(book_forward.challengers,'score',return_value=[estimate]):
                book_forward.observe(w,frozen,now,slot,None)
                book_forward.observe(w,frozen,now,slot,None)
            event=w.registry.records(('ISSUED',))[0]
            self.assertEqual(len(w.registry.records(('ISSUED',))),1)
            self.assertEqual(event['body']['instrument']['strike'],25000)
            w.clock=lambda:timestamp(DAY+'T16:20:00+05:30')
            corrupt=replace(s,oi=tuple(5 for _ in s.oi))
            with patch.object(book_forward,'assignment',return_value={k:data}),patch.object(book_forward,'observe_session',return_value=(corrupt,{})),self.assertRaisesRegex(ValueError,'changed'):
                book_forward.close_day(w,frozen,DAY)
            self.assertFalse(w.registry.records(('CLOSE',)))
            with patch.object(book_forward,'assignment',return_value={k:data}),patch.object(book_forward,'observe_session',return_value=(s,{})):
                settled=book_forward.close_day(w,frozen,DAY)
                self.assertEqual(settled,book_forward.close_day(w,frozen,DAY))
            outcome=settled['outcomes'][0]['model']
            target=mb.resolve(s,sig,event['body']['decision']['quantity'],capital=CAPITAL)
            self.assertEqual(outcome,target)
            self.assertFalse(settled['complete'])
            self.assertTrue(w.registry.audit())

    def test_missing_forward_mapping_blocks_all_sleeves(self):
        with TemporaryDirectory() as tmp:
            clock=timestamp(DAY+'T16:10:00+05:30')
            w=Forward(Mock(),tmp,clock=lambda:clock)
            frozen=dict(receipt='c'*64,securities={'NIFTY/OPTIDX/CE':mb.descriptor(option().instrument)},holdout_start=DAY,paper_start='2027-01-01',paper_end='2027-03-01')
            book_forward.observe(w,frozen,clock,clock,None)
            self.assertEqual(w.registry.records(('ISSUED',)),[])
            r=book_forward.close_day(w,frozen,DAY)
            self.assertFalse(r['complete'])
            self.assertEqual(r['unmapped'],['NIFTY/OPTIDX/CE'])
            w.service.broker.history.assert_not_called()

    def test_enrolment_can_record_mapping_and_protected_day_cannot_enter_training(self):
        s=option()
        now=timestamp(DAY+'T08:30:00+05:30')
        key='b'*64
        report=dict(receipt_id=key,report_id='c'*64,securities={mb.sleeve(s.instrument):mb.descriptor(s.instrument)},
                    selection_request=dict(plan='d'*64,reports=[],frames=['5m']),book_version=mb.VERSION,lineage=[])
        with TemporaryDirectory() as tmp:
            program=Program(Mock(),tmp)
            body=program.switch(report,now,True)
            register_mapping(program.registry,key,dict(date=DAY,instrument=s.instrument,rules=s.rules),now)
            with patch('insights.alpha.validation_reports.reserved_dates',return_value={DAY:['reserved']}):
                self.assertEqual(program.archive_book(body,now.date()),dict(status='PROTECTED_FORWARD_PERIOD'))
            program.corpus.service.broker.history.assert_not_called()

    def test_calendar_provenance_and_protected_dates(self):
        now=timestamp('2027-01-15T10:00:00+05:30')
        record=dict(year=2027,holidays=['2027-01-26'],source='https://example.com/calendar',source_hash='b'*64,published_at='2026-12-01T16:10:00+05:30')
        with TemporaryDirectory() as tmp:
            reg=Registry(tmp)
            register_calendar(reg,record,now)
            self.assertIn('2027-01-26',reg.calendars(2027)[2027])
            self.assertEqual(reg.calendars(2027,{'2027-01-05'},remember=True)[2027],{'2027-01-26'})
            with reg.transaction() as db:
                reg.append(db,'f','FROZEN','m','2026-12-20',dict(holdout_start='2026-12-21',paper_end='2027-04-01'))
            with self.assertRaisesRegex(ValueError,'elapsed'):
                register_calendar(reg,dict(record,holidays=['2027-01-05','2027-01-26']),now)

    def test_new_software_can_replace_a_stale_frozen_study_without_releasing_reserved_dates(self):
        from insights.alpha.validation_reports import reserved_dates
        now=timestamp(DAY+'T16:00:00+05:30')
        with TemporaryDirectory() as tmp:
            reg=Registry(tmp)
            old=dict(receipt='a'*64,code_hash='old',holdout_start='2026-11-19',paper_end='2027-03-04')
            with reg.transaction() as db:
                reg.append(db,'old','FROZEN',old['receipt'],DAY,old)
            report=dict(status='READY_FOR_FORWARD',code_hash=code_hash(),gates={'passed':True},model={'kind':'logistic'},
                        data_hash='e'*64,receipt_id='b'*64,report_id='c'*64,securities={},policy=asdict(POLICY))
            reg.freeze(report,now)
            self.assertEqual(reg.records(('SUPERSEDED',))[0]['body']['replaced_by'],report['receipt_id'])
            reports=Mock()
            reports.equity_index.return_value=[]
            reports.holdout_reservations.return_value={}
            dates=reserved_dates(['2026-11-30'],reports,Mock(),registry=reg)
            self.assertEqual(len(dates['2026-11-30']),2)
            with self.assertRaisesRegex(ValueError,'already owns'):
                reg.freeze(dict(report,receipt_id='d'*64),now)

    def test_promotion_requires_matching_trade_evidence_for_every_requested_frame(self):
        from insights.alpha.forward_lab import decision, phase, public_decision
        from insights.alpha.calendar import HOLIDAYS
        created=timestamp('2026-07-31T18:00:00+05:30')
        item=option().instrument
        security=mb.sleeve(item)
        history=dict(status='READY_FOR_FORWARD',model={'kind':'logistic'},gates={'fixture':True},code_hash=code_hash(),
            data_hash='b'*64,report_id='a'*64,receipt_id='c'*64,policy=asdict(POLICY),book_version=mb.VERSION,
            securities={security:mb.descriptor(item)},frames=['5m','15m'])
        for sampled in (['5m'],['5m','15m']):
            with self.subTest(sampled=sampled), TemporaryDirectory() as root:
                reg=Registry(root)
                f=reg.freeze(history,created)
                last=timestamp(f['paper_end']+'T16:00:00+05:30')
                days=mb.weekdays(date.fromisoformat(f['holdout_start']),last.date()-timedelta(days=1),{2026:HOLIDAYS})
                with reg.transaction() as db:
                    for day in days:
                        net=dict(status='RESOLVED',net_r=1.,end=str(day)+'T14:05:00+05:30')
                        trade=dict(isin=security,instrument=item,regime='TREND',patterns=['Hammer'],probability=1.,
                                   direction='BUY',timeframes=sampled,rules=dict(net,net_r=.1),model=net)
                        payload=dict(phase=phase(f,str(day)),complete=True,expected=48,observed=48,outcomes=[trade,trade])
                        reg.append(db,'close/'+str(day),'CLOSE',f['receipt'],str(day),payload)
                early=public_decision(reg,f,last-timedelta(days=1))
                self.assertNotIn('net_r',early['holdout'])
                self.assertEqual(decision(reg,f['receipt'],last)['eligible'],len(sampled)==2)
                if len(sampled)==2:
                    self.assertEqual(reg.change(f['receipt'],last),f['receipt'])
                    self.assertIsNone(reg.change(f['receipt'],last+timedelta(minutes=1),rollback=True))
                else:
                    with self.assertRaises(ValueError):
                        reg.change(f['receipt'],last)
                self.assertTrue(reg.audit())

    def test_bounded_correction_uses_two_training_periods_and_only_suppresses_its_own_model(self):
        import numpy as np
        from insights.alpha import challengers
        from insights.alpha.lab_data import NAMES
        from insights.tests.test_alpha_lab import samples
        _,_,rows=samples(36)
        for i,s in enumerate(rows):
            s.raw=dict(s.raw,patterns=['Repeated loss' if i%2==0 else 'Other'])
        net=np.array([-1. if i%2==0 else 1. for i in range(len(rows))])
        x=np.zeros((len(rows),len(NAMES)))
        x[:,0]=net
        x[:,1]=net*np.repeat([1,-1],len(rows)//2)
        model=challengers.regime_filter(dict(win=1.5,loss=-1.),rows,x,net,np.ones(len(rows)))
        self.assertEqual(model['columns'],[0])
        self.assertEqual(model['suppressed'],[['RANGE','Repeated loss']])
        model.update(slope=0.,intercept=2.,radius=1.,bands=[[.8,.95]]*5)
        scores=challengers.score(model,rows[:2])
        self.assertFalse(scores[0]['take'])
        self.assertTrue(scores[1]['take'])
        self.assertEqual(scores[0]['suppressed_patterns'],['Repeated loss'])
