"""Measure cached full-universe pattern filtering, sorting and pagination without broker calls."""
import statistics
import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from insights.config import IST
from insights.stock_scanner import StockScanner
from insights.tab_integration import TabIntegration


def main():
    clock=datetime(2026,11,20,16,0,tzinfo=IST)
    with TemporaryDirectory() as folder:
        scanner=StockScanner(None,folder,lambda:set(),Lock())
        scanner.integration=TabIntegration(folder)
        rows=[dict(key='NSE_EQ:'+str(i),symbol=f'STOCK{i:04}',exchange='NSE',fno=i%2==0,
                   asof='2026-11-20',sector='Example',turnover=1e7,price=100+i/100,
                   detections=[dict(pattern='Inside Bar',direction='BUY',timeframe='daily',score=78,
                                    geometry_confirmed=True)]) for i in range(5000)]
        scanner._write('snapshot',dict(rows=rows,coverage={'available_master':len(rows)}))
        times=[]
        for _ in range(7):
            out=scanner.snapshot({'pattern':'Inside Bar','fno':'yes','confirmation':'confirmed','rule_score_min':70},
                                 sort='price',order='desc',page=2,page_size=50,now=clock)
            if (out['total'],out['pages'],out['rows'][0]['symbol'])!=(2500,50,'STOCK4898'):
                raise RuntimeError('Incorrect filter, ordering or pagination result')
            times.append(out['query_ms'])
        print(f"5,000 cached simulated stocks, 2,500 matches, 7 queries. Median {statistics.median(times):.1f} ms, worst {max(times):.1f} ms.")
        if max(times)>1000:raise RuntimeError('Cached query exceeded the 1,000 ms benchmark budget')


if __name__=='__main__':
    main()
