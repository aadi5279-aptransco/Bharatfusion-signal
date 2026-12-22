"""Dated, content-addressed cash schedules for periods outside the bundled review."""
from contextlib import closing
from dataclasses import fields
from datetime import date
import json
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit

from insights.alpha.cash_costs import TARIFF
from insights.alpha.research import Fees
from insights.alpha.workbench import digest
from insights.config import ROOT


def path():
    return ROOT/'research'/'dated_tariffs.sqlite'


def read_record(day, database=None):
    dbpath=Path(database or path())
    if not dbpath.is_file():
        return None
    with closing(sqlite3.connect(dbpath.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        rec=db.execute('SELECT id,body FROM tariffs WHERE first<=? AND last>=?',(day.isoformat(),day.isoformat())).fetchone()
    if rec:
        record=json.loads(rec[1])
        if digest(record)!=rec[0]:
            raise ValueError('The dated tariff receipt failed its integrity check.')
        return rec[0],record
    return None


def dated(day, delivery=False):
    if TARIFF.valid_from<=day<=TARIFF.valid_until:
        if delivery:
            from insights.alpha.benchmark_strategies import DELIVERY
            return DELIVERY
        return TARIFF
    found=read_record(day)
    if not found and day>TARIFF.valid_until:
        # No newer schedule has been reviewed. The bundled one (to 1 Dec 2026) is carried forward, and every result that
        # uses it says so in its fee version: brokerage and statutory charges rarely change month to month, while a hard
        # stop here left every Track Record outcome since 2 Dec 2026 unsettled (found live on 21 Dec 2026). Registering a
        # reviewed schedule for the period (register below) replaces it.
        from dataclasses import replace
        if delivery:
            from insights.alpha.benchmark_strategies import DELIVERY
            base=DELIVERY
        else:
            base=TARIFF
        return replace(base,version=base.version+'+carried-forward',valid_until=max(day,base.valid_until))
    if not found:
        raise ValueError('A reviewed Dhan NSE EQ tariff is required for '+day.isoformat()+'.')
    key,r=found
    kind='delivery' if delivery else 'intraday'
    return Fees(version=key+'/'+kind,source=r['sources'][0]['url'],valid_from=date.fromisoformat(r['first']),
                valid_until=date.fromisoformat(r['last']),**r[kind])


def register(record, database=None):
    if not isinstance(record,dict) or set(record)!={'first','last','sources','intraday','delivery'}:
        raise ValueError('Provide a dated schedule with both cash products and source document hashes.')
    a,b=(date.fromisoformat(record[k]) for k in ('first','last'))
    if a>b or (a<=TARIFF.valid_until and TARIFF.valid_from<=b):
        raise ValueError('Use a distinct effective period outside the bundled tariff.')
    if not isinstance(record['sources'],list) or not record['sources']:
        raise ValueError('Provide dated source references.')
    for ref in record['sources']:
        if not isinstance(ref,dict) or set(ref)!={'url','sha256'}:
            raise ValueError('Each source needs an HTTPS URL and its SHA-256.')
        url=urlsplit(ref['url'])
        if url.scheme!='https' or not url.hostname or len(ref['sha256'])!=64 or any(c not in '0123456789abcdef' for c in ref['sha256']):
            raise ValueError('Invalid tariff source or content hash.')
    for kind in ('intraday','delivery'):
        if set(record[kind])!={f.name for f in fields(Fees)}-{'version','source','valid_from','valid_until'}:
            raise ValueError('Include every charge for '+kind+'.')
        Fees('review',record['sources'][0]['url'],a,b,**record[kind])
    key=digest(record)
    dbpath=Path(database or path())
    dbpath.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(dbpath,timeout=10)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS tariffs(id TEXT PRIMARY KEY,first TEXT,last TEXT,body TEXT)')
        other=db.execute('SELECT id FROM tariffs WHERE first<=? AND last>=?',(b.isoformat(),a.isoformat())).fetchone()
        if other and other[0]!=key:
            raise ValueError('Another saved schedule already covers these dates.')
        db.execute('INSERT OR IGNORE INTO tariffs VALUES (?,?,?,?)',(key,a.isoformat(),b.isoformat(),json.dumps(record)))
    return key
