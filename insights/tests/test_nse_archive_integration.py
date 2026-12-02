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
            from urllib.parse import urlencode
            from insights.alpha.nse_evidence import SourceError
            ident = 'REG1_IND'+prior.strftime('%d%m%y')+'.csv'
            archive = dict(name='Surveillance Indicator New', type='archives',category='capital-market',section='equities')
            urls = ['https://www.nseindia.in/api/reports?'+urlencode(dict(archives=json.dumps([archive]), date=prior.strftime('%d-%b-%Y'),type='equities',mode='single')),
                    *['https://nsearchives.nseindia.com/'+prefix+ident for prefix in ('content/cm/','content/','archives/equities/surveillance/','content/equities/')]]
            if n==18:
                try:
                    from urllib.request import Request, urlopen
                    req=Request('https://www.nseindia.in/api/daily-reports?key=CM',headers={'User-Agent':'Mozilla/5.0'})
                    listing=json.load(urlopen(req,timeout=7))
                    def walk(obj):
                        if isinstance(obj,list):
                            for val in obj: walk(val)
                        elif isinstance(obj,dict):
                            if any('REG1_IND' in str(v) for v in obj.values() if isinstance(v,str)):
                                print('PUBLIC_LISTING '+json.dumps(obj)[:2000], flush=True)
                            for val in obj.values(): walk(val)
                    walk(listing)
                except Exception as exc: print('PUBLIC_LISTING_ERROR '+str(exc),flush=True)
            for url in urls:
                try: reg=download(url)
                except SourceError as exc:
                    print('PUBLIC_SOURCE '+url+' '+str(exc),flush=True)
                    continue
                lines=reg.decode('utf-8-sig',errors='replace').splitlines()
                selected = [line for line in lines if 'INE002A01018' in line or ',RELIANCE,' in line]
                print('PUBLIC_SURVEILLANCE '+json.dumps(dict(url=url,date=str(prior), headers=lines[:2], matched=selected[:2], sha256=hashlib.sha256(reg).hexdigest()))[:2400], flush=True)
                if selected: break
            else: self.fail('Could not retrieve dated surveillance file')
