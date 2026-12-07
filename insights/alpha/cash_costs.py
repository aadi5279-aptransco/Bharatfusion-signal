"""Published-rate illustration for one ordinary NSE equity intraday round trip."""
from datetime import date
from decimal import Decimal, InvalidOperation

from insights.alpha.price_basis import research_days
from insights.alpha.research import Fees, money
from insights.alpha.session_evidence import EvidenceStore
from insights.alpha.workbench import WorkbenchStore


SOURCES = {
    'Dhan published tariff': 'https://dhan.co/pricing/',
    'NSE exchange and IPFT revision': 'https://nsearchives.nseindia.com/content/circulars/FA73061.pdf',
    'NSE STT schedule': 'https://nsearchives.nseindia.com/content/circulars/FATAX73524.pdf',
    'SEBI turnover fees and stamp duty': 'https://www.nseindia.com/static/invest/first-time-investor-sebi-turnover-fees-stt-other-levies',
}
# Common statutory window, capped at the tariff review date. Brokerage is a
# published standard-account assumption; the account's contract note is separate.
TARIFF = Fees(version='dhan-nse-cash-intraday-reviewed-2026-12-01', source=SOURCES['Dhan published tariff'],
              valid_from=date(2026, 4, 1), valid_until=date(2026, 12, 1),
              brokerage_rate=.0003, brokerage_cap=20, brokerage_flat=0,
              stt_buy=0, stt_sell=.00025, exchange=.000030699, sebi=.000001,
              stamp_buy=.00003, ipft=.000000001, gst=.18)


def parse_price(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)) or len(str(value)) > 18:
        raise ValueError('Enter a positive rupee price with up to two decimal places.')
    try:
        price = Decimal(str(value))
        if price.is_finite() and Decimal('0.01') <= price <= 10000000 and price == price.quantize(Decimal('.01')):
            return price
    except InvalidOperation:
        pass
    raise ValueError('Enter a positive rupee price with up to two decimal places.')


def estimate(report_id, day, buy, sell, quantity, *, reports=None, sessions=None):
    report = (reports or WorkbenchStore()).read(report_id)
    if not isinstance(day, str) or day not in research_days(report):
        raise ValueError('Choose an observed research session before the holdout.')
    day_date = date.fromisoformat(day)
    from insights.alpha.tariff_book import dated, read_record
    tariff=dated(day_date)
    if type(quantity) is not int or not 1 <= quantity <= 10000000:
        raise ValueError('Quantity must be a whole number from 1 to 1,00,00,000.')
    buy, sell = parse_price(buy), parse_price(sell)
    records = (sessions or EvidenceStore()).latest(report_id)
    receipt = next((r for r in records if r['session_date'] == day and r['report_id'] == report_id
                    and r['dataset_id'] == report['dataset_id']), None)
    cash = receipt['cash'] if receipt else {}
    if not (cash.get('identity_match') and cash.get('series') == 'EQ' and cash.get('isin', '').startswith('INE')):
        raise ValueError('Run Check NSE records for this date to identify an ordinary NSE EQ corporate share.')
    buy_leg = tariff.leg(buy, quantity, 1, day_date)
    sell_leg = tariff.leg(sell, quantity, -1, day_date)
    total = Decimal(str(buy_leg['total'])) + Decimal(str(sell_leg['total']))
    gross = (sell-buy) * quantity
    return dict(status='PUBLISHED_TARIFF_ESTIMATE', session_date=day, ticker=cash['ticker'],
                report_id=report_id, input_receipt=receipt['receipt_id'], tariff_version=tariff.version,
                buy_price=float(buy), sell_price=float(sell), quantity=quantity, buy=buy_leg, sell=sell_leg,
                total=money(total), gross=money(gross), after_charges=money(gross-total),
                sources=SOURCES if tariff==TARIFF else {r['sha256']:r['url'] for r in read_record(day_date)[1]['sources']},
                account_charges_verified=False, slippage_included=False, training_allowed=False)
