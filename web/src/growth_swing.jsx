import React,{useEffect,useState} from 'react';
import {Tested} from './compact.jsx';
import {open as openTab} from './strong_stocks.jsx';

// Positional: setups of companies whose sales growth is speeding up (server: insights/smart_money/growth_swing.py). Nothing here places an order.
const ok=Number.isFinite;
const num=(v,d=2)=>ok(v)?v.toLocaleString('en-IN',{maximumFractionDigits:d}):'—';
const money=v=>ok(v)?'₹'+num(v):'—';
const signed=(v,d=1)=>ok(v)?(v>0?'+':v<0?'−':'')+Math.abs(v).toLocaleString('en-IN',{maximumFractionDigits:d})+'%':'—';
const tone=v=>!ok(v)||v===0?'':v>0?'positive-text':'negative-text';
const day=s=>s?new Date(s+'T00:00:00+05:30').toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short'}):'—';
const END={TARGET:'Target reached',STOP:'Stop-loss hit',TIME:'20 sessions over'};
const GROUPS=[['near','Near breakout',r=>r.setup==='near'],['wait','Other setups to buy',r=>r.setup!=='near'&&r.state==='WAITING'],['open','Other setups, already moving',r=>r.setup!=='near'&&r.state==='IN TRADE'],['done','Finished this week',null]];
const FEW=4;

function Card({r}){
  const [more,setMore]=useState(false),g=r.growth||{},[,avg,won]=r.did?.LATER||[],[,before]=r.did?.EARLIER||[],in_=r.state==='IN TRADE',now=r.price??r.last??r.close;
  return <article className="strong-card" aria-label={r.symbol}>
    <header><div><b className="strong-name">{r.symbol}</b><div className="small muted">{[r.sector||r.name,r.fno?'F&O':null,r.strong?'also in Strong stocks above':null].filter(Boolean).join(' · ')}</div></div>
      <div className="strong-score"><span className={'badge '+(in_?'':'positive')}>{in_?'already bought by the rule':'can still be bought'}</span></div></header>
    <p className="small"><b>{r.title}</b>{r.others.length?<span className="muted"> · also {r.others.slice(0,2).join(', ')}{r.others.length>2?` and ${r.others.length-2} more`:''}</span>:null}</p>
    <dl>
      <div><dt>{in_?'Entry was':'Buy above'}</dt><dd>{money(r.buy)}<div className="small muted">{in_?(r.entry_day?'on '+day(r.entry_day):'today'):`within ${r.left} session${r.left===1?'':'s'}`}</div></dd></div>
      <div><dt>Stop-loss</dt><dd className="negative-text">{money(r.stop)}<div className="small muted">{num(r.risk_pct,1)}% below</div></dd></div>
      {[1,2,3].map(k=><div key={k}><dt>Target {k}</dt><dd className="positive-text">{money(r['target'+k])}<div className="small muted">{k}× the risk</div></dd></div>)}
      <div><dt>{ok(r.price)?'Price now':'Close'}</dt><dd>{money(now)}{in_&&ok(now)?<div className={'small '+tone(now-r.buy)}>{signed(100*(now/r.buy-1))}</div>:null}</dd></div>
      <div><dt>Sales growth, TTM</dt><dd className="positive-text">{signed(g.sales_ttm)}<div className="small muted">3 years: {signed(g.sales3)} a year</div></dd></div>
      <div><dt>TTM net profit</dt><dd>₹{num(g.profit_ttm,0)} cr<div className={'small '+tone(g.profit_growth)}>{ok(g.profit_growth)?signed(g.profit_growth)+' on a year ago':'change not known'}</div></dd></div></dl>
    {r.guide?.headline&&<p className="small">{r.guide.headline}</p>}
    <button type="button" className="strong-more" aria-expanded={more} aria-label={(more?'Hide':'Show')+' the details of '+r.symbol} onClick={()=>setMore(!more)}>{more?'Hide details':'Show details'}</button>
    {more&&<div className="strong-detail"><ul className="small">{(r.guide?.steps||[]).map((s,i)=><li key={i}>{s}</li>)}</ul>
      <p className="small">This setup on growing companies in the test: {signed(before,2)} a trade to Nov 2025, {signed(avg,2)} in the year after ({won}% won).</p>
      <p className="small">RS rating {num(r.rs,0)} of 99 (strength against other shares).</p>
      {r.others.length>2?<p className="small">Setups on this share: {[r.title,...r.others].join(', ')}.</p>:null}
      {r.risk_notes?.length?<p className="small muted">To know: {r.risk_notes.join('; ')}.</p>:null}{r.lists?.length?<p className="small muted">Also on: {r.lists.join(', ')}</p>:null}
      <p className="small muted">Figures to {g.quarter}; page read {r.read}.</p>
      <p className="small"><button type="button" className="link-button" onClick={()=>openTab('Fundamental Analysis',r.symbol)}>Full fundamental report</button> · <button type="button" className="link-button" onClick={()=>openTab('Technical Analysis',r.symbol)}>Technical analysis</button></p></div>}
  </article>;
}

function Chartink({lines}){
  const [copied,setCopied]=useState(0);
  const copy=async(text,k)=>{try{await navigator.clipboard.writeText(text);setCopied(k);}catch{setCopied(-k);}};
  return <details className="small"><summary>Run the same query on Chartink</summary>
    <p>Chartink does not allow other programs to show its results, so the app works the query out from the company pages it keeps. To see Chartink's own list, open its screener, paste line 1 into <b>Magic filters</b> and press the arrow, then do the same with line 2.</p>
    <ol className="growth-query">{lines.map((t,i)=><li key={i}><code>{t}</code> <button type="button" className="theme-btn" onClick={()=>copy(t,i+1)}>{copied===i+1?'Copied':'Copy line '+(i+1)}</button>{copied===-(i+1)?<span className="muted"> Select the text and press Ctrl + C.</span>:null}</li>)}</ol>
    <p><a href="https://chartink.com/screener/" target="_blank" rel="noopener noreferrer">Open the Chartink screener</a></p></details>;
}

export default function GrowthSwing(){
  const [d,setD]=useState(null),[error,setError]=useState(''),[picked,setPicked]=useState(''),[all,setAll]=useState(false);
  useEffect(()=>{let alive=true,id;const load=()=>fetch('/api/v1/market-insights/growth-swing',{cache:'no-store'}).then(async r=>{const x=await r.json();if(!r.ok)throw Error(x.error||'The growth list could not be read');return x;})
      .then(x=>{if(alive){setD(x);setError('');id=setTimeout(load,x.status==='WAITING'?10000:60000);}}).catch(x=>{if(alive){setError(x.message);id=setTimeout(load,30000);}});
    load();return()=>{alive=false;clearTimeout(id);};},[]);
  const rows=d?.rows||[],count=k=>k==='done'?(d?.done||[]).length:rows.filter(GROUPS.find(g=>g[0]===k)[2]).length;
  const group=picked||(GROUPS.find(g=>g[2]&&rows.some(g[2]))||GROUPS[0])[0],test=GROUPS.find(g=>g[0]===group)[2],shown=test?rows.filter(test):[];
  return <section className="section strong growth" aria-label="Growing faster: TTM sales growth">
    <h3>Growing faster · TTM sales growth <span className="badge warning">watch only</span></h3>
    <p className="small muted">TTM sales growth above the 3-year rate, TTM net profit, and one of our buy setups now. Held for up to {d?.hold||20} sessions.</p>
    {error&&<p className="notice warning small" role="alert">{error}</p>}
    {!d&&!error&&<p className="muted">Loading…</p>}
    {d?.note&&<p className="notice small">{d.note}</p>}
    {d?.status==='OK'&&<>
      <Tested line="all setups together lost about 1% a trade in the last year; Near breakout alone held up. Watch only."><p>{d.tested}</p>
        <p>How the rule works: buy only above the entry, within {d.wait} sessions, and not when it opens more than {d.chase_pct}% above it. Sell at the stop-loss, or at the close of the {d.hold}th session. That was the tested exit; the targets are for taking part of the profit.</p></Tested>
      <p className="small muted" role="status">Setups to {day(d.asof)}{d.live?', live prices':''} · {d.passing} of {d.measured} companies pass the growth query{d.waiting?` · ${d.waiting} still to be read`:''}{d.reading_note?' · '+d.reading_note:''}</p>
      <div className="chip-row" role="tablist" aria-label="Setups">{GROUPS.map(([k,label])=><button key={k} type="button" role="tab" aria-selected={group===k} className={'shortlist-chip'+(group===k?' on':'')} onClick={()=>{setPicked(k);setAll(false);}}>{label} ({count(k)})</button>)}</div>
      {group==='done'?((d.done||[]).length?<div className="tablewrap"><table aria-label="Finished this week"><thead><tr><th>Share</th><th>Setup</th><th>Entry</th><th>Exit</th><th>Result after costs</th><th>How</th></tr></thead>
          <tbody>{(all?d.done:d.done.slice(0,12)).map((r,i)=><tr key={i}><td><b>{r.symbol}</b></td><td>{r.title}</td><td>{money(r.entry)}</td><td>{money(r.exit)}</td><td className={tone(r.net)}>{signed(r.net,2)}</td><td>{END[r.state]}, {day(r.day)}</td></tr>)}</tbody></table></div>:<p className="empty">None this week.</p>)
        :shown.length?<div className="strong-cards">{(all?shown:shown.slice(0,FEW)).map(r=><Card key={r.symbol} r={r}/>)}</div>:<p className="empty">None right now.</p>}
      {(group==='done'?(d.done||[]).length>12:shown.length>FEW)&&<button type="button" className="triple-more" onClick={()=>setAll(!all)}>{all?'Show fewer':'Show all '+(group==='done'?d.done.length:shown.length)}</button>}
      <Chartink lines={d.chartink}/></>}
  </section>;
}
