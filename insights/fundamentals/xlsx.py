"""A small reader of .xlsx files with the standard library: every sheet as rows of text and numbers. No formulas, no styles.

The fund houses publish their monthly portfolios this way. Old binary .xls files are not read (Unreadable)."""
from __future__ import annotations

import io
import re
import zipfile
from xml.etree import ElementTree as ET

LIMIT = 250_000_000                 # bytes of one unpacked part: a broken or hostile file must not fill the memory
_M = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
_R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'


class Unreadable(ValueError):
    pass


def _column(ref):
    n = 0
    for c in ref:
        if not c.isalpha():
            break
        n = n*26+ord(c.upper())-64
    return n-1


def _part(z, name):
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > LIMIT:
        raise Unreadable('A part of the workbook is too large')
    raw = z.read(info)
    if b'<!DOCTYPE' in raw[:2000] or b'<!ENTITY' in raw[:2000]:
        raise Unreadable('The workbook declares entities')
    return raw


def _strict(raw):
    """Workbooks saved as 'Strict Open XML' use other namespaces for the same parts."""
    return raw.replace(b'http://purl.oclc.org/ooxml/spreadsheetml/main', b'http://schemas.openxmlformats.org/spreadsheetml/2006/main') \
              .replace(b'http://purl.oclc.org/ooxml/officeDocument/relationships', b'http://schemas.openxmlformats.org/officeDocument/2006/relationships')


def sheets(raw, skip=None):
    """Yield (sheet name, rows); a row is a list with None for empty cells. `skip(name)` leaves a sheet unread."""
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except (zipfile.BadZipFile, TypeError) as exc:
        raise Unreadable('Not an .xlsx workbook') from exc
    with z:
        book, rels = _part(z, 'xl/workbook.xml'), _part(z, 'xl/_rels/workbook.xml.rels')
        if book is None or rels is None:
            raise Unreadable('Not an .xlsx workbook')
        where = {r.get('Id'): r.get('Target') for r in ET.fromstring(rels)}
        text = []
        shared = _part(z, 'xl/sharedStrings.xml')
        if shared:
            for _, el in ET.iterparse(io.BytesIO(_strict(shared))):
                if el.tag == _M+'si':
                    text.append(''.join(t.text or '' for t in el.iter(_M+'t')))
                    el.clear()
        for s in ET.fromstring(_strict(book)).iter(_M+'sheet'):
            name, target = s.get('name') or '', where.get(s.get(_R))
            if not target or (skip and skip(name)):
                continue
            path = target.lstrip('/') if target.startswith('/') else 'xl/'+re.sub(r'^\./', '', target)
            part = _part(z, path)
            if part is not None:
                yield name, _rows(_strict(part), text)


def _rows(raw, text):
    out = []
    for _, el in ET.iterparse(io.BytesIO(raw)):
        if el.tag != _M+'row':
            continue
        row = []
        for c in el:
            if c.tag != _M+'c':
                continue
            k = _column(c.get('r') or '') if c.get('r') else len(row)
            if not 0 <= k < 400:
                continue
            kind, v = c.get('t'), c.find(_M+'v')
            if kind == 'inlineStr':
                x = ''.join(t.text or '' for t in c.iter(_M+'t'))
            elif v is None or v.text is None:
                x = None
            elif kind == 's':
                i = int(v.text)
                x = text[i] if i < len(text) else None
            elif kind in ('str', 'e', 'd'):
                x = v.text
            else:
                try:
                    x = float(v.text)
                except ValueError:
                    x = v.text
            row += [None]*(k+1-len(row))
            row[k] = x
        out.append(row)
        el.clear()
    return out
