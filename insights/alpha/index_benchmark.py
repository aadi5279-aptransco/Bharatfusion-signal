"""Dated Nifty 50 price-index reference from the official NSE daily index archive."""
import csv
import io
from datetime import datetime

from insights.alpha.nse_evidence import ARCHIVE, SourceError, number, source_result


def index_url(day):
    return f'{ARCHIVE}/indices/ind_close_all_{day:%d%m%Y}.csv'


def nifty_row(raw, day):
    fields = {'Index Name', 'Index Date', 'Open Index Value', 'High Index Value',
              'Low Index Value', 'Closing Index Value'}
    try:
        reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
        if not fields.issubset(reader.fieldnames or ()) or len(reader.fieldnames)!=len(set(reader.fieldnames)):
            raise SourceError('The NSE index file has incomplete or duplicate column names.')
        matches = [r for r in reader if (r['Index Name'] or '').strip().upper()=='NIFTY 50']
    except (UnicodeError, csv.Error) as exc:
        raise SourceError('The NSE index file could not be decoded.') from exc
    if len(matches)!=1:
        raise SourceError('Expected exactly one Nifty 50 price-index record.')
    row=matches[0]
    try:
        reported = datetime.strptime(row['Index Date'].strip(),'%d-%m-%Y').date()
    except (AttributeError, ValueError):
        raise SourceError('The Nifty 50 file has an unreadable index date.') from None
    if reported!=day:
        raise SourceError('The Nifty 50 record is for a different date.')
    opening, high, low, close = (number(row[k]) for k in ('Open Index Value','High Index Value',
                                                           'Low Index Value','Closing Index Value'))
    if not 0 < low <= min(opening,close) <= max(opening,close) <= high:
        raise SourceError('The Nifty 50 OHLC values disagree.')
    return dict(status='VERIFIED',date=day.isoformat(),open=opening,close=close)


def nifty_reference(first, last, fetch):
    records = {day:source_result(index_url(day),lambda raw: nifty_row(raw,day),fetch)
               for day in dict.fromkeys((first,last))}
    evidence = list(records.values())
    if any(r['status']!='VERIFIED' for r in evidence):
        return dict(status='UNAVAILABLE',sources=evidence,return_pct=None)
    return dict(status='PRICE_INDEX',sources=evidence,return_pct=100*(records[last]['close']/records[first]['open']-1))
