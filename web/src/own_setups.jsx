import React,{useEffect,useState} from 'react';
import {Few,Tested} from './compact.jsx';
import {open as openTab} from './strong_stocks.jsx';

// The user's own strategies (server: insights/smart_money/own_setups.py): inside candle and 9-21 EMA pullback on Swing Trades, the Bollinger squeeze on
// Positional. SL1 is the stop of the rule as written, SL2 the wider one that did better in the test. Nothing here places an order.
const ok=Number.isFinite;
const num=(v,d=2)=>ok(v)?v.toLocaleString('en-IN',{maximumFractionDigits:d}):'—';
const money=v=>ok(v)?'₹'+num(v):'—';
const signed=v=>ok(v)?(v>0?'+':v<0?'−':'')+Math.abs(v).toFixed(2)+'%':'—';
const tone=v=>!ok(v)||v===0?'':v>0?'positive-text':'negative-text';
const day=s=>s?new Date(s+'T00:00:00+05:30').toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short'}):'—';
const GROUPS=[['wait','Can still be bought',r=>r.state==='WAITING'],['open','Already bought by the rule',r=>r.state==='IN TRADE'],['done','Finished this week',r=>!['WAITING','IN TRADE'].includes(r.state)]];
const END={STOP:'Stop-loss hit',TIME:'Time over',CANCELLED:'Cancelled: the stop came first',GAPPED:'Opened too far above the entry'};

function Card({r,title}){
  const waiting=r.state==='WAITING',below=(e,s)=>ok(s)?num(100*(1-s/e),1)+'% below':'';
  return <article className="strong-card" aria-label={r.symbol}>
    <header><div><b className="strong-name">{r.symbol}</b><div className="small muted">{[r.sector,r.fno?'F&O':null,ok(r.rs)?'RS '+r.rs:null].filter(Boolean).join(' · ')}</div></div>
      <div className="strong-score">{r.better?<span className="badge positive">passes the stricter check</span>:<span className="badge">rule as written</span>}</div></header>
    <dl><div><dt>{waiting?'Buy above':'Entry was'}</dt><dd>{money(r.entry)}<div className="small muted">{waiting?`within ${r.left} session${r.left===1?'':'s'}`:r.entry_day?'on '+day(r.entry_day):'today'}</div></dd></div>
      <div><dt>SL1</dt><dd className="negative-text">{money(r.stop)}<div className="small muted">{below(r.entry,r.stop)}</div></dd></div>
      <div><dt>SL2, wider</dt><dd className="negative-text">{money(r.wide)}<div className="small muted">{below(r.entry,r.wide)}</div></dd></div>
      {[1,2,3].map(k=><div key={k}><dt>Target {k}</dt><dd className="positive-text">{money(r['target'+k])}<div className="small muted">{k}× the risk</div></dd></div>)}
      <div><dt>{ok(r.price)?'Price now':'Close'}</dt><dd>{money(r.price??r.close)}{!waiting&&<div className={'small '+tone((r.price??r.close)-r.entry)}>{signed(100*((r.price??r.close)/r.entry-1))}</div>}</dd></div>
      {ok(r.pb)&&<div><dt>Price to book</dt><dd>{num(r.pb)}</dd></div>}</dl>
    <p className="small">{title} on {day(r.listed)}: {r.why.join(' · ')}{r.setup==='squeeze'&&!ok(r.pb)?' · price to book not read yet':''}</p>
    <p className="small"><button type="button" className="link-button" onClick={()=>openTab('Technical Analysis',r.symbol)}>Technical analysis</button> · <button type="button" className="link-button" onClick={()=>openTab('Fundamental Analysis',r.symbol)}>Fundamental report</button></p>
  </article>;
}

export default function OwnSetups({tab,setup}){
  const [d,setD]=useState(null),[error,setError]=useState(''),[picked,setPicked]=useState('');
  useEffect(()=>{let alive=true,id;const load=()=>fetch('/api/v1/market-insights/own-setups/'+tab,{cache:'no-store'}).then(async r=>{const x=await r.json();if(!r.ok)throw Error(x.error||'The list could not be read');return x;})
      .then(x=>{if(alive){setD(x);setError('');id=setTimeout(load,x.status==='WAITING'?8000:60000);}}).catch(x=>{if(alive){setError(x.message);id=setTimeout(load,30000);}});
    load();return()=>{alive=false;clearTimeout(id);};},[tab]);
  const s=d?.setups?.find(x=>x.key===setup),rows=(d?.rows||[]).filter(r=>r.setup===setup);
  const group=picked||(GROUPS.find(g=>rows.some(g[2]))||GROUPS[0])[0],shown=rows.filter(GROUPS.find(g=>g[0]===group)[2]);
  return <section className="section strong" aria-label={s?.title||'Your strategy'}>
    <h3>{s?.title||'Your strategy'} <span className="badge warning">watch only</span></h3>
    {error&&<p className="notice warning small" role="alert">{error}</p>}
    {!d&&!error&&<p className="muted">Loading…</p>}
    {d?.note&&<p className="notice small">{d.note}</p>}
    {s&&<><p className="small muted">{s.rule}</p><Tested line={s.line}><p>{s.tested}</p><p>"Passes the stricter check": {s.better}. Buy only above the entry, within {d.wait} sessions, and not when it opens more than {d.chase_pct}% above it. Held for {s.hold} sessions at most.</p></Tested></>}
    {d?.status==='OK'&&<>
      <p className="small muted" role="status">Signals to {day(d.asof)}{d.live?', with live prices':''}</p>
      <div className="chip-row" role="tablist" aria-label="Signals">{GROUPS.map(([k,label,f])=><button key={k} type="button" role="tab" aria-selected={group===k} className={'shortlist-chip'+(group===k?' on':'')} onClick={()=>setPicked(k)}>{label} ({rows.filter(f).length})</button>)}</div>
      {!shown.length?<p className="empty">None right now.</p>:group==='done'?<Few rows={shown} first={10}>{few=><div className="tablewrap"><table><thead><tr><th>Share</th><th>Signal</th><th>Entry</th><th>Exit</th><th>After costs</th><th>How</th></tr></thead>
          <tbody>{few.map((r,i)=><tr key={i}><td><b>{r.symbol}</b></td><td>{day(r.listed)}</td><td>{money(r.entry)}</td><td>{money(r.exit)}</td><td className={tone(r.net)}>{signed(r.net)}</td><td>{END[r.state]||r.state}{r.day?', '+day(r.day):''}</td></tr>)}</tbody></table></div>}</Few>
        :<Few rows={shown} first={4}>{few=><div className="strong-cards">{few.map(r=><Card key={r.symbol+r.listed} r={r} title={s?.title}/>)}</div>}</Few>}</>}
  </section>;
}
