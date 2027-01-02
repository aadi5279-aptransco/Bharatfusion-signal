"""Tab views operate on saved evidence. Only an explicit session-chart request calls Dhan."""
from datetime import date,datetime,time,timedelta
from pathlib import Path
import sqlite3
from flask import jsonify,request

from insights.config import IST
from insights.tab_evidence import chart,ts
from insights.tab_integration import TABS,data_id,next_day
from insights.alpha.lab_registry import Registry
from insights.tab_store import MARKET


def evidence_rows(data,keys):
    return [r['tab_evidence'] for k in keys for r in data.get(k,[]) if r.get('tab_evidence')]


def describe(service,tab,data,now,calendar):
    layer=getattr(service,'tab_integration',None)
    if layer is None or not isinstance(getattr(service,'root',None),(str,Path)):return data
    info={'tab':tab,'rows':[]}
    if tab=='dashboard':
        info.update(layer.dashboard(service,now));info['sources']=dict(getattr(service.tab_sources,'state',{}))
        info['breadth']=service.liquidity.metadata(now).get('breadth')
        if data.get('vix_observation'):info['observations']['india_vix']=data['vix_observation']
    elif tab=='pre-market':
        prior=data.get('previous_session')
        day=next_day(date.fromisoformat(prior),calendar) if prior else None
        if day:
            cutoff=datetime.combine(day,time(8),IST)
            info.update(layer.market(now,cutoff),cutoff=cutoff.isoformat())
            for k in ('fii_net_cr','dii_net_cr'):
                v=info['observations'].get(k)
                if v and str(ts(v['asof']).date())!=prior:info['observations'][k]=None
            # India VIX at the previous session's close, from the Dhan candle the dashboard saved (before the 08:00 cutoff).
            if not info['observations'].get('india_vix'):
                try:vix=service.snapshot('dashboard').get('vix_observation')
                except Exception:vix=None
                if vix and str(ts(vix['asof']).date())==prior and ts(vix['asof'])<=cutoff:
                    info['observations']['india_vix']=dict(vix,source=vix.get('source','Dhan India VIX')+' (previous session close)')
        info['rows']=evidence_rows(data,('gainers','losers'))
    elif tab=='fii-stock-deals':
        data=layer.deals(dict(data,bought=[dict(x) for x in data.get('bought',[])],sold=[dict(x) for x in data.get('sold',[])]),now)
        info['rows']=evidence_rows(data,('bought','sold'))
    elif tab=='track-record':
        info.update(layer.store.track())
        info['paper_groups']=model_groups(layer.root)
    elif tab=='analyse':
        info['rows']=data.get('evidence_rows',[])
        info.update(layer.model(tab,now,data.get('model_identity') or 'unmapped'))
    else:
        keys={'positional':('rows',),'btst-closing':('candidates',),'multibagger':('candidates',)}.get(tab,('signals',))
        info['rows']=evidence_rows(data,keys)
        if tab in ('intraday','index-options','fo-stocks'):info.update(layer.model(tab,now))
        if tab=='fo-stocks':info['oi_regimes']=data.get('oi_regimes',[])
        if tab=='intraday':info['square_off_review']=data.get('square_off_review',False)
    def expired(view):
        end=ts(view.get('valid_until'))
        return end is not None and now>=end

    info['rows']=[dict(v,levels=None,state='Expired · awaiting fresh evidence') if expired(v) else v for v in info['rows']]
    # A legacy strategy can still be inspected as a watch, outside the actionable signal lists.
    for k in ('signals','buy_signals','sell_signals','ai_top10','confirmed','opportunity_ready'):
        if k in data:
            data=dict(data)
            data[k]=[r for r in data[k] if not (r.get('tab_evidence') or {}).get('blockers') and not expired(r.get('tab_evidence') or {})]
    for key in ({'positional':('rows',),'index-options':('premium_rows',),'btst-closing':('candidates',)}.get(tab,())):
        revised=[]
        for row in data.get(key,[]):
            view=row.get('tab_evidence') or {}
            reasons=view.get('blockers') or []
            if expired(view):reasons=['Expired price or option quote']
            if not view and row.get('entry') is not None:
                reasons=['Refresh this tab to verify the current setup']
            if tab=='positional' and str(row.get('status','')).startswith(('STALE','EXPIRED')):
                reasons=[row['status']]+reasons
            if reasons:
                row=dict(row,entry=None,t1=None,t2=None,sl=None,status='WATCH · '+reasons[0],
                         blockers=reasons,reason=' · '.join(reasons))
            revised.append(row)
        if key in data:data=dict(data,**{key:revised})
    if tab=='multibagger' and 'candidates' in data:
        data=dict(data,candidates=[dict(r,eligible=r.get('eligible',False) and not (r.get('tab_evidence') or {}).get('blockers')) for r in data['candidates']])
    if tab in ('intraday','pre-market-live') and now.time()>=time(14,45):
        for k in ('signals','buy_signals','sell_signals','ai_top10'):
            if k in data:data=dict(data,**{k:[]})
        info['rows']=[dict(r,levels=None,state='Entry window closed') for r in info['rows']]
        if data.get('model_opportunities'):data=dict(data,model_opportunities=dict(data['model_opportunities'],items=[]))
    return dict(data,phase4=info)


def model_groups(root):
    from collections import defaultdict
    from insights.tab_store import performance
    registry=Registry(root)
    groups=defaultdict(list)
    for rec in registry.records(('CLOSE',)):
        b=rec['body']
        if b['phase']=='HOLDOUT':continue
        issues={(x['body']['slot'],x['body']['isin']):x['body'] for x in registry.records(('ISSUED',),day=rec['day'],model=rec['model'])}
        for r in b['outcomes']:
            outcome=r['model'];issue=issues.get((r['slot'],r['isin']),{})
            if outcome.get('status')!='RESOLVED' or outcome.get('net_r') is None:continue
            raw=(issue.get('decision') or {}).get('raw',{})
            typ=(r.get('instrument') or issue.get('instrument') or {}).get('instrument','EQUITY')
            tab='intraday' if typ=='EQUITY' else 'index-options' if typ.endswith('IDX') else 'fo-stocks'
            net=dict(net_r=outcome['net_r'],exit_at=outcome.get('end',r['slot']))
            for key in [('tab',tab),('model',rec['model'])]+[('pattern',name) for name in set(r.get('patterns') or raw.get('patterns',[]))]:
                groups[key].append(net)
    return [dict(category=k,name=n,**performance(values)) for (k,n),values in sorted(groups.items())]


def register(app,service,local):
    @app.post('/api/v1/market-insights/tab-context')
    def import_context():
        if not local():return jsonify(error='Local same-origin requests only'),403
        try:return jsonify(saved=service.tab_integration.store.import_records(request.get_json(silent=True)))
        except (ValueError,TypeError,KeyError,AttributeError) as exc:return jsonify(error=str(exc)),400

    @app.post('/api/v1/market-insights/fii-stock-deals/chart')
    def deal_chart():
        if not local():return jsonify(error='Local same-origin requests only'),403
        body=request.get_json(silent=True)
        if not isinstance(body,dict) or set(body)!={'symbol','trade_date'}:return jsonify(error='Select a disclosed stock and date'),400
        now=datetime.now(IST)
        disclosures=service.fii_stock_deals(now)
        if not any(r['symbol']==body['symbol'] and r['trade_date']==body['trade_date'] for r in disclosures['bought']+disclosures['sold']):
            return jsonify(error='No attributable deal for this stock and session'),400
        store=service.tab_integration.store
        prior=store.day(body['symbol'],body['trade_date'])
        if prior:return jsonify(charts=prior)
        if not service._job_lock.acquire(blocking=False):return jsonify(error='Market scan in progress. Retry after it completes.'),409
        try:
            from insights.service import _holiday_set
            item=service._lookup(body['symbol'])
            if not item or item.get('segment')!='NSE_EQ':raise ValueError('NSE cash identity unavailable')
            clock=datetime.combine(date.fromisoformat(body['trade_date']),time(15,40),IST)
            if clock>now:raise ValueError('Deal session still open')
            data=service.broker.daily(item,clock,days=550)
            c=chart(data,'daily',item,clock,_holiday_set())
            if not c['asof'] or ts(c['asof']).date()!=clock.date():raise ValueError('Deal-date chart unavailable')
            store.save_day(body['symbol'],body['trade_date'],[c])
            return jsonify(charts=[c])
        except (ValueError,TypeError,KeyError,OSError,RuntimeError):return jsonify(error='Verified deal-date chart unavailable'),503
        finally:service._job_lock.release()
