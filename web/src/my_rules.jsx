import React,{useEffect,useState} from 'react';
import {Few,Tested} from './compact.jsx';
import {open as openTab} from './strong_stocks.jsx';

// The user's own rules (2 January 2027) lead Swing Trades, Positional and Multibagger (server: insights/my_rules.py). Nothing here places an order.
const ok=Number.isFinite;
const num=(v,d=2)=>ok(v)?v.toLocaleString('en-IN',{maximumFractionDigits:d}):'—';
const money=v=>ok(v)?'₹'+num(v):'—';
const signed=(v,d=1)=>ok(v)?(v>0?'+':v<0?'−':'')+num(Math.abs(v),d)+'%':'—';
const tone=v=>!ok(v)||v===0?'':v>0?'positive-text':'negative-text';
const day=s=>s==='today'?'today':s?new Date(s+'T00:00:00+05:30').toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short'}):'—';
const TITLE={swing:'By your swing rules · strong shares making a base',positional:'By your investing rules · rising now',multibagger:'By your investing rules · to hold for years'};
const RULES={swing:['Growing sales','Buy out of a base','SL at most 8%','Trail the SL','Only strong shares'],
  invest:['Growing','Not cyclical or commodity','Not popular','Low debt','High ROE for 10 years','Cash above 80% of profit, 10 years','P/E under 30']};
const TAB={swing:'Swing Trades',positional:'Positional',multibagger:'Multibagger'};

function Links({symbol}){
  return <p className="small"><button type="button" className="link-button" onClick={()=>openTab('Fundamental Analysis',symbol)}>Report and hold check</button> · <button type="button" className="link-button" onClick={()=>openTab('Technical Analysis',symbol)}>Technical analysis</button></p>;
}
const Row=({k,v,sub,cls})=><div><dt>{k}</dt><dd className={cls||''}>{v}{sub?<div className="small muted">{sub}</div>:null}</dd></div>;

function Base({r}){
  const inside=r.state==='IN TRADE',moved=inside&&r.now_stop>r.stop;
  return <article className="strong-card" aria-label={r.symbol}>
    <header><div><b className="strong-name">{r.symbol}</b><div className="small muted">{[r.sector,r.fno?'F&O':null].filter(Boolean).join(' · ')}</div></div>
      <div className="strong-score"><span className={'badge '+(inside?'':'positive')}>{inside?'bought by the rule':'in its base'}</span></div></header>
    <dl>
      {inside?<Row k="Entry was" v={money(r.entry)} sub={day(r.entry_day)}/>:<Row k="Buy above" v={money(r.high)} sub={`${ok(r.away)?num(r.away,1)+'% away · ':''}${r.left} session${r.left===1?'':'s'} left`}/>}
      <Row k={moved?'SL now (trailed)':'SL'} v={money(r.now_stop)} sub={moved?`first SL was ${money(r.stop)}`:`${num(r.risk_pct,1)}% below`} cls="negative-text"/>
      {[1,2,3].map(k=><Row key={k} k={'Target '+k} v={money(r['target'+k])} sub={k+'× the risk'} cls="positive-text"/>)}
      <Row k={ok(r.price)?'Price now':'Close'} v={money(r.price??r.close)} sub={inside?<span className={tone(r.gain)}>{signed(r.gain)}</span>:null}/></dl>
    <p className="small">{r.step}</p>
    <p className="small muted">{r.sales} · RS rating {num(r.rs,0)} · 60-session base, {num(r.depth,0)}% deep, found on {day(r.listed)}</p><Links symbol={r.symbol}/>
  </article>;
}

function Company({x,plan}){
  const [show,setShow]=useState(false);
  return <article className="strong-card" aria-label={x.symbol}>
    <header><div><b className="strong-name">{x.symbol}</b><div className="small muted">{[x.sector,x.fno?'F&O':null].filter(Boolean).join(' · ')}</div></div>
      <div className="strong-score"><b>{x.met}<span className="small muted"> of {x.of}</span></b><div className="small muted">rules met</div></div></header>
    <dl>{plan?<><Row k="Buy between" v={`${money(x.entry)} – ${money(x.entry_high)}`}/><Row k="SL" v={money(x.stop)} sub={ok(x.risk_pct)?x.risk_pct+'% below':''} cls="negative-text"/>
      {[1,2,3].map(k=><Row key={k} k={'Target '+k} v={money(x['target'+k])} sub={k+'× the risk'} cls="positive-text"/>)}</>:null}
      <Row k="ROE, 10 years" v={ok(x.roe)?num(x.roe,0)+'%':'—'}/><Row k="Growth a year" v={signed(x.profit3,0)} sub={`profit · sales ${signed(x.sales3,0)}`}/><Row k="P/E" v={num(x.pe,1)}/><Row k="Close" v={money(x.close)} sub={<span className={tone(x.change)}>{signed(x.change)}</span>}/></dl>
    {x.missed.length?<p className="small"><b className="strong-mid">Narrowly missed:</b> {x.missed[0]}</p>:<p className="small"><b className="strong-yes">Meets every rule.</b></p>}
    {!plan&&ok(x.above200)?<p className="small muted">{x.above200<0?`${num(Math.abs(x.above200),0)}% under its 200-day average: shares like this did worse in both test periods. Waiting for a close above it is the careful way.`:`${num(x.above200,0)}% above its 200-day average.`}</p>:null}
    <button type="button" className="strong-more" aria-expanded={show} aria-label={(show?'Hide':'Show')+' the rules for '+x.symbol} onClick={()=>setShow(!show)}>{show?'Hide rules':'Show rules'}</button>
    {show&&<div className="strong-detail"><ul className="strong-checks">{x.checks.map(c=><li key={c.key} className={c.ok===true?'yes':c.ok===false?'no':'open'}><span aria-hidden="true">{c.ok===true?'✓':c.ok===false?'✗':'?'}</span> {c.check}{c.text?<span className="muted"> · {c.text}</span>:null}</li>)}</ul>
      <p className="small muted">Year to {x.year} · page read {day(x.read)}{x.since?.day?` · on this list since ${day(x.since.day)}${ok(x.since.change)?', '+signed(x.since.change):''}`:''}</p></div>}
    <Links symbol={x.symbol}/>
  </article>;
}

const Test=({t,heads})=><Tested line={t.line}><p>{t.text}</p><div className="tablewrap"><table><thead><tr>{heads.map(h=><th key={h}>{h}</th>)}</tr></thead>
  <tbody>{t.rows.map(r=><tr key={r.name}><td>{r.name}</td><td>{r.met}</td><td>{r.missed}</td><td>{r.said}</td></tr>)}</tbody></table></div></Tested>;

export default function MyRules({tab}){
  const [d,setD]=useState(null),[error,setError]=useState('');
  useEffect(()=>{let alive=true,id;const load=()=>fetch('/api/v1/market-insights/my-rules/'+tab,{cache:'no-store'}).then(async r=>{const x=await r.json();if(!r.ok)throw Error(x.error||'The list could not be read');return x;})
      .then(x=>{if(alive){setD(x);setError('');id=setTimeout(load,x.status==='WAITING'?10000:60000);}}).catch(x=>{if(alive){setError(x.message);id=setTimeout(load,30000);}});
    load();return()=>{alive=false;clearTimeout(id);};},[tab]);
  const swing=tab==='swing',rows=d?.rows||[],buy=rows.filter(r=>r.state==='WAITING'),held=rows.filter(r=>r.state==='IN TRADE');
  return <section className="section strong my-rules" aria-label={TITLE[tab]}>
    <h3>{TITLE[tab]} <span className="badge warning">watch only</span></h3>
    <p className="small muted">{(swing?RULES.swing:RULES.invest).join(' · ')}</p>
    {d?.tested&&<Test t={d.tested} heads={swing?['Per trade after costs','To Nov 2025','The year after','Read as']:['Rule','Met: first | second year','Not met','Read as']}/>}
    {error&&<p className="notice warning small" role="alert">{error}</p>}{!d&&!error&&<p className="muted">Loading…</p>}{d?.note&&<p className="notice">{d.note}</p>}
    {d?.status==='OK'&&<>
      <p role="status" className="small muted">Prices to {day(d.asof)}{d.live?', live now':''} · {swing?`${buy.length} waiting in a base, ${held.length} bought by the rule${d.slow?`, ${d.slow} left out because their sales do not grow`:''}${d.unread?`, ${d.unread} whose sales are not read yet`:''}`
        :`${d.all} of ${d.read} companies read meet every rule, ${d.met-d.all} miss one narrowly${d.waiting?` · ${d.waiting} more are read in the background`:''}`}{d.reading_note?' · '+d.reading_note:''}</p>
      {swing?<>{buy.length?<Few rows={buy} first={4}>{few=><div className="strong-cards">{few.map(r=><Base key={r.symbol+r.listed} r={r}/>)}</div>}</Few>:<p className="empty">No strong share with growing sales is waiting in a base.</p>}
          {held.length?<><h4>Bought by the rule: where the SL is now</h4><Few rows={held} first={2}>{few=><div className="strong-cards">{few.map(r=><Base key={r.symbol+r.listed} r={r}/>)}</div>}</Few></>:null}
          {d.done?.length?<details className="small"><summary>Finished in the last sessions ({d.done.length})</summary><ul>{d.done.map(x=><li key={x.symbol+x.day}>{x.symbol}: {x.state==='STOP'?'SL hit':'time over'} {day(x.day)}, {money(x.entry)} to {money(x.exit)}, <span className={tone(x.net)}>{signed(x.net)} after costs</span></li>)}</ul></details>:null}</>
        :rows.length?<Few rows={rows} first={4}>{few=><div className="strong-cards">{few.map(x=><Company key={x.symbol} x={x} plan={tab==='positional'}/>)}</div>}</Few>:<p className="empty">No company read so far meets the rules here.</p>}
      {d.other?.length?<p className="small muted">Also meet these rules, shown once on their own tab: {d.other.map(o=>`${o.symbol} (${TAB[o.tab]})`).join(', ')}</p>:null}</>}
  </section>;
}
