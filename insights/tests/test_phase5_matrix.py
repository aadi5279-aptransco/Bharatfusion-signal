"""Regression fixtures for the 9 December 2026 live Phase 5 matrix."""
import unittest
from unittest.mock import Mock, patch
from datetime import date
from urllib.error import URLError

import pandas as pd

from insights import phase0_check as phase0, phase5_broker as phase5
from insights.alpha import sessions
from insights.config import IST
from insights.data_layer.contracts import resolve_index_future
from insights.data_layer.evidence import candle_evidence, result_status
from insights.data_layer.transport import DataError
from insights.data_layer.history import HistoryStore
from insights.tests.test_phase0_data import transport
from tempfile import TemporaryDirectory
from insights.tests.test_phase0_contracts import ITEM as BANK, row
from insights.tests.test_phase0_evidence import bars

NOW = pd.Timestamp('2026-12-09 14:18', tz=IST)
CASH = dict(id='2885', kind='stock', segment='NSE_EQ', instrument='EQUITY')
OPTION = dict(id='123', kind='option', segment='NSE_FNO', instrument='OPTIDX',
              expiry='2026-12-29', strike=64100, side='PE')


def mapping(**changes):
    base = dict(SEGMENT='D', UNDERLYING_SECURITY_ID='26009', SM_EXPIRY_DATE='2026-12-29')
    return row(**dict(base, **changes))


def evidence(day, size, item, period=5):
    start = pd.Timestamp(day+' 09:15', tz=IST)
    frame = bars(pd.date_range(start, periods=size, freq=f'{period}min'))
    if item.get('kind') == 'option':
        frame['oi'] = 100
    return candle_evidence(frame, period, NOW, item)


class MatrixTests(unittest.TestCase):
    def test_daily_cache_excludes_forming_derivative_during_extended_close(self):
        stamp = pd.Timestamp('2026-12-08 00:00', tz=IST)
        data = dict(timestamp=[stamp.timestamp()],open=[2],high=[3],low=[1],close=[2],volume=[6])
        sender = Mock(return_value=data)
        req = dict(securityId='123',exchangeSegment='NSE_FNO',instrument='OPTIDX',
                   fromDate='2026-12-08',toDate='2026-12-09',oi=False)
        with TemporaryDirectory() as tmp:
            store = HistoryStore(transport(tmp,sender))
            before = store.fetch('/charts/historical',req,stamp+pd.Timedelta(hours=15,minutes=42))
            self.assertEqual(before['data']['timestamp'],[])
            closed = store.fetch('/charts/historical',req,stamp+pd.Timedelta(hours=15,minutes=45))
            self.assertEqual(closed['data']['timestamp'],data['timestamp'])
            self.assertEqual(sender.call_count,2)

    def test_dual_id_crosswalk_requires_unique_exchange_evidence(self):
        spot = mapping(INSTRUMENT='INDEX', SEGMENT='I', SECURITY_ID='25', UNDERLYING_SECURITY_ID='25')
        opt = mapping(INSTRUMENT='OPTIDX', SECURITY_ID='102')
        future = mapping()
        def resolve(*rows):
            return resolve_index_future(pd.DataFrame(rows), BANK, NOW)
        matched = resolve(spot, future, opt)
        self.assertIsNotNone(matched)
        self.assertEqual((matched['id'], matched['underlying_id'], matched['master_underlying_id']),
                         ('12345', '25', '26009'))
        self.assertIsNone(resolve(future, opt))
        self.assertIsNone(resolve(spot, future))
        self.assertIsNone(resolve(spot, future, dict(opt, EXCH_ID='BSE')))
        self.assertIsNone(resolve(spot, future, opt, dict(opt, UNDERLYING_SYMBOL='NIFTY')))
        self.assertIsNone(resolve(spot, future, opt, dict(spot, SECURITY_ID='26009', UNDERLYING_SYMBOL='NIFTY')))
        self.assertIsNone(resolve(spot, future, opt, dict(opt, UNDERLYING_SECURITY_ID='26010')))
        self.assertIsNone(resolve(spot, future, opt, dict(future, SECURITY_ID='456')))

    def test_dated_cash_grid_distinguishes_conditional_tail_and_interior_gap(self):
        data = evidence('2026-12-04', 72, CASH)
        s = data['returned_quality']['sessions'][0]
        self.assertEqual((s['missing_full_grid_bars'], s['conditional_missing_bars']), (0, 3))
        self.assertNotIn('OBSERVED_SESSION_COVERAGE_INCOMPLETE', data['warnings'])
        self.assertEqual(result_status(data), 'REVIEW')
        data = evidence('2026-12-07', 72, CASH)
        self.assertEqual(data['returned_quality']['sessions'][0]['missing_full_grid_bars'], 3)
        self.assertIn('OBSERVED_SESSION_COVERAGE_INCOMPLETE', data['warnings'])
        data = evidence('2026-12-04', 71, CASH)
        self.assertEqual(data['returned_quality']['sessions'][0]['missing_full_grid_bars'], 1)

    def test_derivative_grid_uses_date_type_and_own_expiry(self):
        for day, item, count in [
            ('2026-12-04', OPTION, 77), ('2026-12-07', OPTION, 78),
            ('2026-12-08', dict(OPTION, expiry='2026-12-08'), 75),
            ('2026-12-08', dict(OPTION, instrument='OPTSTK', expiry='2026-12-08'), 78),
        ]:
            with self.subTest(day=day, item=item):
                data = evidence(day, count, item)
                self.assertFalse(data['quality_warnings'])
                self.assertEqual(result_status(data), 'PASS')
                self.assertFalse(data['research_baseline_met'])
        self.assertIn('OUTSIDE_REGULAR_SESSION_REFERENCE', evidence('2026-12-07',79,OPTION)['warnings'])
        self.assertIn('SESSION_END_PARTIAL_BARS_REQUIRE_REVIEW',evidence('2026-12-07',7,OPTION,60)['warnings'])
        self.assertEqual(sessions.regular_session_bounds(dict(OPTION, expiry=None),date(2026,12,8))[:2], (930,945))

    def test_constituent_archive_fallback_exact_isin_and_source_failures(self):
        fixture = b'Company Name,Symbol,Series,ISIN Code\nAlpha,ALPHA,EQ,INE000X01011\n'
        broker = Mock()
        broker.longterm_instruments.return_value = [dict(CASH, isin='INE000X01011', symbol='ALPHA LTD')]
        with patch.object(phase5,'read_constituent_csv',side_effect=[b'<html/>',fixture]) as read:
            result = phase5.representative(broker,'Fixture','ind_nifty100list.csv',1)
        self.assertEqual(read.call_count,2)
        self.assertEqual(result['ticker'],'ALPHA')
        self.assertEqual(result['source_attempts'][0]['status'],'INVALID_CONSTITUENT_FILE')
        with patch.object(phase5,'read_constituent_csv',side_effect=URLError('internal details')):
            with self.assertRaises(phase0.CashSampleUnavailable) as err:
                phase5.representative(broker,'Fixture','ind_nifty100list.csv',1)
            self.assertEqual(err.exception.reason,'CONSTITUENT_SOURCES_UNAVAILABLE')
            self.assertEqual(len(err.exception.attempts),2)
        broker.longterm_instruments.return_value *= 2
        with patch.object(phase5,'read_constituent_csv',return_value=fixture):
            with self.assertRaises(phase0.CashSampleUnavailable) as err:
                phase5.representative(broker,'Fixture','ind_nifty100list.csv',1)
            self.assertEqual(err.exception.reason,'NO_UNIQUE_NSE_EQ_ISIN_MATCH')

    def test_daily_retry_uses_only_observed_closed_day_and_same_option(self):
        broker = Mock()
        day = pd.Timestamp('2026-12-08', tz=IST)
        raw = dict(open=[100], high=[104], low=[99], close=[102], volume=[20],
                   timestamp=[day.timestamp()], open_interest=[21])
        broker.transport.request.return_value = raw
        seen = [dict(date=str(x)) for x in (day.date(),NOW.date())]
        result = phase0.option_daily_retry(broker,OPTION,NOW,seen)
        self.assertEqual(result['status'],'PASS')
        self.assertTrue(result['result']['oi_available'])
        path_args = broker.transport.request.call_args.args
        self.assertEqual(path_args,('POST','/charts/historical',dict(securityId='123',exchangeSegment='NSE_FNO',
                          instrument='OPTIDX',oi=True,fromDate='2026-12-08',toDate='2026-12-09')))
        for invalid in (dict(raw, timestamp=[NOW.timestamp()]), dict(raw,open_interest=[]),
                        {k:v for k,v in raw.items() if k!='open_interest'}):
            broker.transport.request.return_value = invalid
            self.assertEqual(phase0.option_daily_retry(broker,OPTION,NOW,seen)['status'],'UNAVAILABLE')
        broker.transport.request.side_effect = DataError('private detail',code='DH-907')
        failed = phase0.option_daily_retry(broker,OPTION,NOW,seen)
        self.assertEqual(failed['error_code'],'DH-907')
        self.assertNotIn('private detail',repr(failed))
        broker.transport.request.reset_mock()
        result = phase0.option_daily_retry(broker,OPTION,NOW,[dict(date=NOW.date().isoformat())])
        self.assertEqual(result['status'],'NOT_RUN')
        broker.transport.request.assert_not_called()

    def test_matrix_keeps_full_window_failure_and_skips_retry_for_auth(self):
        broker = Mock()
        broker.configured.return_value = True
        broker.check_profile.return_value = dict(status='VERIFIED RESPONSE',data_plan='Active')
        broker.instruments.return_value = [dict(BANK, kind='index')]
        broker.master.status = {}
        broker.index_future.return_value = None
        broker.expiry_list.return_value = ['2099-12-31']
        broker.option_chain.return_value = dict(last_price=64100,oc={'64100':dict(ce={'security_id':'123'},pe={'security_id':'124'})})
        broker.data_status.return_value = {'quality':{}}
        frame = bars(pd.date_range('2026-12-08 09:15', periods=1, tz=IST))
        frame['oi'] = 21
        broker.history.return_value = frame
        broker.daily.side_effect = lambda item,*args,**kw: self._daily_sample(item,frame)
        broker.transport.request.return_value = dict(open=[100],high=[101],low=[99],close=[100],volume=[20],
                                                     timestamp=[frame.index[0].normalize().timestamp()],open_interest=[21])
        with patch.object(phase0,'datetime',wraps=phase0.datetime) as clock:
            clock.now.return_value = NOW
            result = phase0.run(True,broker=broker)
        checks = {c['check']:c for c in result['checks']}
        ce,pe = (checks['BANKNIFTY ATM '+side+' 1440m'] for side in ('CE','PE'))
        self.assertEqual((ce['status'],ce['error_code'],ce['full_window_verified']),('REVIEW','DH-907',False))
        self.assertEqual(ce['native_daily_retry']['status'],'PASS')
        self.assertEqual((pe['status'],pe['error_code']),('UNAVAILABLE','HTTP_401'))
        self.assertNotIn('native_daily_retry',pe)
        broker.transport.request.assert_called_once()

    @staticmethod
    def _daily_sample(item,frame):
        if item.get('kind') == 'option':
            raise DataError('private detail',code='DH-907' if item['side']=='CE' else 'HTTP_401')
        return frame
