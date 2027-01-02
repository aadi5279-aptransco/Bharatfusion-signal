"""Large answers must leave the app in small pieces.

On 12 and 13 December 2026 the Pre-Market page (about 200 KB) sometimes hung for 19 seconds
and failed. The same happened with plain letters of that size, so the content was not the
cause: on this PC the end of a large answer sent in one go was sometimes never delivered.
Measured: 12 of 6,000 whole answers lost their end; 0 of 6,000 sent in 16 KB pieces did.
"""
import json
import tempfile
import unittest

from werkzeug.test import EnvironBuilder, run_wsgi_app

from insights.api import PIECE, create_app
from insights.service import InsightsService


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory(ignore_cleanup_errors=True);self.addCleanup(self.folder.cleanup)
        self.service=InsightsService(root=self.folder.name);self.addCleanup(self.service.stop)
        self.app=create_app(self.service)

    def get(self, path, method='GET'):
        seen=[]
        def spy(environ,start):
            for part in self.app.wsgi_app(environ,start):
                seen.append(len(part));yield part
        body,status,headers=run_wsgi_app(spy,EnvironBuilder(path=path,method=method,base_url='http://127.0.0.1').get_environ())
        return b''.join(body),status,headers,seen

    def test_large_page_is_sent_in_small_pieces_and_arrives_whole(self):
        rows=[dict(symbol=f'S{i}',note='x'*400) for i in range(500)]
        with self.service._lock: self.service._snapshots['pre-market']=dict(gainers=rows,losers=[],status='READY')
        body,status,headers,seen=self.get('/api/v1/market-insights/pre-market')
        self.assertTrue(status.startswith('200'));self.assertGreater(len(body),200_000)
        self.assertLessEqual(max(seen),PIECE)
        self.assertEqual(int(headers['Content-Length']),len(body))
        self.assertEqual(len(json.loads(body)['gainers']),500)

    def test_small_and_empty_answers_are_untouched(self):
        body,status,headers,seen=self.get('/api/v1/health')
        self.assertEqual(len(seen),1);self.assertEqual(int(headers['Content-Length']),len(body))
        body,status,headers,_=self.get('/api/v1/market-insights/pre-market',method='HEAD')
        self.assertEqual(body,b'')


if __name__=='__main__':
    unittest.main()