"""Dated public NSE records for retrospective research checks."""
import csv
import gzip
import hashlib
import io
import json
import math
import re
import zlib
from datetime import date, datetime
from fractions import Fraction
from http.client import HTTPException
from urllib.error import URLError
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZipFile


ARCHIVE = 'https://nsearchives.nseindia.com/content'
ACTIONS = 'https://www.nseindia.in/api/corporates-corporateActions'
PUBLIC_HOSTS = {'nsearchives.nseindia.com', 'nsearchives.nseindia.in', 'archives.nseindia.com',
                'www.nseindia.com', 'www.nseindia.in'}
MAX_ARCHIVE = 12 * 1024 * 1024
MAX_CSV = 80 * 1024 * 1024
SCOPE = {'TradDt', 'Src', 'Sgmt', 'FinInstrmTp', 'FinInstrmId', 'TckrSymb'}


class SourceError(ValueError):
    """Safe reason for a failed public-source check."""


class MissingArchive(SourceError):
    """An explicit exchange HTTP 404 for a particular dated file."""


class PublicRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != 'https' or target.hostname not in PUBLIC_HOSTS:
            raise SourceError('The exchange redirected outside its public sites.')
        source_path = urlsplit(req.full_url).path
        if source_path.endswith(('.zip', '.gz', '.csv')) and source_path != target.path:
            raise SourceError('The dated archive redirected to a different filename.')
        if source_path == urlsplit(ACTIONS).path:
            if target.path != source_path or sorted(parse_qsl(target.query)) != sorted(parse_qsl(urlsplit(req.full_url).query)):
                raise SourceError('The exchange redirect changed the scope of the corporate-action query.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url):
    limit = MAX_ARCHIVE if url.endswith(('.zip', '.gz')) else 1024 * 1024
    request = Request(url, headers={'User-Agent': 'BharatSignal/1.0 (historical research)',
                                    'Accept': 'application/zip, application/json, */*'})
    try:
        with build_opener(PublicRedirect()).open(request, timeout=8) as response:
            raw = response.read(limit + 1)
    except (OSError, HTTPException, URLError) as exc:
        code = getattr(exc, 'code', None)
        if code == 404:
            raise MissingArchive('NSE returned HTTP 404') from None
        raise SourceError('NSE returned HTTP ' + str(code) if code else 'NSE could not be reached.') from None
    if not raw or len(raw) > limit:
        raise SourceError('The exchange response was empty or exceeded the size limit.')
    return raw


def archive_url(segment, day):
    return f'{ARCHIVE}/{segment.lower()}/BhavCopy_NSE_{segment}_0_0_0_{day:%Y%m%d}_F_0000.csv.zip'


def archive_rows(raw, segment, day, columns):
    name = archive_url(segment, day).rsplit('/', 1)[1][:-4]
    try:
        with ZipFile(io.BytesIO(raw)) as archive:
            members = archive.infolist()
            if len(members) != 1 or members[0].filename != name or members[0].file_size > MAX_CSV:
                raise SourceError('The dated archive member or size differs from the expected final file.')
            with archive.open(members[0]) as binary, io.TextIOWrapper(binary, encoding='utf-8-sig', newline='') as stream:
                reader = csv.DictReader(stream)
                if not SCOPE.union(columns).issubset(reader.fieldnames or ()):
                    raise SourceError('The NSE file is missing required columns.')
                count = 0
                for row in reader:
                    if (row['TradDt'], row['Src'], row['Sgmt']) != (day.isoformat(), 'NSE', segment):
                        raise SourceError('The file contains a different date, exchange or segment.')
                    count += 1
                    yield row
                if not count:
                    raise SourceError('The NSE file contains no dated records.')
    except (BadZipFile, UnicodeError, csv.Error, EOFError, OSError, RuntimeError, zlib.error) as exc:
        raise SourceError('The exchange file could not be decoded.') from exc


def number(value):
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise SourceError('The exchange row has an invalid number.') from None
    if not math.isfinite(n):
        raise SourceError('The exchange row has a non-finite number.')
    return n


def company_name(value):
    return re.sub(r'\bLIMITED\b', 'LTD', ' '.join(re.findall(r'[A-Z0-9]+', str(value).upper())))


def cash_result(raw, day, item, bars):
    fields = {'ISIN', 'SctySrs', 'FinInstrmNm', 'HghPric', 'LwPric', 'TtlTradgVol'}
    candidates = [r for r in archive_rows(raw, 'CM', day, fields)
                  if r['FinInstrmId'] == item['id'] and r['FinInstrmTp'] == 'STK' and r['SctySrs'] == 'EQ']
    if len(candidates) != 1:
        return {'status': 'IDENTITY_UNVERIFIED', 'reason': 'Expected one EQ stock row with the saved security ID.'}
    row = candidates[0]
    ticker, isin = row['TckrSymb'], row['ISIN']
    if not re.fullmatch(r'[A-Z0-9&._-]{1,32}', ticker or '') or not re.fullmatch(r'IN[A-Z0-9]{9}[0-9]', isin or ''):
        raise SourceError('The cash row has an invalid ticker or ISIN.')
    if ((item.get('isin') and isin != item['isin']) or
            (item.get('ticker') and ticker != item['ticker'])):
        return {'status': 'IDENTITY_CONFLICT', 'reason': 'The saved ISIN or ticker differs from the dated EQ record.'}
    if item.get('isin'):
        matched = 'Security ID, EQ series and saved ISIN'
    elif item.get('ticker') or item['symbol'].strip().upper() == ticker:
        matched = 'Security ID, EQ series and ticker'
    elif company_name(item['symbol']) and company_name(item['symbol']) == company_name(row['FinInstrmNm']):
        matched = 'Security ID, EQ series and company name'
    else:
        return {'status': 'IDENTITY_UNVERIFIED', 'reason': 'The security ID matches but the saved name could not be corroborated.'}
    low, high, volume = (number(row[k]) for k in ('LwPric', 'HghPric', 'TtlTradgVol'))
    if not 0 < low <= high or volume <= 0 or not volume.is_integer():
        raise SourceError('The dated cash row has no usable traded range or total volume.')
    cash = dict(identity_match=matched, ticker=ticker, isin=isin, series='EQ',
                daily_low=low, daily_high=high, daily_volume=int(volume))
    return compare_cash_bounds(cash, bars)


def compare_cash_bounds(cash, bars):
    issues = []
    if bars['low'] < cash['daily_low'] or bars['high'] > cash['daily_high']:
        issues.append('Saved prices extend outside the exchange daily low or high.')
    if bars['volume'] > cash['daily_volume']:
        issues.append('Saved intraday volume exceeds the exchange whole-day volume.')
    return dict(cash, status='BOUNDS_CONFLICT' if issues else 'BOUNDS_AGREE', issues=issues)


def master_url(day):
    return f'{ARCHIVE}/cm/NSE_CM_security_{day:%d%m%Y}.csv.gz'


def master_rows(raw, security_id, required):
    fields = {'FinInstrmId', 'TckrSymb', 'SctySrs', 'ISIN', 'DelFlg'} | required
    matches = []

    def lines(stream):
        size = 0
        while line := stream.readline(131073):
            size += len(line)
            if len(line) > 131072 or size > MAX_CSV:
                raise SourceError('The security master exceeds the size limit.')
            yield line.decode('utf-8-sig')

    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
            reader = csv.DictReader(lines(stream))
            if not fields.issubset(reader.fieldnames or ()):
                raise SourceError('The dated security master is missing required market or identity fields.')
            for r in reader:
                if (r['FinInstrmId'], r['SctySrs']) == (security_id, 'EQ'):
                    matches.append(r)
    except (OSError, EOFError, UnicodeError, csv.Error, zlib.error) as exc:
        raise SourceError('The dated NSE security master could not be decoded.') from exc
    return matches


def master_result(raw, cash, security_id):
    # NSE/CMTR/73845 Annexure A. Different series can have different CAS flags.
    matches = master_rows(raw, security_id, {'ElgbltyClsgAuctnSsn'})
    if len(matches) != 1:
        return dict(status='IDENTITY_UNVERIFIED', reason='Expected one matching security ID in the EQ series of the dated master.')
    row = matches[0]
    if (row['TckrSymb'], row['ISIN']) != (cash['ticker'], cash['isin']):
        return dict(status='IDENTITY_CONFLICT', reason='The dated master and cash bhavcopy identify different securities.')
    if row['DelFlg'] != 'N' or row['ElgbltyClsgAuctnSsn'] not in ('0', '1'):
        raise SourceError('The cash master entry is deleted or has an unknown CAS flag.')
    eligible = row['ElgbltyClsgAuctnSsn'] == '1'
    return dict(status='CAS_ELIGIBLE' if eligible else 'CAS_INELIGIBLE', eligible=eligible,
                field='ElgbltyClsgAuctnSsn', value=row['ElgbltyClsgAuctnSsn'])


DERIVATIVE_TYPES={'FUTIDX':'IDF','FUTSTK':'STF','OPTIDX':'IDO','OPTSTK':'STO'}


def contract_row(raw,day,item):
    required={'XpryDt','FininstrmActlXpryDt','NewBrdLotQty','HghPric','LwPric','TtlTradgVol','OptnTp','StrkPric','OpnIntrst'}
    rows=[r for r in archive_rows(raw,'FO',day,required) if r['FinInstrmId']==item['id']]
    if len(rows)!=1:
        raise SourceError('The exchange contract token has no unique dated record.')
    r=rows[0]
    if (r['FinInstrmTp']!=DERIVATIVE_TYPES[item['instrument']] or r['TckrSymb']!=item.get('ticker')
            or item['expiry']!=(r['FininstrmActlXpryDt'] or r['XpryDt'])):
        raise SourceError('The contract token, underlying ticker, type or actual expiry differs.')
    if item['instrument'].startswith('OPT') and (r['OptnTp']!=item['side'] or number(r['StrkPric'])!=float(item['strike'])):
        raise SourceError('The dated strike or option side differs.')
    lot=number(r['NewBrdLotQty'])
    low,high,vol=(number(r[k]) for k in ('LwPric','HghPric','TtlTradgVol'))
    if not (lot.is_integer() and lot>0 and 0<low<=high and vol>0):
        raise SourceError('A traded contract, a positive board lot and a dated price range are required.')
    return dict(status='MATCHED',lot=int(lot),low=low,high=high,closing_oi=number(r['OpnIntrst']) if r['OpnIntrst'] else None)


def futures_result(raw, day, ticker):
    matches = set()
    for row in archive_rows(raw, 'FO', day, {'XpryDt', 'FininstrmActlXpryDt', 'TtlTradgVol'}):
        if row['FinInstrmTp'] != 'STF' or row['TckrSymb'] != ticker:
            continue
        try:
            expiry = date.fromisoformat(row['FininstrmActlXpryDt'] or row['XpryDt'])
        except (ValueError, TypeError):
            raise SourceError('The stock future has an unreadable expiry.') from None
        if expiry >= day and number(row['TtlTradgVol']) > 0:
            matches.add(expiry.isoformat())
    return dict(status='TRADED_STOCK_FUTURE' if matches else 'NO_TRADED_FUTURE_FOUND', expiries=sorted(matches))


def share_factor(purpose):
    """New shares per old share. Only an entire, unambiguous description qualifies."""
    bonus = re.fullmatch(r'bonus(?:\s+issue)?\s*[-:]?\s*(\d{1,7})\s*:\s*(\d{1,7})', purpose.strip(), re.I)
    if bonus:
        extra, held = map(int, bonus.groups())
        if extra and held:
            return Fraction(held + extra, held)
        return None
    amount = r'(?:rs\.?|re\.?|inr|₹)\s*(\d{1,7}(?:\.\d{1,4})?)(?:\s*/-)?(?:\s+per\s+(?:equity\s+)?share)?'
    split = re.fullmatch(r'(?:face\s+value\s+split(?:\s*\(sub[- ]division\))?|stock\s+split)'
                         r'\s*[-:]?\s*from\s+' + amount + r'\s+to\s+' + amount, purpose.strip(), re.I)
    if split:
        old, new = map(Fraction, split.groups())
        if old > new > 0:
            return old / new
    return None


def actions_url(day, ticker, *, end=None):
    return ACTIONS + '?' + urlencode(dict(index='equities', symbol=ticker,
        from_date=day.strftime('%d-%m-%Y'), to_date=(end or day).strftime('%d-%m-%Y')))


def actions_result(raw, day, ticker, isin, *, end=None):
    try:
        rows = json.loads(raw)
    except (ValueError, UnicodeError):
        raise SourceError('The corporate-actions endpoint returned an unreadable response.') from None
    if not isinstance(rows, list) or len(rows) > 1000:
        raise SourceError('The corporate-actions response has an unexpected format.')
    events = []
    for row in rows:
        if not isinstance(row, dict) or (row.get('symbol'), row.get('series'), row.get('isin')) != (ticker, 'EQ', isin):
            raise SourceError('The corporate-actions response could not be matched to the dated EQ identity.')
        try:
            ex_date = datetime.strptime(row['exDate'], '%d-%b-%Y').date()
        except (KeyError, TypeError, ValueError):
            raise SourceError('An action has an unreadable ex-date.') from None
        purpose = row.get('subject')
        if not day <= ex_date <= (end or day) or not isinstance(purpose, str) or not purpose.strip():
            raise SourceError('An action is outside the requested date or has no description.')
        if len(purpose) > 500:
            raise SourceError('The action description exceeds the supported length.')
        events.append({'ex_date': ex_date.isoformat(), 'purpose': purpose.strip()})
    return dict(status='EX_DATE_REVIEW' if events else 'NO_RECORD_RETURNED', events=events)


def source_result(url, parse, fetch):
    evidence = {'url': url}
    try:
        raw = fetch(url)
        evidence['sha256'] = hashlib.sha256(raw).hexdigest()
        evidence.update(parse(raw))
    except SourceError as exc:
        evidence.update(status='UNAVAILABLE', reason=str(exc))
    return evidence
