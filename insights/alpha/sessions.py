"""Dated NSE cash continuous-session bounds, separate from broker RMS cutoffs.

The snapshot schema does not retain a dated exchange CAS identifier. During
the split-session regime we therefore return bounds, never infer eligibility
from missing bars, a company name, or today's derivatives membership.
"""
from datetime import date

CAS_START = date(2026, 8, 3)
CAS_REVISION = date(2026, 12, 7)
CAS_SOURCE = 'https://nsearchives.nseindia.com/web/mediaattachment/2026-10/FAQs_on_Closing_Auction_Session_CAS_in_the_CM_and_changes_in_FO_Segment_ver3_20261023220345.pdf'
REVISION_SOURCE = 'https://www.sebi.gov.in/sebi_data/attachdocs/oct-2026/1792079571420.pdf'
FO_REVISION_SOURCE = 'https://nsearchives.nseindia.com/content/circulars/FAOP77356.pdf'

def cash_session_bounds(instrument, day):
    """Return earliest/latest continuous close in IST minutes for regular days.

    These are coverage bounds only, not certification of holidays, suspension,
    eligibility, special sessions, tradeability or broker square-off policy.
    Other segments retain the legacy provisional grid; this patch is cash-only.
    """
    if instrument.get('segment') == 'NSE_EQ' and instrument.get('instrument') == 'EQUITY':
        if CAS_START <= day < CAS_REVISION:
            return 915, 930, 'CAS_ELIGIBILITY_UNVERIFIED', CAS_SOURCE
        if day >= CAS_REVISION:
            return 930, 930, 'REGULAR_CASH_GRID', REVISION_SOURCE
        return 930, 930, 'REGULAR_CASH_GRID', CAS_SOURCE
    return 930, 930, 'PROVISIONAL_GRID', None

def regular_session_bounds(instrument, day):
    """Continuous trading only. The index exception applies to the expiring contract."""
    kind = instrument.get('instrument')
    if instrument.get('segment') == 'IDX_I' and kind == 'INDEX':
        return 930, 930, 'SPOT_INDEX_REFERENCE', None
    if instrument.get('segment') != 'NSE_FNO' or kind not in ('FUTIDX','OPTIDX','FUTSTK','OPTSTK'):
        return cash_session_bounds(instrument, day)
    if day < CAS_START:
        return 930, 930, 'REGULAR_FO_GRID', CAS_SOURCE
    if day < CAS_REVISION:
        return 940, 940, 'REGULAR_FO_GRID', CAS_SOURCE
    if kind in ('FUTIDX','OPTIDX'):
        try:
            expiry = date.fromisoformat(str(instrument.get('expiry')))
        except ValueError:
            return 930, 945, 'INDEX_CONTRACT_EXPIRY_UNVERIFIED', FO_REVISION_SOURCE
        if expiry == day:
            return 930, 930, 'EXPIRING_INDEX_CONTRACT', FO_REVISION_SOURCE
    return 945, 945, 'REGULAR_FO_GRID', FO_REVISION_SOURCE

def daily_close_minute(segment, day):
    """Conservative cutoff for daily data, including the NSE closing auction."""
    if segment in ('NSE_EQ','NSE_FNO') and day >= CAS_REVISION:
        return 945
    return 940
