"""INSTITUTIONAL RESEARCH dashboard (continuation spec, Phase 10): one company's history across the engines.

The dashboard's ten tabs read the existing engines directly (chart link, Technical Analysis, fundamental report and
the combined assessment). This module adds what none of them has alone: the saved history of a company, so a new
fundamental result can be compared with earlier ones, and the list of companies researched lately.

  fundamental   every saved version of the fundamental report (insights/fundamentals/service.versions), comparable
                with insights/fundamentals/service.compare
  combined      the combined assessment journal (insights/combined.py): investment decision and trading signals by day
  technical     the Technical Analysis journal (insights/technical/tab.py): decision, phase and direction by session
Read-only: nothing here fetches or changes data.
"""
from __future__ import annotations

import json
from pathlib import Path


def _rows(path):
    try:
        rows = json.loads(Path(path).read_text('utf-8'))
        return rows if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


class ResearchDesk:
    def __init__(self, service):
        self.service = service
        self.root = Path(service.root)

    def history(self, symbol):
        from insights.fundamentals.service import clean
        sym = clean(symbol)
        try:
            versions = self.service.fundamentals.versions(sym).get('versions') or []
        except (OSError, ValueError):
            versions = []
        combined = [r for r in _rows(self.root/'combined'/'journal.json') if r.get('symbol') == sym]
        technical = [r for r in _rows(self.root/'technical'/'journal.json') if r.get('symbol') == sym]
        changes = []
        for a, b in zip(combined, combined[1:]):
            if a.get('investment') != b.get('investment'):
                changes.append(dict(day=b.get('day'), before=a.get('investment'), after=b.get('investment'), price=b.get('price')))
        return dict(symbol=sym, fundamental=versions, combined=list(reversed(combined[-60:])), technical=list(reversed(technical[-60:])),
                    decision_changes=list(reversed(changes)),
                    note='Every fundamental report is kept as a version; compare any two to see what changed. The combined and technical '
                         'journals keep one row a day.')

    def recent(self, limit=20):
        seen, out = set(), []
        rows = [(r.get('built') or r.get('day') or '', r.get('symbol'), 'combined') for r in _rows(self.root/'combined'/'journal.json')]
        rows += [(r.get('day') or '', r.get('symbol'), 'fundamental') for r in _rows(self.root/'fundamentals'/'journal.json')]
        rows += [(r.get('built') or r.get('day') or '', r.get('symbol'), 'technical') for r in _rows(self.root/'technical'/'journal.json')]
        for when, sym, kind in sorted(rows, key=lambda x: str(x[0]), reverse=True):
            if sym and sym not in seen:
                seen.add(sym)
                out.append(dict(symbol=sym, last=str(when)[:16].replace('T', ' '), source=kind))
            if len(out) >= limit:
                break
        return dict(rows=out)
