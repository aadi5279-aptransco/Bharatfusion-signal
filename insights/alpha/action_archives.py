"""Independent NSE book-closure report for dates when the corporate filings API is unavailable."""
import csv
from datetime import date, datetime, timedelta
from hashlib import sha256
import io
import json
from zipfile import BadZipFile, ZipFile
from insights.alpha.nse_evidence import (MissingArchive, SourceError, actions_result, actions_url, archive_rows,
                                         archive_url, download, source_result)


def bundle_url(day, short=True):
    stamp=day.strftime('%d%m%y' if short else '%d%m%Y')
    return 'https://nsearchives.nseindia.com/archives/equities/bhavcopy/pr/PR'+stamp+'.zip'


def exdate(value):
    for fmt in ('%d-%b-%Y','%d-%b-%y','%d-%m-%Y','%d/%m/%Y'):
        try:
            return datetime.strptime(value.strip(),fmt).date()
        except ValueError:
            continue
    raise SourceError('The book-closure report contains an unreadable ex-date.')


def entries(raw,file_day,ticker,day):
    names={'bc'+file_day.strftime(fmt)+'.csv' for fmt in ('%d%m%y','%d%m%Y')}
    try:
        with ZipFile(io.BytesIO(raw)) as z:
            files=[f for f in z.infolist() if f.filename.lower() in names]
            if len(files)!=1 or not 0<files[0].file_size<8_000_000:
                raise SourceError('The dated book-closure file is absent or ambiguous.')
            text=z.read(files[0]).decode('utf-8-sig')
        reader=csv.DictReader(io.StringIO(text))
        headers=[k.strip().upper() for k in reader.fieldnames or ()]
        if not {'SYMBOL','SERIES','EX_DT','PURPOSE'}<=set(headers) or len(set(headers))!=len(headers):
            raise SourceError('Unexpected book-closure fields: '+', '.join(headers)[:140])
        reader.fieldnames=headers
        events=set()
        count=0
        for row in reader:
            count+=1
            if (row['SYMBOL'].strip(),row['SERIES'].strip())!=(ticker,'EQ'):
                continue
            if not row['EX_DT'].strip() or row['EX_DT'].strip() in ('-','0'):
                raise SourceError('The matched security has an undated action.')
            if exdate(row['EX_DT'])==day:
                purpose=row['PURPOSE'].strip()
                if not purpose:
                    raise SourceError('The exchange action has no description.')
                events.add(purpose)
        if count==0:
            raise SourceError('The dated book-closure report is empty.')
        return events
    except (BadZipFile,UnicodeError,csv.Error,AttributeError,KeyError,OSError) as exc:
        raise SourceError('The book-closure archive is invalid.') from exc


def action_evidence(first,ticker,isin,fetch=download,*,end=None):
    last=end or first
    official=source_result(actions_url(first,ticker,end=end),lambda b:actions_result(b,first,ticker,isin,end=end),fetch)
    if official['status']!='UNAVAILABLE' or '403' not in official.get('reason',''):
        return official
    if (last-first).days>31:
        return official
    records=[]
    events=set()
    try:
        for offset in range((last-first).days+1):
            d=first+timedelta(days=offset)
            # Match the ticker, EQ series and ISIN independently for each trading date.
            try:
                cash=fetch(archive_url('CM',d))
            except MissingArchive:
                from insights.alpha.calendar import published_holiday
                if d.weekday()>=5 or published_holiday({'segment':'NSE_EQ'},d):
                    continue
                raise
            rows=[r for r in archive_rows(cash,'CM',d,{'ISIN','SctySrs'}) if (r['TckrSymb'],r['SctySrs'])==(ticker,'EQ')]
            if len(rows)!=1 or rows[0]['ISIN']!=isin:
                raise SourceError('ISIN could not be matched to the dated NSE EQ report.')
            url=bundle_url(d)
            try:
                raw=fetch(url)
            except MissingArchive:
                url=bundle_url(d,False)
                raw=fetch(url)
            found=entries(raw,d,ticker,d)
            events.update((d.isoformat(),description) for description in found)
            records.append(dict(date=d.isoformat(),url=url,sha256=sha256(raw).hexdigest(),identity_sha256=sha256(cash).hexdigest()))
        if not records:
            raise SourceError('No dated trading file covers the requested period.')
    except SourceError as exc:
        return dict(official,reason=official['reason']+'; NSE book-closure archive: '+str(exc))
    return dict(status='EX_DATE_REVIEW' if events else 'NO_RECORD_RETURNED',
                events=[dict(ex_date=d,purpose=p) for d,p in sorted(events)],source='NSE dated book-closure and cash reports',
                url=records[0]['url'],sha256=sha256(json.dumps(records,sort_keys=True).encode()).hexdigest(),sources=records)

