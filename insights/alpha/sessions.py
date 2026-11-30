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
