"""Optional access to public, dated NSE files. Set BHARATSIGNAL_CHECK_NSE_ARCHIVES=1 to run."""
import hashlib
import json
import os
import unittest
from fractions import Fraction
from datetime import date

from insights.alpha.nse_evidence import (actions_result, actions_url, archive_rows, archive_url,
    download, futures_result, master_result, master_url, share_factor)


@unittest.skipUnless(os.environ.get('BHARATSIGNAL_CHECK_NSE_ARCHIVES') == '1', 'Public NSE archives are opt-in.')
class DatedNSEFiles(unittest.TestCase):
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
                actions = actions_result(download(actions_url(day, row['TckrSymb'])), day, row['TckrSymb'], row['ISIN'])
                self.assertIn(actions['status'], ('NO_RECORD_RETURNED','EX_DATE_REVIEW'))
                print('NSE_SESSION '+json.dumps(dict(date=day.isoformat(), ticker=row['TckrSymb'], isin=row['ISIN'],
                      low=row['LwPric'], high=row['HghPric'], volume=row['TtlTradgVol'],
                      cash_hash=hashlib.sha256(cash_bytes).hexdigest(), cas=flag,
                      master_hash=hashlib.sha256(master_bytes).hexdigest(),
                      stock_future_expiries=derivative['expiries'], ex_date_screen=actions['status'])), flush=True)

    def test_action_query_across_dates_and_known_bonus(self):
        for start, end in [(date(2026,11,18), date(2026,11,20)), (date(2024,10,25), date(2024,10,29))]:
            with self.subTest(start=start):
                raw = download(actions_url(start, 'RELIANCE', end=end))
                result = actions_result(raw, start, 'RELIANCE', 'INE002A01018', end=end)
                if start.year == 2024:
                    bonus = [e for e in result['events'] if e['ex_date'] == '2024-10-28']
                    self.assertEqual(len(bonus), 1, result)
                    self.assertEqual(share_factor(bonus[0]['purpose']), Fraction(2))
                print('NSE_ACTION_WINDOW '+json.dumps(dict(start=start.isoformat(), end=end.isoformat(),
                      events=result['events'], sha256=hashlib.sha256(raw).hexdigest())), flush=True)

    def test_dated_equity_eligibility_inputs(self):
        import csv, gzip, io
        from datetime import timedelta
        for n in (18, 19, 20):
            day = date(2026, 11, n)
            prior = day - timedelta(days=1)
            raw = download(master_url(day))
            row = next(r for r in csv.DictReader(io.StringIO(gzip.decompress(raw).decode('utf-8-sig')))
                       if (r['FinInstrmId'], r['SctySrs']) == ('2885', 'EQ'))
            print('PUBLIC_EQUITY_MASTER '+json.dumps(dict(date=str(day), row=row)), flush=True)
            url = 'https://nsearchives.nseindia.in/content/cm/REG1_IND'+prior.strftime('%d%m%y')+'.csv'
            reg = download(url)
            reader=csv.DictReader(io.StringIO(reg.decode('utf-8-sig')))
            relevant=[r for r in reader if r.get('Symbol','').strip()=='RELIANCE']
            print('PUBLIC_REG_ROW '+json.dumps(dict(prior=str(prior), rows=relevant, sha256=hashlib.sha256(reg).hexdigest())),flush=True)
            prior_raw=download(master_url(prior))
            prior_row=next(r for r in csv.DictReader(io.StringIO(gzip.decompress(prior_raw).decode('utf-8-sig'))) if r['FinInstrmId']=='2885')
            cash_raw=download(archive_url('CM',day))
            cash=next(r for r in archive_rows(cash_raw,'CM',day,set()) if r['FinInstrmId']=='2885')
            print('PUBLIC_RULE_ROW '+json.dumps(dict(day=str(day), prior=str(prior), prior_master={k:prior_row[k] for k in ('BidIntrvl','NewBrdLotQty','SctyStsNrmlMkt','PrtdToTrad','ElgbltyNrmlMkt','PricRg','DelFlg','ISIN','ElgbltyClsgAuctnSsn')}, prior_sha=hashlib.sha256(prior_raw).hexdigest(), close_fields={k:v for k,v in cash.items() if 'pric' in k.lower() or 'cls' in k.lower()})),flush=True)
            self.assertTrue(relevant)
