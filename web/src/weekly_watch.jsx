import React,{useEffect,useState} from 'react';
import {Few,Tested} from './compact.jsx';
import {open as openTab} from './strong_stocks.jsx';

// The weekly watchlist of Swing Trades: Super Trend, EMA 34 band and MACD (server: insights/smart_money/weekly_watch.py). The app makes it from Friday's
// close to the next open, when it runs. Nothing here places an order.
const ok=Number.isFinite;
const num=(v,d=2)=>ok(v)?v.toLocaleString('en-IN',{maximumFractionDigits:d}):'—';
const money=v=>ok(v)?'₹'+num(v):'—';
const signed=v=>ok(v)?(v>0?'+':v<0?'−':'')+Math.abs(v).toFixed(2)+'%':'—';
const tone=v=>!ok(v)||v===0?'':v>0?'positive-text':'negative-text';
const day=s=>s?new Date(s.length>10?s:s+'T00:00:00+05:30').toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',weekday:'short',day:'numeric',month:'short'}):'—';
const STATE={WAITING:['Wait for the entry',''],'IN TRADE':['Bought by the rule','positive'],SELL:['Sell at the next open','warning'],STOP:['SL2 hit','negative'],BAND:['SL1: closed under the band','negative'],TARGET:['Target 3 reached','positive'],
  TIME:['Time over',''],CANCELLED:['Cancelled: the stop came first',''],GAPPED:['Opened too far above the entry',''],EXPIRED:['Entry not reached',''] };
const CHECKS=['Trend','Pullback','Structure','Momentum'];

function Card({r}){
  const waiting=r.state==='WAITING',[word,cls]=STATE[r.state]||[r.state,''],now=r.price??r.close,below=s=>num(100*(1-s/r.entry),1)+'% below';
  return <article className="strong-card" aria-label={r.symbol}>
    <header><div><b className="strong-name">{r.symbol}</b><div className="small muted">{[r.sector,r.fno?'F&O':null,ok(r.rs)?'RS '+r.rs:null].filter(Boolean).join(' · ')}</div></div>
      <div className="strong-score"><span className={'badge '+cls}>{word}</span>{r.first&&<div className="small muted">one of the five nearest to the band</div>}</div></header>
    <dl><div><dt>{waiting?'Buy above':r.entry_day||r.live?'Entry was':'Buy above'}</dt><dd>{money(r.entry)}<div className="small muted">{waiting?`within ${r.left} session${r.left===1?'':'s'}`:r.entry_day?'on '+day(r.entry_day):''}</div></dd></div>
      <div><dt>SL1</dt><dd className="negative-text">{money(r.band)}<div className="small muted">{r.on_band?'day closes below':below(r.band)}</div></dd></div>
      <div><dt>SL2</dt><dd className="negative-text">{money(r.stop)}<div className="small muted">{below(r.stop)}</div></dd></div>
      {[1,2,3].map(k=><div key={k}><dt>Target {k}</dt><dd className="positive-text">{money(r['target'+k])}<div className="small muted">{k}× the risk</div></dd></div>)}
      <div><dt>{ok(r.price)?'Price now':'Close'}</dt><dd>{money(now)}{r.state==='IN TRADE'&&<div className={'small '+tone(now-r.entry)}>{signed(100*(now/r.entry-1))}</div>}</dd></div></dl>
    <p className="small">{r.why.map((w,i)=><React.Fragment key={i}>{i>0&&' · '}<span className="positive-text" aria-hidden="true">✓</span> <b>{CHECKS[i]}:</b> {w}</React.Fragment>)}</p>
    <p className="small"><button type="button" className="link-button" onClick={()=>openTab('Technical Analysis',r.symbol)}>Technical analysis</button> · <button type="button" className="link-button" onClick={()=>openTab('Fundamental Analysis',r.symbol)}>Fundamental report</button></p>
  </article>;
}

export default function WeeklyWatch(){
  const [d,setD]=useState(null),[error,setError]=useState(''),[old,setOld]=useState(false);
  useEffect(()=>{let alive=true,id;const load=()=>fetch('/api/v1/market-insights/weekly-watch',{cache:'no-store'}).then(async r=>{const x=await r.json();if(!r.ok)throw Error(x.error||'The list could not be read');return x;})
      .then(x=>{if(alive){setD(x);setError('');id=setTimeout(load,x.status==='WAITING'?8000:60000);}}).catch(x=>{if(alive){setError(x.message);id=setTimeout(load,30000);}});
    load();return()=>{alive=false;clearTimeout(id);};},[]);
  const rows=d?.rows||[],past=(d?.earlier||[]).flatMap(w=>w.rows),rec=d?.record;
  return <section className="section strong" aria-label="Weekly watchlist">
    <h3>Weekly watchlist <span className="badge warning">watch only</span></h3>
    {error&&<p className="notice warning small" role="alert">{error}</p>}
    {!d&&!error&&<p className="muted">Loading…</p>}
    {d?.note&&<p className="notice small">{d.note}</p>}
    {d&&<><p className="small muted">{d.rule}</p><Tested line={d.line}><p>{d.tested}</p><p>Buy only above the entry, within {d.wait} sessions, and not when it opens more than {d.chase_pct}% above it. SL1: when a day closes under the band, sell at the next open. SL2: sell at once. Held for {d.hold} sessions at most.</p></Tested></>}
    {d?.status==='OK'&&<>
      <p className="small muted" role="status">Made from the prices to {day(d.week)}, followed to {day(d.asof)}{d.live?' and with live prices':''}. The next list is made after the last close of the week, on Friday evening or at the weekend, whenever the app is open; if it is closed then, at the next start.</p>
      <div className="chip-row" role="tablist" aria-label="Lists"><button type="button" role="tab" aria-selected={!old} className={'shortlist-chip'+(old?'':' on')} onClick={()=>setOld(false)}>This list ({rows.length})</button>
        <button type="button" role="tab" aria-selected={old} className={'shortlist-chip'+(old?' on':'')} onClick={()=>setOld(true)}>The {d.earlier.length} lists before ({past.length})</button></div>
      {old?<>{rec&&<p className="small">{rec.trades} finished trades: {rec.won} made money, {signed(rec.avg)} each on average after costs.</p>}<Few rows={past} first={12}>{few=><div className="tablewrap"><table><thead><tr><th>Share</th><th>List of</th><th>Entry</th><th>Exit</th><th>After costs</th><th>How</th></tr></thead>
          <tbody>{few.map((r,i)=><tr key={i}><td><b>{r.symbol}</b></td><td>{day(r.listed)}</td><td>{money(r.entry)}</td><td>{money(r.exit)}</td><td className={tone(r.net)}>{signed(r.net)}</td><td>{(STATE[r.state]||[r.state])[0]}{r.day?', '+day(r.day):''}</td></tr>)}</tbody></table></div>}</Few></>
        :rows.length?<Few rows={rows} first={5}>{few=><div className="strong-cards">{few.map(r=><Card key={r.symbol} r={r}/>)}</div>}</Few>:<p className="empty">No share met all four points that week.</p>}</>}
  </section>;
}
