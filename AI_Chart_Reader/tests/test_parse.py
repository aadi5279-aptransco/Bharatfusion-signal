"""Reading instrument, timeframe, legend and price scale out of chart-page text. Unknown stays DATA INSUFFICIENT."""
import unittest

from engine.parse import (INSUFFICIENT, analyse_meta, broker_for, parse_address, parse_instrument, parse_legend,
                          parse_timeframe, parse_title, price_scale)


class TimeframeTests(unittest.TestCase):
    def code(self, text, **kw):
        tf = parse_timeframe(text, **kw)
        return tf and tf['code']

    def test_tradingview_and_broker_spellings(self):
        cases = {'5': '5m', '1': '1m', '60': '1h', '240': '4h', '5m': '5m', '1h': '1h', '4H': '4h', 'D': '1D', '1D': '1D',
                 'W': '1W', '1W': '1W', '1M': '1Mo', 'M': '1Mo', '3M': '3Mo', '1m': '1m', '5minute': '5m',
                 '15 Min': '15m', '1 Hour': '1h', '2 hours': '2h', 'Daily': '1D', 'Weekly': '1W', 'Monthly': '1Mo',
                 '1 Mo': '1Mo', '30S': '30s'}
        for text, want in cases.items():
            self.assertEqual(self.code(text), want, text)

    def test_capital_m_is_month_and_small_m_is_minute(self):
        self.assertEqual(parse_timeframe('1M')['label'], '1 month')
        self.assertEqual(parse_timeframe('1m')['label'], '1 minute')

    def test_roles_follow_the_spec(self):
        self.assertEqual(parse_timeframe('1h')['role'], 'higher timeframe')
        self.assertEqual(parse_timeframe('30')['role'], 'execution timeframe')

    def test_not_a_timeframe(self):
        for text in ('', 'Jan', 'abc', 'NIFTY', '0', '12345', None):
            self.assertIsNone(parse_timeframe(text), text)
        self.assertIsNone(parse_timeframe('15', bare_number_is_minutes=False))


class InstrumentTests(unittest.TestCase):
    def read(self, text, source='symbol box', **kw):
        return parse_instrument(text, source, **kw)

    def test_indices_by_every_name(self):
        for text, code in (('NIFTY 50', 'NIFTY'), ('Nifty 50 Index', 'NIFTY'), ('NSE:NIFTY', 'NIFTY'),
                           ('NIFTY BANK', 'BANKNIFTY'), ('BANKNIFTY', 'BANKNIFTY'), ('Bank Nifty', 'BANKNIFTY'),
                           ('NIFTY FIN SERVICE', 'FINNIFTY'), ('FINNIFTY', 'FINNIFTY'),
                           ('NIFTY MID SELECT', 'MIDCPNIFTY'), ('MIDCPNIFTY', 'MIDCPNIFTY'), ('BSE:SENSEX', 'SENSEX')):
            got = self.read(text)
            self.assertEqual((got['kind'], got['symbol']), ('index', code), text)

    def test_monthly_and_weekly_option_symbols(self):
        got = self.read('NIFTY26JAN24000CE')
        self.assertEqual((got['kind'], got['underlying'], got['strike'], got['right'], got['exchange'], got['expiry']),
                         ('option', 'NIFTY', 24000.0, 'CE', 'NFO', 'JAN 2026'))
        got = self.read('NIFTY2612324000PE')
        self.assertEqual((got['strike'], got['right'], got['expiry'], got['expiry_cycle']), (24000.0, 'PE', '2026-01-23', 'weekly'))
        got = self.read('BANKNIFTY26D3052000CE')
        self.assertEqual((got['underlying'], got['expiry']), ('BANKNIFTY', '2026-12-30'))
        self.assertEqual(self.read('SENSEX26JAN80000CE')['exchange'], 'BFO')
        self.assertEqual(self.read('NIFTY26JAN24012.5CE')['display'], 'NIFTY 24012.5 CE (JAN 2026)')

    def test_futures_and_commodities(self):
        got = self.read('BANKNIFTY26JANFUT')
        self.assertEqual((got['kind'], got['underlying']), ('future', 'BANKNIFTY'))
        got = self.read('CRUDEOIL26JANFUT')
        self.assertEqual((got['kind'], got['exchange']), ('commodity_future', 'MCX'))
        got = self.read('CRUDEOIL26JAN6000CE')
        self.assertEqual((got['kind'], got['strike'], got['exchange']), ('commodity_option', 6000.0, 'MCX'))
        got = self.read('MCX:CRUDEOIL1!')
        self.assertEqual((got['kind'], got['continuous']), ('commodity_future', True))
        for name in ('NATURALGAS', 'GOLDM', 'SILVER', 'Crude Oil'):
            self.assertEqual(self.read(name)['kind'], 'commodity', name)

    def test_spaced_broker_names(self):
        got = self.read('NIFTY 23 JAN 24000 CE')
        self.assertEqual((got['underlying'], got['strike'], got['right'], got['expiry']), ('NIFTY', 24000.0, 'CE', '23 JAN'))
        got = self.read('NIFTY 24000 CALL 23 Jan 26')
        self.assertEqual((got['strike'], got['right'], got['expiry']), (24000.0, 'CE', '23 JAN 26'))
        got = self.read('BANK NIFTY 52000 PE')
        self.assertEqual((got['underlying'], got['strike'], got['right']), ('BANKNIFTY', 52000.0, 'PE'))
        got = self.read('CRUDEOIL 19 DEC FUT')
        self.assertEqual((got['kind'], got['expiry']), ('commodity_future', '19 DEC'))
        got = self.read('NIFTY 13th JAN 23500 PE')
        self.assertEqual((got['strike'], got['expiry']), (23500.0, '13 JAN'))

    def test_shares_and_words_that_are_not_tickers(self):
        self.assertEqual(self.read('RELIANCE')['kind'], 'equity')
        self.assertEqual(self.read('M&M')['symbol'], 'M&M')
        self.assertEqual(self.read('BAJAJ-AUTO')['symbol'], 'BAJAJ-AUTO')
        for text in ('Kite', 'CHART', 'Unnamed', '', '  ', '12345'):
            self.assertIsNone(self.read(text), text)
        self.assertIsNone(self.read('RELIANCE', exchange='MCX'))     # a share name on a commodity page is not trusted

    def test_titles(self):
        self.assertEqual(parse_title('RELIANCE 1,234.50 ▲ +0.40% Unnamed')['symbol'], 'RELIANCE')
        self.assertEqual(parse_title('NIFTY 50 24,123.45 | Kite')['symbol'], 'NIFTY')
        self.assertEqual(parse_title('BANKNIFTY 52,000.10 -0.31%')['symbol'], 'BANKNIFTY')
        for title in ('Kite - Zerodha', 'Dashboard', 'Dhan', ''):
            self.assertIsNone(parse_title(title), title)

    def test_page_addresses(self):
        got, tf = parse_address('/chart/ext/tvc/NFO/NIFTY26JAN24000CE/12345', {})
        self.assertEqual((got['kind'], got['source'], tf), ('option', 'page address', None))
        got, _ = parse_address('/chart/ext/tvc/NSE/NIFTY%2050/256265', {})
        self.assertEqual(got['symbol'], 'NIFTY')
        got, tf = parse_address('/chart/', {'symbol': 'NSE:RELIANCE', 'interval': '15'})
        self.assertEqual((got['symbol'], tf['code']), ('RELIANCE', '15m'))
        got, tf = parse_address('/markets/stocks', {})
        self.assertEqual((got, tf), (None, None))

    def test_brokers(self):
        self.assertEqual(broker_for('kite.zerodha.com'), 'Zerodha Kite')
        self.assertEqual(broker_for('web.dhan.co'), 'Dhan')
        self.assertEqual(broker_for('in.tradingview.com'), 'TradingView')
        self.assertEqual(broker_for('trade.fyers.in'), 'Fyers')
        self.assertIsNone(broker_for('evil-dhan.co'))
        self.assertIsNone(broker_for('example.com'))


class LegendTests(unittest.TestCase):
    def test_tradingview_legend_with_spaces_or_glued(self):
        for line in ('Nifty 50 Index · 1M · NSE O24,123.45 H24,200.00 L24,050.10 C24,180.55 +57.10 (+0.24%)',
                     'Nifty 50 Index·1M·NSEO24,123.45H24,200.00L24,050.10C24,180.55−57.10 (−0.24%)'):
            got = parse_legend(line)
            self.assertEqual((got['name'], got['timeframe']['code'], got['exchange']), ('Nifty 50 Index', '1Mo', 'NSE'))
            self.assertEqual(got['ohlc']['close'], 24180.55)
        self.assertEqual(parse_legend(line)['ohlc']['change'], -57.1)

    def test_impossible_candle_is_dropped_not_fixed(self):
        got = parse_legend('NIFTY · 5 · NSE O100 H110 L105 C101')       # low above open: cannot be right
        self.assertIsNone(got['ohlc'])


class PriceScaleTests(unittest.TestCase):
    def labels(self, pairs, x=880):
        return [{'text': f'{v:,.2f}', 'x': x, 'y': y} for y, v in pairs]

    def test_linear_scale_from_page_text_labels(self):
        got = price_scale(self.labels([(50, 200), (150, 180), (250, 160), (350, 140)]), 900, 400)
        self.assertEqual((got['status'], got['scale'], got['basis']), ('READ', 'linear', 'calculated from page-text labels'))
        self.assertAlmostEqual(got['price_per_px'], 0.2)
        self.assertAlmostEqual(got['top_price'], 210)
        self.assertAlmostEqual(got['bottom_price'], 130)

    def test_log_scale(self):
        got = price_scale(self.labels([(0, 1000), (100, 500), (200, 250), (300, 125)]), 900, 300)
        self.assertEqual(got['scale'], 'log')

    def test_no_labels_means_ocr_later(self):
        got = price_scale([], 900, 400)
        self.assertEqual((got['status'], got['basis']), ('not in page text', 'unavailable'))
        got = price_scale(self.labels([(50, 200), (150, 180)], x=100), 900, 400)   # left side: not the price axis
        self.assertEqual(got['status'], 'not in page text')

    def test_out_of_order_labels_are_not_used(self):
        got = price_scale(self.labels([(50, 180), (150, 200), (250, 160)]), 900, 400)
        self.assertEqual(got['basis'], 'unavailable')


class WholeReadingTests(unittest.TestCase):
    def meta(self, **texts):
        return {'page': {'host': 'in.tradingview.com', 'path': '/chart/abc/', 'query': {}, 'title': 'NIFTY 24,180.55 ▲ +0.24% Unnamed'},
                'chart': {'library': 'TradingView', 'method': 'auto', 'includes_axes': True, 'confidence': 0.95,
                          'region': {'x': 40, 'y': 80, 'w': 900, 'h': 500}},
                'texts': {'symbol_text': 'NIFTY', 'interval_text': '1M',
                          'legend_line': 'Nifty 50 Index · 1M · NSE O24,123.45 H24,200.00 L24,050.10 C24,180.55', **texts}}

    def test_tradingview_page(self):
        got = analyse_meta(self.meta())
        self.assertEqual((got['instrument']['symbol'], got['instrument']['source']), ('NIFTY', 'symbol box'))
        self.assertEqual((got['timeframe']['code'], got['timeframe']['role']), ('1Mo', 'higher timeframe'))
        self.assertEqual(got['chart_key'], 'NIFTY|1Mo')
        self.assertEqual(got['broker']['name'], 'TradingView')
        self.assertEqual(got['instrument_checks'], [])
        self.assertIn('latest candle', got['legend_ohlc']['note'])
        names = {f['name']: f for f in got['fields']}
        self.assertEqual(names['Legend candle (O/H/L/C)']['value'], '24123.45 / 24200 / 24050.1 / 24180.55')   # never rounded
        self.assertEqual(names['Current price']['basis'], 'unavailable')        # never read from a legend guess
        self.assertEqual(names['Price scale']['value'], INSUFFICIENT)

    def test_pointer_over_chart_changes_what_the_legend_means(self):
        meta = self.meta()
        meta['pointer_over_chart'] = True
        self.assertIn('under the mouse pointer', analyse_meta(meta)['legend_ohlc']['note'])

    def test_disagreeing_sources_are_reported(self):
        got = analyse_meta(self.meta(legend_line='Nifty Bank Index · 1M · NSE'))
        self.assertEqual(got['instrument']['symbol'], 'NIFTY')
        self.assertEqual(got['instrument_checks'], ['chart legend shows BANKNIFTY'])
        self.assertLess(got['instrument']['confidence'], 0.9)

    def test_empty_page_is_data_insufficient(self):
        got = analyse_meta({'page': {'host': 'example.com'}})
        self.assertEqual(got['instrument'], {'status': INSUFFICIENT})
        self.assertEqual(got['timeframe'], {'status': INSUFFICIENT})
        self.assertIsNone(got['legend_ohlc'])
        values = {f['name']: f['value'] for f in got['fields']}
        self.assertEqual(values['Instrument'], INSUFFICIENT)
        self.assertEqual(values['Timeframe'], INSUFFICIENT)

    def test_company_name_without_ticker(self):
        meta = {'page': {'host': 'in.tradingview.com', 'title': 'TradingView'},
                'texts': {'legend_line': 'Reliance Industries Limited · 5 · NSE'}}
        got = analyse_meta(meta)
        self.assertEqual((got['instrument']['status'], got['instrument']['symbol']), ('NAME ONLY', None))
        self.assertEqual(got['timeframe']['code'], '5m')

    def test_garbage_input_does_not_crash(self):
        for meta in (None, [], 'x', {'page': 5, 'texts': 'x', 'chart': []}, {'texts': {'axis_labels': 'x', 'chart_texts': 7}}):
            got = analyse_meta(meta)
            self.assertEqual(got['instrument']['status'], INSUFFICIENT)


class DataDelayTests(unittest.TestCase):
    """TradingView without a real-time plan prints "15 min delayed" in the chart legend (seen live, 21 Dec 2026). The
    reading must say the chart is that far behind the market, never pass it off as live."""

    def test_badges(self):
        from engine.parse import data_delay
        for text, minutes in (('15 min delayed', 15), ('10 minutes delayed data', 10), ('Data delayed by 15 minutes', 15),
                              ('Delayed', None)):
            got = data_delay({'delay_text': text})
            self.assertEqual((got['status'], got['minutes']), ('DELAYED', minutes), text)
        for text in ('Pre-market', 'Get real-time', 'Closed', 'Nifty 50 Index', ''):
            self.assertIsNone(data_delay({'delay_text': text}), text)

    def test_in_the_whole_reading_and_the_picture_reading(self):
        meta = {'page': {'host': 'in.tradingview.com', 'path': '/chart/', 'query': {}, 'title': 'NIFTY'},
                'texts': {'symbol_text': 'NIFTY', 'interval_text': '5m', 'chart_texts': ['Nifty 50 Index', '15 min delayed']}}
        parsed = analyse_meta(meta)
        self.assertEqual(parsed['data_delay']['minutes'], 15)
        self.assertIn('15 minutes behind the market', parsed['data_delay']['note'])
        self.assertIn('Data delay', [f['name'] for f in parsed['fields']])
        self.assertIsNone(analyse_meta({'page': {'host': 'kite.zerodha.com'}, 'texts': {}})['data_delay'])
        from chartgen import random_candles, render
        from engine.vision.reader import read_picture
        data, _ = render(random_candles(80, seed=2))
        warnings = read_picture(data, parsed, meta)['warnings']
        self.assertTrue(any('15 minutes behind the market' in w for w in warnings))


if __name__ == '__main__':
    unittest.main()
