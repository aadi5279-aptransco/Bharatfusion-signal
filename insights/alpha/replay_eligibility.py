"""Pre-session NSE EQ identity, lot, tick, opening range and regulatory indicators."""
import csv
import hashlib
import io
import re
from datetime import timedelta
from decimal import Decimal

from insights.alpha.calendar import published_holiday
from insights.alpha.nse_evidence import MissingArchive, SourceError, archive_url, master_rows, master_url, source_result

META = {'ScripCode', 'Symbol', 'Nse Exclusive', 'Status', 'Series'}
REQUIRED_FLAGS = {'GSM', 'Long_Term_Additional_Surveillance_Measure (Long Term ASM)',
                  'Short_Term_Additional_Surveillance_Measure (Short Term ASM)', 'ESM',
                  'Under BZ/SZ Series', 'Default', 'Insolvency_Resolution_Process(IRP)'}


def surveillance_url(day):
    return 'https://nsearchives.nseindia.in/content/cm/REG1_IND'+day.strftime('%d%m%y')+'.csv'


def surveillance_result(raw, ticker):
    try:
        reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
        fields = reader.fieldnames or []
        if len(fields)!=len(set(fields)) or not META.union(REQUIRED_FLAGS).issubset(fields):
            raise SourceError('The dated regulatory file is missing mandatory fields or has duplicate headers.')
        matches = [r for r in reader if (r['Symbol'],r['Series'])==(ticker,'EQ')]
    except (UnicodeError, csv.Error) as exc:
        raise SourceError('The dated regulatory file could not be decoded.') from exc
    if len(matches)!=1:
        raise SourceError('Expected one matching EQ ticker in the full dated regulatory file.')
    row = matches[0]
    if None in row or None in row.values():
        raise SourceError('The matched regulatory row has a different width from its header.')
    flags = {k:v for k,v in row.items() if k not in META and
             not (re.fullmatch(r'Filler\d+',k,flags=re.I) and not v.strip()) and v.strip()!='100'}
    return dict(status='SURVEILLANCE_CLEAR' if row['Status']=='A' and not flags else 'RESTRICTED_OR_UNKNOWN',
                trading_status=row['Status'], flagged=flags)


def master_rules(raw, identity, security_id):
    fields = {'BidIntrvl','NewBrdLotQty','PricRg','PrtdToTrad','SctyStsNrmlMkt','ElgbltyNrmlMkt'}
    matches = master_rows(raw, security_id, fields)
    if len(matches)!=1 or (matches[0]['TckrSymb'], matches[0]['ISIN'])!=(identity['ticker'],identity['isin']):
        raise SourceError('The prior security master does not uniquely identify this EQ security.')
    row = matches[0]
    if (row['DelFlg'], row['PrtdToTrad'], row['ElgbltyNrmlMkt']) != ('N','0','1') or row['SctyStsNrmlMkt'] not in {'1','2','5','6'}:
        raise SourceError('The prior master does not identify an active, NSE-listed normal-market security.')
    interval, quantity = row['BidIntrvl'], row['NewBrdLotQty']
    price_range = re.fullmatch(r'(\d{1,9}(?:\.\d{1,2})?)-(\d{1,9}(?:\.\d{1,2})?)', row['PricRg'] or '')
    if not (re.fullmatch(r'[1-9]\d{0,5}',interval or '') and re.fullmatch(r'[1-9]\d{0,6}',quantity or '') and price_range):
        raise SourceError('The dated master has an unknown tick, board lot or operating range.')
    tick = Decimal(interval)/100  # BidIntrvl is in paise, PricRg in rupees.
    lower, upper = map(Decimal,price_range.groups())
    if not 0 < lower < upper or lower % tick or upper % tick:
        raise SourceError('The dated operating range is inconsistent with its tick.')
    return dict(status='NORMAL_MARKET', tick=float(tick), lot=int(quantity), lower=float(lower), upper=float(upper))


def previous_notice(day, fetch):
    """On non-regular dates confirm absence of a cash session before stepping back."""
    for offset in range(1,9):
        prior = day-timedelta(days=offset)
        url = surveillance_url(prior)
        try:
            return prior, url, fetch(url)
        except MissingArchive:
            if prior.weekday()<5 and not published_holiday({'segment':'NSE_EQ'},prior):
                raise SourceError('The preceding regular session has no dated surveillance file.') from None
            try:
                fetch(archive_url('CM',prior))
            except MissingArchive:
                continue
            raise SourceError('A special-session cash file exists without a matching regulatory file.') from None
    raise SourceError('The previous exchange session could not be established.')


def eligibility(day, cash, security_id, fetch):
    try:
        prior, url, raw = previous_notice(day, fetch)
    except SourceError as exc:
        return dict(issues=[str(exc)])
    notice = {'url':url, 'sha256':hashlib.sha256(raw).hexdigest()}
    try:
        notice.update(surveillance_result(raw,cash['ticker']))
    except SourceError as exc:
        notice.update(status='UNAVAILABLE',reason=str(exc))
    master = source_result(master_url(prior), lambda data: master_rules(data,cash,security_id), fetch)
    issues = []
    if master['status']!='NORMAL_MARKET':
        issues.append(master.get('reason','Normal-market status could not be verified.'))
    if notice['status']!='SURVEILLANCE_CLEAR':
        flags = ', '.join(notice.get('flagged', {}))
        issues.append(notice.get('reason') or ('NSE caution or trading restriction. '+(flags or 'Status '+notice['trading_status'])))
    return dict(session_date=str(day), source_date=str(prior), master=master, surveillance=notice, issues=issues)
