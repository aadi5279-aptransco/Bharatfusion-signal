"""Optional access to public, dated NSE files. Set BHARATSIGNAL_CHECK_NSE_ARCHIVES=1 to run."""
import hashlib
import json
import os
import unittest
from fractions import Fraction
from datetime import date

from insights.alpha.action_archives import action_evidence
from insights.alpha.nse_evidence import (actions_result, actions_url, archive_rows, archive_url,
    download, futures_result, master_result, master_url, share_factor)


@unittest.skipUnless(os.environ.get('BHARATSIGNAL_CHECK_NSE_ARCHIVES') == '1', 'Public NSE archives are opt-in.')
class DatedNSEFiles(unittest.TestCase):
    def test_current_cash_members_and_banknifty_crosswalk(self):
        import tempfile
        from datetime import datetime
        from unittest.mock import patch
        import data
        from insights.brokers.dhan import DhanReadOnly
        from insights.config import IST
        from insights.data_layer.transport import Transport
        from insights.phase5_broker import cap_samples

        with tempfile.TemporaryDirectory() as folder, patch.object(data,'_MASTER',None):
            broker = DhanReadOnly(transport=Transport(folder, lambda: ('','')), allow_renewal=False)
            data._MASTER = broker.master.load()
            for name, sample in cap_samples(broker):
                with self.subTest(index=name):
                    mapped = sample()
                    self.assertEqual(mapped['segment'],'NSE_EQ')
                    self.assertEqual(mapped['membership'],name)
                    self.assertTrue(mapped['id'].isdigit() and mapped['isin'].startswith('IN'))
                    print('CURRENT_CASH_MEMBER',name,mapped['ticker'],mapped['isin'],mapped['membership_url'], flush=True)
            future = broker.index_future(dict(id='25',symbol='BANKNIFTY'), datetime.now(IST))
            self.assertIsNotNone(future)
            self.assertEqual(future['instrument'],'FUTIDX')
            print('CURRENT_BANKNIFTY_FUTURE',future['symbol'],future['id'],future['mapping_method'], flush=True)

    def test_fixed_nifty_option_identity_and_board_lot(self):
        from insights.alpha.nse_evidence import contract_row
        day=date(2026,11,18)
        data=download(archive_url('FO',day))
        raw=next(r for r in archive_rows(data,'FO',day,{'OptnTp','StrkPric','TtlTradgVol','XpryDt','FininstrmActlXpryDt'})
                 if r['FinInstrmTp']=='IDO' and r['TckrSymb']=='NIFTY' and r['OptnTp']=='CE' and float(r['TtlTradgVol'])>0)
        item=dict(id=raw['FinInstrmId'],ticker='NIFTY',instrument='OPTIDX',side='CE',
                  strike=float(raw['StrkPric']),expiry=raw['FininstrmActlXpryDt'] or raw['XpryDt'])
        evidence=contract_row(data,day,item)
        self.assertEqual(evidence['status'],'MATCHED')
        self.assertGreater(evidence['lot'],0)

    def test_reliance_cash_cas_futures_and_ex_dates(self):
        for day_number in (18, 19, 20):
            day = date(2026, 11, day_number)
            with self.subTest(day=day):
                cash_bytes = download(archive_url('CM', day))
                rows = [r for r in archive_rows(cash_bytes, 'CM', day, {'ISIN','SctySrs','HghPric','LwPric','TtlTradgVol'})
                        if (r['FinInstrmId'], r['SctySrs'], r['FinInstrmTp']) == ('2885', 'EQ', 'STK')]
                self.assertEqual(len(rows), 1)
                row = rows[0]
                self.assertEqual((row['TckrSymb'], row['ISIN']), ('RELIANCE','INE002A01018'))
                master_bytes = download(master_url(day))
                flag = master_result(master_bytes, dict(ticker=row['TckrSymb'], isin=row['ISIN']), '2885')
                self.assertEqual(flag['status'], 'CAS_ELIGIBLE', flag)
                derivative = futures_result(download(archive_url('FO', day)), day, row['TckrSymb'])
                self.assertEqual(derivative['status'], 'TRADED_STOCK_FUTURE')
                actions = action_evidence(day,row['TckrSymb'],row['ISIN'])
                self.assertIn(actions['status'], ('NO_RECORD_RETURNED','EX_DATE_REVIEW'), actions)
                print('NSE_SESSION '+json.dumps(dict(date=day.isoformat(), ticker=row['TckrSymb'], isin=row['ISIN'],
                      low=row['LwPric'], high=row['HghPric'], volume=row['TtlTradgVol'],
                      cash_hash=hashlib.sha256(cash_bytes).hexdigest(), cas=flag,
                      master_hash=hashlib.sha256(master_bytes).hexdigest(),
                      stock_future_expiries=derivative['expiries'], ex_date_screen=actions['status'])), flush=True)

    def test_action_query_across_dates_and_known_bonus(self):
        for start, end in [(date(2026,11,18), date(2026,11,20)), (date(2024,10,25), date(2024,10,29))]:
            with self.subTest(start=start):
                result = action_evidence(start,'RELIANCE','INE002A01018',end=end)
                self.assertIn(result['status'],('NO_RECORD_RETURNED','EX_DATE_REVIEW'),result)
                if start.year == 2024:
                    bonus = [e for e in result['events'] if e['ex_date'] == '2024-10-28']
                    self.assertEqual(len(bonus), 1, result)
                    self.assertEqual(share_factor(bonus[0]['purpose']), Fraction(2))
                print('NSE_ACTION_WINDOW '+json.dumps(dict(start=start.isoformat(), end=end.isoformat(),
                      events=result['events'], sha256=result['sha256'])), flush=True)

    def test_dated_equity_eligibility_inputs(self):
        from insights.alpha.replay_eligibility import eligibility
        identity = dict(ticker='RELIANCE',isin='INE002A01018')
        expected_ranges = {18:(1230.3,1503.7), 19:(1226.7,1499.3), 20:(1238.1,1513.1)}
        for n, price_range in expected_ranges.items():
            day = date(2026,11,n)
            with self.subTest(day=day):
                result = eligibility(day, identity, '2885', download)
                self.assertEqual(result['issues'], [], result)
                self.assertEqual(result['source_date'], str(date(2026,11,n-1)))
                master = result['master']
                self.assertEqual((master['tick'],master['lot']),(.1,1))
                self.assertEqual((master['lower'],master['upper']),price_range)
                notice = result['surveillance']
                self.assertEqual((notice['status'],notice['trading_status'],notice['flagged']),('SURVEILLANCE_CLEAR','A',{}))
                print('NSE_REPLAY_ELIGIBILITY '+json.dumps(result),flush=True)

    def test_nifty_price_index_archives(self):
        from insights.alpha.index_benchmark import nifty_reference
        for day in (date(2026,11,18),date(2026,11,19),date(2026,11,20)):
            with self.subTest(day=day):
                result=nifty_reference(day,day,download)
                self.assertEqual(result['status'],'PRICE_INDEX',result)
                self.assertEqual(len(result['sources']),1)
                print('NSE_NIFTY_BENCHMARK '+json.dumps(result['sources'][0]),flush=True)
