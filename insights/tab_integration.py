"""Production adapters between the chart engine, market tabs and the approved paper portfolio."""
from datetime import date, datetime, time, timedelta
from math import isfinite

from insights.config import IST, is_market_session
from insights.tab_evidence import card, entry_closed, identity, issued_card, levels, model_state, number, patterns, side, ts
from insights.tab_store import TabStore, fees_record, guard_risk

TABS=('dashboard','scanner','positional','analyse','pre-market','intraday','btst','fii-stock-deals',
      'index-options','fo-stocks','swing-trades','multibagger','track-record')
BASE_PATTERNS={'Darvas Box','Rectangle','Cup and Handle','Cup & Handle','Volatility Contraction Pattern','VCP',
               'Ascending Triangle','Symmetrical Triangle','52-Week Breakout','All-Time High Breakout',
               'Double Bottom','Triple Bottom','Rounding Bottom','Inverse Head and Shoulders'}
CONTEXT_FIELDS=('india_vix','gift_nifty','fii_net_cr','dii_net_cr','global_cue','news')


def next_day(day,calendar,n=1):
    if calendar is None:
        return None
    for _ in range(100):
        day+=timedelta(days=1)
        if is_market_session(datetime.combine(day,time(10),IST),calendar):
            n-=1
            if not n:return day
    return None


def data_id(item):
    return str(item.get('segment') or '')+':'+str(item.get('id') or '')


def is_base(p):
    name=p['pattern'].casefold().replace('-',' ')
    return p['geometry_confirmed'] and p['direction']=='BUY' and (
        name in {x.casefold() for x in BASE_PATTERNS} or any(k in name for k in
         ('darvas','rectangle','cup','vcp','contraction','52 week','all time high','ascending triangle','rounding bottom')))


def last_source(row):
    return max((c['asof'] for c in row.get('charts',()) if c.get('asof')),default=None)


class TabIntegration:
    def __init__(self,root):
        self.clock=lambda:datetime.now(IST)
        self.root=root
        self.store=TabStore(root)

    def market(self,now,cutoff=None):
        when=min(now,cutoff) if cutoff else now
        data=self.store.observations('MARKET',when)
        # Data published on the trading morning cannot masquerade as previous-session cash flows.
        if cutoff:
            for k in ('fii_net_cr','dii_net_cr'):
                if k in data and ts(data[k]['asof']).date()>=cutoff.date():
                    data.pop(k)
        return dict(asof=when.isoformat(),observations={k:data.get(k) for k in CONTEXT_FIELDS})

    def prepare(self,tab,row,now,calendar,state,*,record=True):
        item=row.get('chart_instrument') or {}
        flags=self.store.observations(data_id(item),now) if item.get('id') else {}
        blockers=list(row.get('blockers') or [])
        day=now.date()
        execution=dict(item)
        if row.get('instrument_id') and row.get('segment'):
            execution.update(id=str(row['instrument_id']),segment=row['segment'],instrument=row.get('instrument_type') or item.get('instrument'))
        if tab in ('fo-stocks','index-options'):
            execution.update(expiry=row.get('expiry'),strike=row.get('strike'),side=side(row))
        contract=self.store.observations(data_id(execution),now) if execution!=item else flags
        evidence=patterns(row.get('charts') or [],{'PE':'SELL','CE':'BUY'}.get(side(row),side(row)))
        confirmed=any(p['geometry_confirmed'] for p in evidence)
        risk=dict(row.get('risk_context') or {})
        horizon=day
        if tab in ('intraday','pre-market-live','index-options','fo-stocks') and levels(row):
            closed=ts(last_source(row))
            if not closed or closed.date()!=day or not 0<=(now-closed).total_seconds()<=600:
                blockers.append('A completed chart from the last ten minutes of this session is required')
        if tab=='positional' and (row.get('age_sessions',0)>0 or row.get('tracking_status')):
            blockers.append('Earlier positional setup under review')
        if tab in ('btst','swing-trades','positional'):
            if side(row)=='SELL' and execution.get('segment') in ('NSE_EQ','BSE_EQ'):
                blockers.append('Overnight cash short requires a verified borrowing arrangement')
            sessions={'btst':1,'swing-trades':15,'positional':5}[tab]
            horizon=next_day(day,calendar,sessions)
            if not horizon:blockers.append('Reviewed trading calendar required for the holding window')
            if horizon:
                blockers.extend(guard_risk(flags,day,horizon,('asm','gsm','circuit_locked','result_in_window','corporate_action_in_window')))
            if tab in ('positional','swing-trades'):
                if number(row.get('relative_strength_pct')) is None or row['relative_strength_pct']<=0:
                    blockers.append('Positive 20-session relative strength against NIFTY is required')
                if not confirmed:blockers.append('Await a confirmed completed daily or weekly pattern')
                if not number(row.get('atr_stop')):blockers.append('ATR stop unavailable')
            if tab=='btst':
                if not time(15)<=now.time()<time(15,25):blockers.append('Outside the 15:00–15:25 IST entry window')
                if not row.get('gap_risk'):blockers.append('At least 20 prior overnight gaps required')
                if not row.get('delivery_verified'):blockers.append('Dated delivery participation unavailable')
            risk.update(relative_strength_pct=row.get('relative_strength_pct'),atr_stop=row.get('atr_stop'),gap=row.get('gap_risk'),through=str(horizon) if horizon else None)
        if tab=='multibagger':
            quality={c['id'] for c in row.get('criteria',[]) if c['status']=='PASS'}
            needed={'roce','debt_equity','promoter_holding','promoter_pledging','operating_cash_flow'}
            if not row.get('eligible') or not needed<=quality:blockers.append('Liquidity, surveillance and all five fundamental quality checks must pass')
            if not any(is_base(p) for p in evidence if p['timeframe'] in ('weekly','monthly')):
                blockers.append('No confirmed completed weekly or monthly base breakout')
        if tab in ('intraday','pre-market-live') and entry_closed(now):
            blockers.append('Fresh intraday entries close at 14:45 IST')
        if tab in ('index-options','fo-stocks'):
            q=ts(row.get('quote_asof'))
            if levels(row) and (not q or q.date()!=day or abs((now-q).total_seconds())>120):
                blockers.append('A recent trade timestamp for this exact option is required')
            lot=number(row.get('lot_size') or contract.get('lot_size',{}).get('value'))
            margin=number(contract.get('margin_per_lot',{}).get('value'))
            percentile=number(contract.get('iv_percentile',{}).get('value'))
            iv=number(row.get('iv'))
            if iv and iv>0 and q and execution.get('id') and now.date()==q.date() and abs((now-q).total_seconds())<=120:
                estimate,days=self.store.observed_iv(data_id(execution),q,iv)
                risk['iv_sample_days']=days
                if percentile is None:percentile=estimate
            opt_tick=number(row.get('tick_size') or contract.get('tick_size',{}).get('value'))
            if levels(row):
                if not opt_tick or opt_tick<=0:
                    blockers.append('Dated option tick size unavailable')
                elif abs(row['entry']/opt_tick-round(row['entry']/opt_tick))>1e-6:
                    blockers.append('Quoted premium is off the contract tick grid')
                else:
                    from patterns.math import rounded
                    row.update(sl=rounded(row['sl'],opt_tick,False),t1=rounded(row['t1'],opt_tick,True),
                               t2=rounded(row['t2'],opt_tick,True))
            risk.update(lot_size=lot,margin_per_lot=margin,iv_percentile=percentile,expiry=row.get('expiry'),
                        strike=row.get('strike'),pcr=row.get('pcr'),max_pain=row.get('max_pain'),
                        expiry_day=row.get('expiry')==str(day),theta='Long option premium can decay before expiry',
                        max_premium_risk_inr=round(lot*row['entry'],2) if lot and number(row.get('entry')) else None)
            if not lot or lot<1 or lot!=int(lot):blockers.append('Exact contract lot size missing')
            if not margin and risk['max_premium_risk_inr']:
                risk['funding_basis']='Full long-option premium per lot, before charges'
            elif not margin:blockers.append('Dated margin or premium funding unavailable for this contract')
            schedule=contract.get('fees',{}).get('value')
            risk['round_trip_cost_inr']=None
            if schedule and lot and lot.is_integer() and lot>0 and levels(row):
                try:
                    tariff=fees_record(schedule)
                    risk['round_trip_cost_inr']=round(tariff.leg(row['entry'],int(lot),1,day)['total']+
                                                       tariff.leg(row['t1'],int(lot),-1,day)['total'],2)
                except ValueError:pass
            if not execution.get('id') or not row.get('expiry') or not row.get('strike'):blockers.append('Exact contract mapping incomplete')
            if tab=='fo-stocks':
                blockers.extend(guard_risk(flags,day,day,('fo_ban','circuit_locked')))
                front=flags.get('front_oi',{});nxt=flags.get('next_oi',{})
                a,b=number(front.get('value')),number(nxt.get('value'))
                if a is not None and b is not None:
                    risk['rollover_pct']=round(100*b/(a+b),2) if a is not None and b is not None and a+b>0 and front['asof']==nxt['asof'] else None
                if not row.get('quote_verified'):blockers.append('Option bid/ask trade-time verification required')
        if tab=='pre-market':
            blockers.append('Prior-session watchlist. Entries require a later completed breakout or breakdown')
        if row.get('version')=='phase4-pattern-1':
            blockers.extend(guard_risk(flags,day,day,('circuit_locked',)))
        if tab=='btst' and now.time()>=time(15,15) and flags.get('cas_eligible',{}).get('value') is not False:
            blockers.append('Continuous trading after 15:15 requires a dated non-CAS classification')
        if tab=='pre-market':
            risk.update({k:v['value'] for k,v in row.get('preopen_risk',{}).items()})
        if tab=='positional' and row.get('status') not in ('READY — REVIEW ENTRY','CLOSED — REVIEW NEXT SESSION','WAITING FOR NEXT SESSION'):
            blockers.append(str(row['status']))
        if tab in ('swing-trades','positional') and not blockers and levels(row):
            from patterns.math import rounded
            tick=number(row.get('tick_size'))
            if tick and tick>0 and 0<number(row.get('atr_stop'))<number(row['entry']):
                entry=rounded(row['entry'],tick,True)
                stop=rounded(row['atr_stop'],tick,False)
                row.update(entry=entry,sl=stop,t1=rounded(entry+1.5*(entry-stop),tick,True),
                           t2=rounded(entry+2.5*(entry-stop),tick,True),atr_stop=stop)
                risk['atr_stop']=stop
            else:blockers.append('A valid ATR stop and verified cash tick are required')
        row['risk_context']=risk
        view=card(row,tab,now,state,blockers=blockers)
        view.update(execution_instrument=execution,strategy_version=row.get('version') or 'phase4-v1',
                    blockers=blockers,horizon=str(horizon) if horizon else None,tick=number(row.get('tick_size') or contract.get('tick_size',{}).get('value')),
                    lot_size=int(risk.get('lot_size') or 1),fees=contract.get('fees',{}).get('value'))
        if tab in ('intraday','pre-market-live','fo-stocks','index-options') and ts(last_source(row)):
            deadlines=[ts(last_source(row))+timedelta(minutes=10)]
            if tab in ('intraday','pre-market-live'):deadlines.append(datetime.combine(day,time(14,45),IST))
            elif ts(row.get('quote_asof')):deadlines.append(ts(row['quote_asof'])+timedelta(seconds=120))
            view['valid_until']=min(deadlines).isoformat()
        if levels(row) and not blockers and not confirmed:
            view['state']='Strategy research · no confirmed chart pattern'
        if tab=='multibagger':
            view['state']='Combined research candidate' if not blockers else 'Watch'
        row['tab_evidence']=view
        if record and view['levels'] and execution.get('id') and execution.get('instrument')!='INDEX':
            issued=max(now,self.clock())
            if issued.date()==now.date() and not (tab in ('intraday','pre-market-live') and entry_closed(issued)):
                self.store.issue(view,issued)
        return view

    def publish(self,tab,rows,now,calendar):
        if not rows:return []
        state=model_state(self.root,now)
        return [self.prepare(tab,r,now,calendar,state) for r in rows]

    def model(self,tab,now,symbol_id=None):
        state=model_state(self.root,now)
        rows=[]
        for r in state['items']:
            if (r.get('tab','intraday')=='intraday' and entry_closed(now)) or (tab not in ('dashboard','analyse','scanner') and r.get('tab','intraday')!=tab):
                continue
            if symbol_id and data_id(r['instrument'])!=symbol_id:
                continue
            rows.append(issued_card(r,state['model']))
        return dict(status=state['status'],model=state['model'],items=rows)

    def dashboard(self,service,now):
        result=[];seen=set()
        models=self.model('dashboard',now)
        for model in models['items']:
            key=(data_id(model['instrument']),model['direction'])
            if key not in seen:
                seen.add(key);result.append(model)
        for tab in ('intraday','fo-stocks','index-options','swing-trades','btst'):
            snap=service.snapshot(tab)
            updated=ts(snap.get('updated_at'))
            if not updated or updated.date()!=now.date() or updated>now:
                continue
            if tab in ('intraday','fo-stocks','index-options') and ((tab=='intraday' and entry_closed(now)) or (now-updated).total_seconds()>600):
                continue
            if tab=='btst' and not time(15)<=now.time()<time(15,25):
                continue
            for row in snap.get('signals',[]):
                c=row.get('tab_evidence')
                if c and c.get('valid_until') and ts(c['valid_until'])<=now:continue
                if c and c['levels'] and not c['blockers'] and c['geometry']=='Confirmed':
                    result.append(c)
        ordered=[r for r in result if r.get('ai',{}).get('model')]
        for r in sorted((r for r in result if not r.get('ai',{}).get('model')),key=lambda x:-(x['rule_score'] or 0)):
            key=(data_id(r.get('execution_instrument') or r['instrument']),r['direction'])
            if key not in seen:
                seen.add(key);ordered.append(r)
        return dict(model_status=models['status'],model=models['model'],opportunities=ordered[:10],
                    **self.market(now))

    def deals(self,data,now):
        from insights.alpha.lab_registry import Registry
        records=data.get('bought',[])+data.get('sold',[])
        historical={}
        for day in {r['trade_date'] for r in records}:
            for event in Registry(self.root).records(('ISSUED',),day=day):
                b=event['body'];i=b.get('instrument',{});d=b.get('decision') or {};est=d.get('estimate') or {}
                if b.get('phase')!='MONITOR' or b.get('incumbent')!=event['model'] or i.get('segment')!='NSE_EQ' or not d.get('quantity') or not est.get('take'):continue
                historical.setdefault((day,i.get('ticker')),dict(known=b['slot'],direction=d['raw']['direction'],probability=est['probability'],model=event['model']))
        for r in records:
            charts=self.store.day(r['symbol'],r['trade_date'])
            r['tab_evidence']=card(dict(r,charts=charts or [],strategy=r.get('deal_type','Disclosed deal'),
                reason='Identity verified from the disclosed client record. Chart evidence is from the deal session.',
                asof=r['trade_date']),'fii-stock-deals',now,{})
            r['tab_evidence'].update(state='Historical disclosure',trade_date=r['trade_date'],deal_model=historical.get((r['trade_date'],r['symbol'])),
                     known_at=max((c['asof'] for c in charts or [] if c.get('asof')),default=None),reasons=[r['client']+' · '+r['side']+' · '+r['trade_date'],
                     'Identity evidence: '+str(r.get('verification_source','disclosed identity')),'Time since trade: '+str((now.date()-date.fromisoformat(r['trade_date'])).days)+' calendar days. Publication time unavailable.'])
            r['lag_days']=(now.date()-date.fromisoformat(r['trade_date'])).days
        return data
