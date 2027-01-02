"""Phase 10: the INSTITUTIONAL RESEARCH dashboard's history routes (insights/research_desk.py)."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from insights.research_desk import ResearchDesk


def desk(tmp, versions=None):
    root = Path(tmp)
    (root/'combined').mkdir()
    (root/'technical').mkdir()
    (root/'fundamentals').mkdir()
    (root/'combined'/'journal.json').write_text(json.dumps([
        dict(symbol='ACME', day='2026-12-15', built='2026-12-15T10:00:00+05:30', price=100, investment='WAIT', trading={'swing': 'NO TRADE'}),
        dict(symbol='OTHER', day='2026-12-16', built='2026-12-16T10:00:00+05:30', price=50, investment='HOLD', trading={}),
        dict(symbol='ACME', day='2026-12-17', built='2026-12-17T10:00:00+05:30', price=104, investment='BUY', trading={'swing': 'BUY (developing)'}),
        dict(symbol='ACME', day='2026-12-18', built='2026-12-18T10:00:00+05:30', price=106, investment='BUY', trading={})]), 'utf-8')
    (root/'technical'/'journal.json').write_text(json.dumps([dict(symbol='ACME', day='2026-12-18', built='2026-12-18T15:40:00+05:30', decision='Swing Buy')]), 'utf-8')
    (root/'fundamentals'/'journal.json').write_text(json.dumps([dict(symbol='ZETA', day='2026-12-19')]), 'utf-8')
    fa = SimpleNamespace(versions=lambda s: dict(versions=versions or [dict(id='20261218-100000', rating='BUY'), dict(id='20261215-100000', rating='HOLD')]))
    return ResearchDesk(SimpleNamespace(root=tmp, fundamentals=fa))


class ResearchDeskTests(unittest.TestCase):
    def test_history_of_one_company(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = desk(tmp).history('acme')
            self.assertEqual(h['symbol'], 'ACME')
            self.assertEqual([r['day'] for r in h['combined']], ['2026-12-18', '2026-12-17', '2026-12-15'])   # newest first, this company only
            self.assertEqual(h['decision_changes'], [dict(day='2026-12-17', before='WAIT', after='BUY', price=104)])
            self.assertEqual(len(h['fundamental']), 2)
            self.assertEqual(h['technical'][0]['decision'], 'Swing Buy')

    def test_recent_lists_each_company_once_newest_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = desk(tmp).recent()['rows']
            self.assertEqual([r['symbol'] for r in rows], ['ZETA', 'ACME', 'OTHER'])

    def test_missing_journals_are_empty_not_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = ResearchDesk(SimpleNamespace(root=tmp, fundamentals=SimpleNamespace(versions=lambda s: dict(versions=[]))))
            self.assertEqual(d.history('ACME')['combined'], [])
            self.assertEqual(d.recent()['rows'], [])

    def test_routes(self):
        from insights.api import create_app
        with tempfile.TemporaryDirectory() as tmp:
            holder = SimpleNamespace(research_desk=desk(tmp))
            client = create_app(service=holder).test_client()
            self.assertEqual(client.get('/api/v1/research/ACME/history').get_json()['symbol'], 'ACME')
            self.assertEqual(client.get('/api/v1/research/recent').get_json()['rows'][0]['symbol'], 'ZETA')
            self.assertEqual(client.get('/api/v1/research/bad%20symbol!/history').status_code, 400)


if __name__ == '__main__':
    unittest.main()
