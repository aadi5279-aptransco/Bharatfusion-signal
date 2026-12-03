"""The prospective clock, purging, storage and learned model paths are independent of broker credentials."""
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np

from insights.alpha import challengers, geometry_models, model_lab
from insights.alpha.benchmark_strategies import Session
from insights.alpha.forward_lab import Forward, expected_slots, phase, position
from insights.alpha.lab_data import Example, NAMES, Signal, labels_as_of, structure
from insights.alpha.lab_registry import Registry
from insights.alpha.multi_validation import Member
from insights.alpha.readiness import timestamp
from insights.alpha.selection_risk import deflated, overfit, partitions, reality_check, selection_metrics
from insights.alpha.tariff_book import dated, register
from insights.alpha.cash_costs import TARIFF
from insights.config import IST
from insights.tests.test_research_benchmarks import session


def samples(n=84):
    rng=np.random.default_rng(3819)
    examples,rows=[],[]
    days=[]
    start=date(2026,5,4)
    for i in range(n):
        d=start+timedelta(days=i)
        clock=datetime.combine(d,datetime.min.time(),IST).replace(hour=11)
        day=d.isoformat()
        days.append(day)
        for j in range(2):
            y=(i+j)%2
            ex=Example(str(j),day,clock,rng.normal(size=(16,5)),('Hammer',) if y else ('Flag',),())
            out=dict(status='RESOLVED',end=(clock+timedelta(minutes=5)).isoformat(),net_r=1.4 if y else -.9)
            examples.append(ex)
            rows.append(Signal(ex,tuple(rng.normal(size=len(NAMES))), 'RANGE',
                               dict(patterns=list(ex.patterns),direction='BUY',rule_score=65),out,25))
    return days,examples,rows


class ModelTests(unittest.TestCase):
    def test_learned_geometry_and_numerical_gradients(self):
        rng=np.random.default_rng(52)
        x=rng.normal(size=(8,16,5))
        y=np.array([[int(j%2==0),int(j%3==0)] for j in range(len(x))])
        for arch in ('cnn','transformer'):
            model=geometry_models.fit(x,y,arch,epochs=2)
            pred=geometry_models.predict(json.loads(json.dumps(model)),x)
            self.assertEqual(pred.shape,(8,2))
            self.assertTrue(np.all((pred>0)&(pred<1)))
            w={k:np.array(v) for k,v in model['weights'].items()}
            pooled,back=geometry_models.encode(x,w,arch)
            loss=rng.normal(size=pooled.shape)
            gradients=back(loss)
            for name,g in gradients.items():
                index=np.unravel_index(abs(g).argmax(),g.shape)
                old=w[name][index]
                w[name][index]=old+1e-5
                plus=(geometry_models.encode(x,w,arch)[0]*loss).sum()
                w[name][index]=old-1e-5
                minus=(geometry_models.encode(x,w,arch)[0]*loss).sum()
                w[name][index]=old
                self.assertAlmostEqual(g[index],(plus-minus)/2e-5,places=5,msg=arch+' '+name)

    def test_causal_feature_prefix_and_gold_publication_time(self):
        s=session('2026-11-18')
        raw=dict(direction='BUY',rule_score=68,patterns=['Hammer'])
        known=s.bars[35].closed_at
        for bars in (s.bars,s.bars[:36]+tuple(replace(b,high=b.high*10) for b in s.bars[36:])):
            vec,regime,x=structure(tuple(b for b in bars if b.closed_at<=known),raw)
            self.assertEqual(vec,structure(s.bars[:36],raw)[0])
            self.assertTrue(np.array_equal(x,structure(s.bars[:36],raw)[2]))
        ex=Example('A',s.day,known,x,('Hammer',),((s.bars[-1].closed_at.isoformat(),'Hammer','REJECT'),))
        self.assertEqual(labels_as_of(ex,known),{'Hammer'})
        self.assertEqual(labels_as_of(ex,s.bars[-1].closed_at+timedelta(seconds=1)),set())

    def test_cpcv_and_selection_returns(self):
        days,_,_=samples(42)
        folds=list(partitions(days))
        self.assertEqual(len(folds),15)
        for _,train,test in folds:
            self.assertTrue(all(abs((date.fromisoformat(a)-date.fromisoformat(b)).days)>1 for a in train for b in test))
        m=np.random.default_rng(42).normal(size=(50,3))
        self.assertIsNotNone(deflated(m[:,0],[.12,.2,.3]))
        self.assertEqual(overfit(m)['splits'],20)
        self.assertEqual(reality_check(m,np.zeros(50)),reality_check(m,np.zeros(50)))
        self.assertIsNone(selection_metrics([dict(a=None,b=0)],['a'],['b'])['winner'])

    def test_development_separated_from_calibration_and_reference(self):
        days,ex,rows=samples()
        train,(_,cal,ref),_,_=challengers.splits(rows,days)
        self.assertGreater((date.fromisoformat(cal[0].day)-date.fromisoformat(train[-1])).days,1)
        self.assertGreater((date.fromisoformat(ref[0].day)-date.fromisoformat(cal[-1].day)).days,1)
        models=challengers.fit_suite(rows,ex,days[:-6],advanced=False)
        changed=rows[:-12]+[replace(r,outcome=dict(r.outcome,net_r=-999)) for r in rows[-12:]]
        self.assertEqual(models,challengers.fit_suite(changed,ex,days[:-6],advanced=False))
        out=challengers.score(models['logistic'],rows[-2:],explain=True)
        self.assertTrue(all(o['take']==(o['score_r']>0 and o['interval_r'] is not None) for o in out))

    @unittest.skipIf(challengers.tree_library() is None,'Phase 3 LightGBM dependency is absent')
    def test_tree_and_two_temporal_encoders_roundtrip(self):
        days,examples,rows=samples(62)
        models=challengers.fit_suite(rows,examples,days)
        self.assertEqual(set(models),set(challengers.TRIALS))
        for m in models.values():
            estimates=challengers.score(json.loads(json.dumps(m)),rows[:3],explain=True)
            self.assertEqual(len(estimates),3)
            self.assertTrue(all(len(x['factors'])==3 for x in estimates))

    def test_small_verified_replay_has_precise_blocker(self):
        s=session('2026-11-18')
        member=Member(dict(isin='I',report_id='A',ticker='EXAMPLE'),[s])
        r=model_lab.research([member],{'A':dict(instrument=dict(id='12'),detections=[])},lambda _:None,
                             fetch=lambda _:self.fail('unexpected network'))
        self.assertEqual(r['status'],'MORE_HISTORY')
        self.assertIsNone(r['model'])
        self.assertEqual(r['research_dates'],[s.day])
        self.assertGreater(r['resolved_labels'],0)
        self.assertFalse(r['promotion_allowed'])


class GovernanceTests(unittest.TestCase):
    def test_registry_consistency_and_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            reg=Registry(tmp)
            self.assertIsNone(reg.status()['champion'])
            self.assertFalse(reg.path.exists())
            now=datetime(2026,11,18,16,tzinfo=IST)
            base=dict(receipt_id='a'*64,report_id='b'*64,code_hash=model_lab.code_hash(),data_hash='c'*64,
                      model={'kind':'fixture'},gates={'positive':True},status='READY_FOR_FORWARD',
                      securities={},policy=asdict(model_lab.POLICY))
            with self.assertRaises(ValueError):
                reg.freeze(dict(base,status='REJECTED'),now)
            r=reg.freeze(base,now)
            self.assertEqual(reg.freeze(base,now+timedelta(days=1)),r)
            self.assertEqual(phase(r,'2026-11-18'),None)
            self.assertEqual(phase(r,'2026-11-19'),'HOLDOUT')
            self.assertEqual(phase(r,r['paper_start']),'PAPER')
            with self.assertRaises(ValueError):
                reg.change(base['receipt_id'],now)
            with reg.transaction() as db:
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute('DELETE FROM ledger')
            self.assertTrue(reg.audit())
            self.assertEqual(len(list(expected_slots(r['paper_start']))),48)

    def test_dated_tariff_idempotency_and_overlap(self):
        with tempfile.TemporaryDirectory() as tmp:
            charges=asdict(TARIFF)
            for k in ('source','version','valid_from','valid_until'):
                charges.pop(k)
            ref=dict(first='2025-01-01',last='2025-01-31',sources=[dict(url='https://example.org/fees',sha256='a'*64)],
                     intraday=charges,delivery=charges)
            db=Path(tmp)/'tariffs.sqlite'
            with patch('insights.alpha.tariff_book.path',return_value=db):
                key=register(ref)
                self.assertEqual(key,register(ref))
                self.assertEqual(dated(date(2025,1,15)).version,key+'/intraday')
                with self.assertRaises(ValueError):
                    register(dict(ref,last='2025-02-01'))
                with self.assertRaises(ValueError):
                    dated(date(2025,2,15))

    def test_unenrolled_scheduler_no_calls_or_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            service=Mock()
            Forward(service,tmp).tick(set())
            self.assertEqual(service.mock_calls,[])
            self.assertFalse(Registry(tmp).path.exists())
        self.assertEqual(position(dict(win=2,loss=-1),dict(take=False),200,1,100000,1),0)
