import React, {useEffect, useRef, useState} from 'react';
import {CandlestickSeries, LineSeries, createChart, createSeriesMarkers} from 'lightweight-charts';
import {Tested} from './compact.jsx';
import {drawZones, zoneText, ZONE_NOTE} from './zones.js';
import {FakeNote} from './analyse_chart.jsx';
import './ai_dashboard.css';

const ROOT = '/api/v1/market-insights/ai-dashboard/';
const panes = ['Smart Money', 'Sector Map', 'Stock Research', 'Swing Lab'];
const nifty = ['NIFTY', 'BANKNIFTY', 'SENSEX'];
const num = v => Number.isFinite(v) ? v.toLocaleString('en-IN', {maximumFractionDigits: 2}) : '—';
const percent = v => Number.isFinite(v) ? (v > 0 ? '+' : '') + num(v) + '%' : '—';
const price = v => Number.isFinite(v) ? '₹' + num(v) : '—';
const date = s => s ? new Date(s).toLocaleString('en-IN', {timeZone:'Asia/Kolkata', dateStyle:'medium', timeStyle:'short'}) + ' IST' : '—';
const query = values => new URLSearchParams(values).toString();

async function call(path, options = {}) {
  const response = await fetch(ROOT + path, {cache:'no-store', ...options});
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || 'Request failed (' + response.status + ')');
  return body;
}

function useData(path, interval = 0) {
  const [state, setState] = useState({}), [revision, setRevision] = useState(0);
  useEffect(() => {
    if (!path) return;
    const abort = new AbortController();
    let timer;
    const load = async () => {
      setState(old => old.path === path ? {...old, loading:true} : {path, loading:true});
      try {
        const data = await call(path, {signal:abort.signal});
        if (!abort.signal.aborted) setState({path, data});
      } catch (err) {
        if (!abort.signal.aborted) setState(old => ({...old, path, error:err.message, loading:false}));
      } finally {
        if (interval && !abort.signal.aborted) timer = setTimeout(load, interval);
      }
    };
    load();
    return () => {abort.abort(); clearTimeout(timer);};
  }, [path, interval, revision]);
  return {...(path && state.path === path ? state : {loading:!!path}), refresh:() => setRevision(x => x+1)};
}

function State({source}) {
  if (source.error) return <p role="alert" className="ai-warning">{source.error} <button onClick={source.refresh}>Retry</button></p>;
  if (source.data?.warning) return <p role="status" className="ai-warning">{source.data.warning} · Showing the saved observation.</p>;
  return source.loading && !source.data ? <p role="status" className="muted">Loading data…</p> : null;
}

function Source({data}) {
  if (!data) return null;
  return <p className="ai-source">{data.source} · Source time {data.as_of || 'unavailable'} · Retrieved {date(data.fetched)}</p>;
}

function Grid({headers, rows, empty='No qualifying observations.'}) {
  return rows.length ? <div className="ai-grid"><table><thead><tr>{headers.map(h=><th key={h}>{h}</th>)}</tr></thead>
    <tbody>{rows.map((cells,i)=><tr key={i}>{cells.map((v,j)=><td key={j}>{v ?? '—'}</td>)}</tr>)}</tbody></table></div> : <p className="muted">{empty}</p>;
}

function Select({label, value, onChange, options}) {
  return <label>{label}<select value={value} onChange={e=>onChange(e.target.value)}>{options.map(([k, v])=><option key={k} value={k}>{v}</option>)}</select></label>;
}

function Ticker({initial, onSubmit, label='Open chart', stockOnly=false}) {
  const [text, setText] = useState(initial);
  useEffect(()=>setText(initial),[initial]);
  return <form className="ai-controls" onSubmit={e=>{e.preventDefault(); if(text.trim()) onSubmit(text.trim().toUpperCase());}}>
    <label>{stockOnly?'Stock symbol':'Stock or index symbol'}<input required maxLength={25} value={text} onChange={e=>setText(e.target.value)} placeholder="RELIANCE"/></label>
    <button type="submit">{label}</button></form>;
}

function StockButton({ticker,onClick}) {
  return <button className="ai-link" onClick={()=>onClick(ticker)}>{ticker}</button>;
}

function Movers({rows,open}) {
  const positive=rows.filter(x=>x.from_open>0).slice(0,4);
  const negative=rows.filter(x=>x.from_open<0).slice(-4).reverse();
  const scale=Math.max(0.01,...positive.concat(negative).map(s=>Math.abs(s.from_open)));
  return <div className="ai-two ai-movers">{[['Strongest from open',positive],['Weakest from open',negative]].map(([title,stocks])=>
    <div key={title}><h4>{title}</h4>{stocks.length?stocks.map(s=><button key={s.symbol} onClick={()=>open(s.symbol)}>
      <span>{s.symbol}</span><i aria-hidden="true" style={{width:Math.abs(s.from_open)/scale*100+'%',background:s.from_open>0?'var(--green)':'var(--red)'}}/><b>{percent(s.from_open)}</b>
    </button>):<p className="muted">No stocks on this side.</p>}</div>)}</div>;
}

function SmartMoney({open}) {
  const tape=useData('smart-money',60000), indices=useData('indices',60000);
  const [group,setGroup]=useState('All sectors'), [filter,setFilter]=useState(''), [direction,setDirection]=useState('Strongest first');
  const data=tape.data, all=data?.rows || [];
  const rows=all.filter(x=>(group==='All sectors'||x.sector===group) && (x.symbol+' '+x.name).toUpperCase().includes(filter.trim().toUpperCase()));
  if(direction==='Weakest first') rows.reverse();
  return <>
    <div className="ai-header"><div><h2>Smart Money</h2><p>F&O stocks ranked by their move from the session open.</p></div><button onClick={()=>{tape.refresh(); indices.refresh();}}>Refresh quotes</button></div>
    <div className="ai-metrics">{nifty.map(n=>{const item=indices.data?.tiles?.[n];
      return <button key={n} onClick={()=>open(n)}>{n}<strong>{num(item?.last)}</strong><small>{item?.as_of?percent(item.today)+' · '+date(item.as_of):'Quote unavailable'}</small>{item?.warning&&<small>{item.warning}</small>}</button>;})}</div>
    <State source={indices}/><State source={tape}/>{data && <>
      <div className="ai-breadth"><b>{data.covered} ranked / {data.quoted} quoted</b><span className="ai-up">{data.up} above open</span><span className="ai-down">{data.down} below open</span><span>{data.flat} flat</span></div>
      <Movers rows={all} open={open}/>
      <div className="ai-controls"><label>Filter stocks<input value={filter} onChange={e=>setFilter(e.target.value)}/></label>
        <Select label="Sector" value={group} onChange={setGroup} options={['All sectors',...new Set(all.map(x=>x.sector))].map(x=>[x,x])}/>
        <Select label="Rank" value={direction} onChange={setDirection} options={['Strongest first','Weakest first'].map(x=>[x,x])}/></div>
      <Grid headers={['Stock','Sector','Price','From open','From previous close','Turnover (₹ cr)']} rows={rows.map(x=>[<StockButton ticker={x.symbol} onClick={open}/>, x.sector,price(x.last),percent(x.from_open),percent(x.change),num(x.turnover_cr)])}/>
      <Source data={data}/></>}
  </>;
}

function Sectors({open}) {
  const feed=useData('sectors',60000), [h,setH]=useState('today'), [selected,setSelected]=useState('');
  const detail=useData(selected?'sector?'+query({index:selected}):null,60000), rows=[...(feed.data?.rows||[])].sort((a,b)=>(b[h+'_relative']??-Infinity)-(a[h+'_relative']??-Infinity));
  return <><div className="ai-header"><div><h2>Sector Map</h2><p>Sector returns and their percentage-point lead or lag versus Nifty 50.</p></div>
    <Select label="Horizon" value={h} onChange={setH} options={[['today','Today'],['week','One week'],['month','One month']]}/></div>
    <State source={feed}/>{feed.data && <><p>Nifty 50 benchmark <strong>{percent(feed.data.nifty[h])}</strong></p>
    <div className="ai-sector-map">{rows.map(s=><button key={s.index} aria-pressed={selected===s.index} className={s[h+'_relative']>0?'ahead':s[h+'_relative']<0?'behind':''} onClick={()=>setSelected(s.index)}>
      <b>{s.name}</b><strong>{percent(s[h])}</strong><small>{num(s[h+'_relative'])} pp vs Nifty</small></button>)}</div><Source data={feed.data}/></>}
    {selected && <><h3>{selected} constituents</h3><State source={detail}/>{detail.data &&
      <Grid headers={['Stock','Company','Price','Session change']} rows={detail.data.rows.map(x=>[<StockButton ticker={x.symbol} onClick={open}/>,x.name,price(x.last),percent(x.change)])}/>}</>}
  </>;
}

const aside=()=>null;   // Lines are drawn beside the candles and never stretch the price scale.

function CandleChart({data,layers,showTrades,traps,zones,calls}) {
  const ref=useRef(null);
  useEffect(()=>{
    if(!ref.current || !data?.candles?.length) return;
    const style=getComputedStyle(ref.current), chart=createChart(ref.current,{autoSize:true,height:440,
      layout:{background:{color:style.getPropertyValue('--panel').trim()},textColor:style.getPropertyValue('--muted').trim()},
      grid:{vertLines:{visible:false},horzLines:{color:style.getPropertyValue('--line').trim()}},
      localization:{timeFormatter:t=>date(t*1000)},timeScale:{timeVisible:data.timeframe!=='1d',tickMarkFormatter:t=>new Date(t*1000).toLocaleString('en-IN',
        data.timeframe==='1d'?{timeZone:'Asia/Kolkata',day:'numeric',month:'short'}:{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit',hour12:false})}});
    const bars=chart.addSeries(CandlestickSeries,{upColor:'#159879',downColor:'#dd5265',borderVisible:false,wickUpColor:'#159879',wickDownColor:'#dd5265'});
    bars.setData(data.candles);
    const overlay=data.read?.chart, marks=[], shown=new Set(data.candles.map(b=>b.time));
    if(layers && overlay) {
      (overlay.events||[]).filter(v=>shown.has(v.time)).forEach(v=>marks.push({time:v.time,position:v.dir==='bull'?'belowBar':'aboveBar',shape:'circle',color:v.dir==='bull'?'#16876e':'#d14f67',text:v.type}));
      for(const [collection,name,color] of [[overlay.obs,'OB','#9771c2'],[overlay.fvgs,'FVG','#be8937']]){
        for(const zone of (collection||[]).slice(-3)){
          const begin=zone.confirmed??zone.time, end=data.candles.at(-1).time;
          if(begin>=end || !shown.has(begin)) continue;
          for(const edge of ['lo','hi']){
            const line=chart.addSeries(LineSeries,{color,lineWidth:1,lineStyle:2,title:name,lastValueVisible:false,priceLineVisible:false,autoscaleInfoProvider:aside});
            line.setData([{time:begin,value:zone[edge]},{time:end,value:zone[edge]}]);
          }
        }
      }
      if(overlay.vwap?.length) chart.addSeries(LineSeries,{color:'#4688bb',lineWidth:1,title:'VWAP',priceLineVisible:false}).setData(overlay.vwap);
    }
    const first=data.candles[0].time, extra=data.layers;
    if(zones) drawZones(bars,data.zones);
    if(zones) (extra?.levels||[]).forEach(x=>bars.createPriceLine({price:x.price,color:x.side==='resistance'?'#c43d55':'#12805f',
      lineWidth:x.grade==='Strong'?2:1,lineStyle:x.grade==='Strong'?0:2,axisLabelVisible:true,title:(x.side==='resistance'?'Resistance ':'Support ')+x.touches+'×'}));
    if(traps) (extra?.traps||[]).filter(x=>shown.has(x.time)).forEach(x=>{
      const bull=x.kind==='Bull trap', color=bull?'#c43d55':'#12805f';
      marks.push({time:x.time,position:bull?'aboveBar':'belowBar',shape:bull?'arrowDown':'arrowUp',color,text:x.kind});
      const begin=Math.max(x.level_from,first);
      if(begin<x.time) chart.addSeries(LineSeries,{color,lineWidth:1,lineStyle:1,lastValueVisible:false,priceLineVisible:false,crosshairMarkerVisible:false,autoscaleInfoProvider:aside})
        .setData([{time:begin,value:x.level},{time:x.time,value:x.level}]);
    });
    if(showTrades && data.timeframe==='1d') {
      const dates=new Map(data.candles.map(b=>[new Date(b.time*1000+19800000).toISOString().slice(0,10),b.time]));
      const trades=data.trades||[];
      trades.slice(-4).forEach(t=>{
        const start=dates.get(t.date),end=dates.get(t.end);
        if(!start||!end||end<=start) return;
        for(const [field,color] of [['stop','#cf6373'],['t1','#418c73'],['t2','#36765f']]){
          const line=chart.addSeries(LineSeries,{color,lineWidth:1,lineStyle:2,lastValueVisible:false,priceLineVisible:false});
          line.setData([{time:start,value:t[field]},{time:end,value:t[field]}]);
        }
      });
      trades.forEach(t=>{
        if(dates.has(t.date)) marks.push({time:dates.get(t.date),position:'belowBar',shape:'arrowUp',color:'#159879',text:'Fill '+num(t.entry)});
        if(dates.has(t.end)) marks.push({time:dates.get(t.end),position:'aboveBar',shape:'arrowDown',color:'#987546',text:'Exit '+num(t.exit)});
      });
    }
    if(calls) {
      const rows=data.calls?.rows||[],live=rows.filter(r=>r.state!=='CLOSED'&&r.state!=='MISSED'),open=live.find(r=>!r.weak.length&&!r.fake?.avoid)||live[0];
      rows.filter(r=>shown.has(r.time)).forEach(r=>{const buy=r.side==='BUY',off=r.fake?.avoid;
        marks.push({time:r.time,position:buy?'belowBar':'aboveBar',shape:buy?'arrowUp':'arrowDown',color:off?'#8b93a1':buy?'#0d7f63':'#c4304a',text:off?'Avoid':r.weak.length?r.side[0]:r.side,size:r.weak.length||off?1:2});});
      if(open) for(const [label,value,color] of [['Entry',open.entry,'#4688bb'],['Stop',open.stop,'#c43d55'],['Target 1',open.t1,'#12805f'],['Target 2',open.t2,'#12805f']])
        bars.createPriceLine({price:value,color,lineWidth:2,lineStyle:0,axisLabelVisible:true,title:open.side+' '+label});
    }
    if(marks.length) createSeriesMarkers(bars,marks.sort((a,b)=>a.time-b.time));
    // Recent candles first, so labels can be read. Scroll or zoom out for the older ones.
    // The empty space on the right keeps the level labels off the latest candles.
    const count=data.candles.length;
    chart.timeScale().setVisibleLogicalRange({from:Math.max(0,count-160),to:count+Math.min(22,Math.ceil(count*.15))});
    return ()=>chart.remove();
  },[data,layers,showTrades,traps,zones,calls]);
  return <div className="ai-chart" ref={ref} role="img" aria-label={'Completed candlesticks for '+data.symbol}/>;
}

const day=s=>new Date(s*1000).toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',year:'numeric'});

function TrapsAndLevels({data,daily,points}) {
  const extra=data.layers; if(!extra) return null;
  const unit=points?v=>num(v)+' pts':price, when=daily?day:s=>date(s*1000), recent=[...extra.traps].reverse().slice(0,8);
  return <section aria-label="Traps and key levels"><h3>Smart money traps</h3>
    {extra.waiting.map(w=><p key={w.kind} role="status" className="ai-warning">{w.kind} at {unit(w.level)}. Price broke this level on {when(w.broke_at)}. If it closes back {w.kind.includes('bull')?'below':'above'} within {w.candles_left} more candle{w.candles_left===1?'':'s'}, the breakout has failed.</p>)}
    <Grid headers={['Confirmed','Trap','Level','Reached','Volume','Evidence','Price since']} rows={recent.map(x=>[when(x.time),
      <b className={x.kind==='Bull trap'?'ai-down':'ai-up'}>{x.kind}</b>,unit(x.level),unit(x.extreme),x.volume_ratio==null?'Not available':num(x.volume_ratio)+'× usual',x.grade+' · '+x.score+'/100',percent(x.move_since_pct)])} empty="No failed breakout on these candles."/>
    <p className="muted">A bull trap breaks above resistance, then closes back below it within three candles, leaving late buyers stuck. A bear trap is the opposite at support. This is price and volume evidence; candles cannot show who traded.</p>
    {extra.measured && <p className="muted">{extra.measured}</p>}
    <h3>Strong support and resistance</h3>
    <Grid headers={['Level','Type','Distance','Times price turned here','Last turn','Strength']} rows={extra.levels.map(x=>[unit(x.price),x.side==='resistance'?'Resistance':'Support',percent(x.distance_pct),x.touches,when(x.last_touch),x.grade+' · '+x.strength+'/100'])} empty="No repeated turning price near the current price."/>
  </section>;
}

const states={NEW:'Enter at the next candle',OPEN:'Open',CLOSED:'Closed'};

function Calls({data,daily,points}) {
  const calls=data.calls;if(!calls) return null;
  const unit=points?v=>num(v)+' pts':price,when=daily?day:s=>date(s*1000),over=r=>r.state==='CLOSED'||r.state==='MISSED',open=calls.rows.filter(r=>!over(r)),done=calls.rows.filter(over);
  const at=r=>when(r.known),tone=side=>side==='BUY'?'ai-up':'ai-down',why=r=>r.title+' at '+unit(r.level)+' ('+r.names.join(' + ').toLowerCase()+')';
  const watch=calls.waiting.filter(w=>!w.blocked.length),blocked=calls.waiting.filter(w=>w.blocked.length);
  return <section aria-label="Buy and sell signals" className="ai-calls"><h3>Buy and sell signals</h3>
    {calls.off&&<p role="status" className="ai-warning">{calls.off}</p>}
    {calls.note?<p role="status" className="ai-warning">{calls.note}</p>:<>
    {open.map(r=><article key={r.time+r.side} className={'ai-call '+r.side.toLowerCase()} aria-label={r.side+' signal'}>
      <header><b className={r.fake?.avoid?'muted':tone(r.side)}>{r.fake?.avoid?'AVOID ':''}{r.side} {data.symbol}</b><span>{r.state==='OPEN'?r.result:states[r.state]}{r.weak.length?' · Weak':r.strong?' · Strong':''}</span></header>
      <dl>{[['Entry',r.entry],['Stop loss',r.stop],['Target 1',r.t1],['Target 2',r.t2]].map(([k,v])=><div key={k}><dt>{k}</dt><dd>{unit(v)}</dd></div>)}
        <div><dt>Since entry</dt><dd className={r.move_pct>0?'ai-up':r.move_pct<0?'ai-down':''}>{percent(r.move_pct)}</dd></div></dl>
      <p>{why(r)} · level {r.kind==='TRAP'?'failed':'broken'} {when(r.broke_at)}{r.retest_at?', retest held '+when(r.retest_at):''} · signal {at(r)} · risk {num(r.risk_pct)}%</p>
      {r.weak.length>0&&<p className="ai-warning">Weak, because {r.weak.join('; ')}.</p>}<FakeNote r={r}/></article>)}
    {!open.length&&<p role="status">No open signal on this chart right now.</p>}
    {watch.map(w=><p key={w.side+w.broke_at} role="status" className="ai-warning">Possible {w.side}: price {w.kind==='TRAP'?'failed at':'broke'} {unit(w.level)} on {when(w.broke_at)}. {w.stage==='CONFIRM'?'It is back at the level; a candle closing in that direction gives the signal.':'The signal needs price to come back to this level and hold it.'}</p>)}
    {blocked.map(w=><p key={w.side+w.broke_at} className="muted">A {w.side} at {unit(w.level)} would be weak now: {w.blocked.join('; ')}.</p>)}
    {done.length>0&&<details open><summary>Earlier signals on this chart ({done.length})</summary><Grid headers={['Signal','Time','Setup','Entry','Stop','Target 1','Target 2','How it ended','Result before costs']} rows={done.map(r=>[<b className={r.fake?.avoid?'muted':tone(r.side)}>{r.side}{r.fake?.avoid?' (avoid)':r.weak.length?' (weak)':r.strong?' (strong)':''}</b>,at(r),<>{why(r)}{r.weak.length>0&&<small className="muted"> Weak: {r.weak.join('; ')}.</small>}</>,unit(r.entry),unit(r.stop),unit(r.t1),unit(r.t2),r.result,<span className={r.move_pct>0?'ai-up':r.move_pct<0?'ai-down':''}>{percent(r.move_pct)}</span>])}/></details>}
    <p className="muted">Every retest that holds gives a signal: price breaks a watched level, comes back and holds it, or a breakout fails and its own retest holds. Small arrows marked B or S are weak signals.{calls.held==='same day'&&!points?' It is weak when the share is less than 1.5% up for a BUY or down for a SELL, or NIFTY or the day\u2019s average price is against it. “Strong” means its first fifteen minutes had at least 1.5 times the usual volume.':''} Sell half at target 1 and move the stop to the entry price. {calls.held==='same day'?'After 14:30 signals are weak, because everything is closed by 15:10.':'Signals on this chart are held for days.'}</p></>}
    {calls.tested&&<><Grid headers={['Tested on past data','Signals','Made money','Average per trade after costs','Likely range']} rows={[...calls.tested.rows,...(calls.tested.weak||[]).map(r=>({...r,period:'Weak signals, '+r.period}))].map(r=>[r.period,num(r.trades),r.won+'%',<b className={r.net>0?'ai-up':'ai-down'}>{percent(r.net)}</b>,percent(r.low)+' to '+percent(r.high)])}/>
      <p className="muted">{calls.tested.text}</p></>}
    {calls.fake_check&&<p className="muted">{calls.fake_check}</p>}
  </section>;
}

function Plans({rows,indexPoints=false}) {
  const unit=indexPoints?v=>num(v)+' pts':price;
  return <Grid headers={['Stock','Strategy','State','Entry reference','T1 (2R)','T2 (3R)','Stop','Reason / entry condition']}
    rows={rows.map(x=>[x.symbol,x.strategy,x.state,unit(x.entry),unit(x.t1),unit(x.t2),unit(x.stop),x.basis])} empty="No setup met the rules on the last completed bar."/>;
}

function Company({ticker}) {
  const report=useData('research?'+query({symbol:ticker}));const d=report.data;
  return <><h3>Company research</h3><State source={report}/>{d && <>
    <h4>{d.name}</h4><p>{d.business}</p><p>{d.industry} · P/E {num(d.pe)} · Sector P/E {num(d.sector_pe)}</p>
    {d.score && <details open><summary>Company rule score {num(d.score.total)} / 100 · {d.score.covered_weight}% of rubric weight available</summary>
      <Grid headers={['Factor','Rule score / 10','Weight']} rows={Object.entries(d.score.components).map(([k,v])=>[k,num(v),d.score.weights[k]+'%'])}/></details>}
    <Grid headers={['Quarter','Filing','Income (₹ cr)','Profit (₹ cr)','EPS (₹)']} rows={d.results.map(x=>[x.label,x.kind,num(x.income),num(x.profit),num(x.eps)])} empty="NSE quarterly filings unavailable."/>
    <p>Debt/equity {num(d.balance?.de)} · Reported {d.balance?.as_of||'—'}</p>
    {d.peers?.length>0 && <p>Other {d.peer_industry} constituents · {d.peers.join(', ')}</p>}
    <div className="ai-two">{[['Strengths',d.strengths],['Risks',d.weaknesses]].map(([label,list])=><div key={label}><h4>{label}</h4>{list.length?list.map(v=><p key={v}>{v}</p>):<p className="muted">Insufficient qualifying evidence.</p>}</div>)}</div>
    <Grid headers={['Economic driver','Exposure','3-month move']} rows={d.economy.map(v=>[v.factor,v.effect,percent(v.change)])} empty="No industry driver mapping available."/>
    {d.news?.length>0 && <><h4>News and exchange disclosures</h4><ul>{d.news.map((n,i)=><li key={i}><a href={n.url} rel="noopener noreferrer" target="_blank">{n.title}</a></li>)}</ul></>}
    <p className="ai-source">NSE filings and quotes · Public company, macro and news context · Retrieved {date(d.fetched)}{d.missing?.length?' · Unavailable: '+d.missing.join(', '):''}</p>
  </>}</>;
}

function Research({ticker,setTicker}) {
  const [tf,setTf]=useState(nifty.includes(ticker)?'5m':'1d'),[layers,setLayers]=useState(true),[past,setPast]=useState(true),[note,setNote]=useState(false),[traps,setTraps]=useState(true),[zones,setZones]=useState(true),[calls,setCalls]=useState(true);
  const [strategy,setStrategy]=useState('VCP tightening break'),[exit,setExit]=useState('rr3_40');
  const info=useData('lab'), feed=useData('chart?'+query({symbol:ticker,tf,strategy,exit}),tf==='1d'?0:60000);
  const d=feed.data, rd=d?.read;
  const select=t=>{setTicker(t);setNote(false);setTf(nifty.includes(t)?'5m':'1d');};
  return <><h2>Stock Research</h2><Ticker initial={ticker} onSubmit={select}/>
    <div className="ai-controls"><Select label="Timeframe" value={tf} onChange={setTf} options={[['1m','1 minute'],['3m','3 minutes'],['5m','5 minutes'],['15m','15 minutes'],['60m','1 hour'],['1d','1 day']]}/>
    {tf==='1d' && !nifty.includes(ticker) && info.data && <><Select label="Chart strategy" value={strategy} onChange={setStrategy} options={info.data.strategies.map(x=>[x,x])}/><Select label="Chart exit" value={exit} onChange={setExit} options={Object.entries(info.data.exits)}/></>}
    <label className="ai-check"><input type="checkbox" checked={calls} onChange={e=>setCalls(e.target.checked)}/>Buy and sell signals</label>
    <label className="ai-check"><input type="checkbox" checked={layers} onChange={e=>setLayers(e.target.checked)}/>Structure, gaps and blocks</label>
    <label className="ai-check"><input type="checkbox" checked={traps} onChange={e=>setTraps(e.target.checked)}/>Bull and bear traps</label>
    <label className="ai-check"><input type="checkbox" checked={zones} onChange={e=>setZones(e.target.checked)}/>Support, resistance and buy/sell zones</label>
    {tf==='1d'&&<label className="ai-check"><input type="checkbox" checked={past} onChange={e=>setPast(e.target.checked)}/>Historical fills</label>}</div>
    <State source={feed}/>{d && <><h3>{d.symbol} · {d.timeframe}</h3><CandleChart data={d} layers={layers} showTrades={past} traps={traps} zones={zones} calls={calls}/><Source data={d}/>
      {zones&&(d.zones?.length?<ul className="zone-list" aria-label="Buy and sell zones">{d.zones.map(z=><li key={z.side+z.low} className={z.side==='BUY'?'ai-up':'ai-down'}>{zoneText(z)}</li>)}</ul>:<p className="muted">No open buy or sell zone near the price on this timeframe.</p>)}
      {zones&&d.zones?.length>0&&<Tested line="zones held no more often than any other price (46% against 48%). Use them to place stops, not as a reason to trade."><p>Green bands are buy zones, red bands sell zones. {ZONE_NOTE}</p></Tested>}
      {calls&&<Calls data={d} daily={tf==='1d'} points={nifty.includes(ticker)}/>}
      <TrapsAndLevels data={d} daily={tf==='1d'} points={nifty.includes(ticker)}/>
      {rd && <><p>Structure <b>{rd.bias}</b> · Latest break {rd.structure?.last?.type||'—'} · ATR {num(rd.atr)} · VWAP {num(rd.vwap)}</p>
      <p>Prior high {num(rd.liquidity?.pdh)} · Prior low {num(rd.liquidity?.pdl)} · Sweeps {rd.liquidity?.swept?.join(', ')||'None observed'}</p>
      <details><summary>Structure events and price zones</summary><Grid headers={['Event','Time (IST)']} rows={(rd.events||[]).map(x=>[x.text,x.time])}/>
        <Grid headers={['Zone','Direction','Low','High']} rows={[...(rd.order_blocks||[]).map(x=>['Order block',x]),...(rd.fvgs||[]).map(x=>['Fair-value gap',x])].map(([label,x])=>[label,x.dir>0?'Bullish':'Bearish',price(x.lo),price(x.hi)])}/></details></>}
      {d.strategy_note && <p className="ai-warning">{d.strategy_note}</p>}
      {(tf==='5m'||(tf==='1d'&&!nifty.includes(ticker))) && <><h3>{nifty.includes(ticker)?'Index levels in points':'Latest rule setups'}</h3><Plans indexPoints={nifty.includes(ticker)} rows={d.signals.map(s=>({...s,symbol:ticker}))}/></>}
      {tf==='1d' && !nifty.includes(ticker) && <details><summary>Historical fills for {strategy}</summary><Grid headers={['Entry date','Next open','Stop','T1','T2','Exit date','Exit','Net R']} rows={[...(d.trades||[])].reverse().map(t=>[t.date,price(t.entry),price(t.stop),price(t.t1),price(t.t2),t.end,price(t.exit),num(t.net_r)])}/></details>}
    </>}{!nifty.includes(ticker) && (note?<Company ticker={ticker}/>:<button onClick={()=>setNote(true)}>Load company filings and research</button>)}</>;
}

function Lab() {
  const [scope,setScope]=useState('symbol'),[sym,setSym]=useState('RELIANCE'),[mode,setMode]=useState('rr3_40'),[problem,setProblem]=useState(''),[submitting,setSubmitting]=useState(false);
  const feed=useData('lab',4000), d=feed.data, job=d?.job, report=d?.report, running=job?.state==='Running';
  async function action(cancel=false){
    setSubmitting(true);setProblem('');
    try{await call(cancel?'lab/cancel':'lab',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(cancel?{}:{scope,symbol:sym,exit:mode})});feed.refresh();}
    catch(ex){setProblem(ex.message);}finally{setSubmitting(false);}
  }
  return <><h2>Swing Lab</h2><p>Test the 23 uploaded swing rules on up to five years of completed daily prices. Each entry uses the next available open.</p>
    <State source={feed}/>{d && <>
    <div className="ai-controls"><Select label="Study scope" value={scope} onChange={setScope} options={[['symbol','One stock'],['universe','Current Nifty 500 and F&O stocks']]}/>
    {scope==='symbol'&&<label>Study symbol<input value={sym} onChange={e=>setSym(e.target.value.toUpperCase())} maxLength={25}/></label>}
    <Select label="Exit rule" value={mode} onChange={setMode} options={Object.entries(d.exits)}/>
    <button onClick={()=>action()} disabled={running||submitting}>Run historical study</button>{running&&<button onClick={()=>action(true)}>Cancel study</button>}</div>
    {problem&&<p role="alert">{problem}</p>}
    <p role="status"><b>{job.state}</b>{job.total!=null?' · '+job.processed+' / '+job.total+' stocks · '+job.failed+' unavailable':''}{running&&job.current?' · '+job.current:''} {job.error||job.storage_warning}</p>
    <p className="ai-source">Historical simulation on current constituents. Assumed round-trip costs and slippage {num(d.cost_pct)}%. A stop takes precedence when a bar touches both the stop and target. Results are in-sample and can reflect survivorship bias.</p>
    <details><summary>Show all {d.strategies.length} strategies</summary><p>{d.strategies.join(' · ')}</p></details>
    {report?<><h3>Last completed study</h3><p>{report.symbol||'Nifty 500 and F&O universe'} · {d.exits[report.mode]} · {report.first} to {report.last} · {report.covered}/{report.requested} stocks · Saved {date(report.completed)}</p>
      <Grid headers={['Strategy','Closed trades','Win rate after costs','Mean net R']} rows={report.results.map(r=>[r.strategy,r.trades,percent(r.win_pct),num(r.mean_r)])} empty="No qualifying trades closed during the available history."/>
      <h3>Latest setup radar</h3><Plans rows={report.radar}/>
      <details><summary>VCP performance by stock</summary><Grid headers={['Symbol','Trades','Mean net R']} rows={(report.stock_profile||[]).map(r=>[r.symbol,r.trades,num(r.mean_r)])}/></details>
      {report.failed.length>0&&<details><summary>Stocks with unavailable data ({report.failed.length})</summary><Grid headers={['Symbol','Reason']} rows={report.failed.map(v=>[v.symbol,v.reason])}/></details>}
    </>:<p className="muted">Your first completed study will appear here.</p>}</>}</>;
}

export default function AiDashboard(){
  const [pane,setPane]=useState('Smart Money'),[ticker,setTicker]=useState('RELIANCE');
  const open=s=>{setTicker(s);setPane('Stock Research');};
  return <section className="section ai-dashboard" aria-label="AI Dash board research">
    <nav aria-label="AI Dash board views">{panes.map(p=><button key={p} aria-pressed={p===pane} onClick={()=>setPane(p)}>{p}</button>)}</nav>
    {pane==='Smart Money'?<SmartMoney open={open}/>:pane==='Sector Map'?<Sectors open={open}/>:pane==='Stock Research'?<Research ticker={ticker} setTicker={setTicker}/>:<Lab/>}
  </section>;
}
