import React,{useEffect,useState} from 'react';
import {Tested} from './compact.jsx';
import Guide from './trade_guide.jsx';

const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const money=v=>Number.isFinite(v)?'₹'+n2(v):'—';
const signed=(v,unit='%')=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+unit:'—';
const tone=v=>!Number.isFinite(v)||v===0?'':v>0?'positive-text':'negative-text';
const when=s=>s?new Date(s).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',hour:'numeric',minute:'2-digit'}):'—';
const STATE={WAITING:'Waiting for the break (until 11:15)','NO BREAK':'No break by 11:15: no trade','IN TRADE':'In trade',TARGET:'Target hit',
  STOP:'Stop hit',CLOSED:'Closed at 15:15',GAPPED:'Opened too far past the level: no trade'};

// The two reads of the same footprints: 09:30 (first look, the user's 21 Dec 2026 request: big moves can come by 09:40) and
// 09:40 (second look). Each has the trade chosen for it in opening_study.py.
const READS={
  '09:30':{title:'Top 5 at 09:30 · first look',minutes:'first 15 minutes',stop:'Stop loss (the 09:30 VWAP)',two:true},
  '09:40':{title:'Top 5 at 09:40 · second look',minutes:'first 25 minutes',stop:'Stop loss (other side of the range)',two:false},
};

function Pick({x,rank,at,fno}){
  const buy=x.side==='BUY',r=READS[at];
  const result=Number.isFinite(x.net)?<span className={tone(x.net)}>{signed(x.net)} after costs</span>:null;
  return <article className={'top5-card '+(buy?'top5-buy':'top5-sell')} aria-label={`${rank}. ${x.symbol} ${x.side}`}>
    <div className="top5-head"><span className="top5-rank">#{rank}</span><b className="top5-symbol">{x.symbol}</b>
      <b className={buy?'positive-text':'negative-text'}>{buy?'BUY above':'SELL below'} {money(x.entry)}</b>
      <span className="small muted">volume {n2(x.rvol)}× usual · {signed(x.change)} at {at}</span></div>
    {x.skip?<p className="small sm-weak">{x.skip}</p>:
    <dl className="top5-levels">
      <div><dt>Entry (break of the 09:15–{at} range)</dt><dd>{money(x.entry)}</dd></div>
      <div><dt>{r.stop}</dt><dd>{money(x.stop)} <span className="small muted">({n2(x.risk_pct)}%)</span></dd></div>
      <div><dt>Target 1 · 1R{r.two?' (reference only)':' (tested exit)'}</dt><dd className={r.two?'':'positive-text'}>{money(x.target1)}</dd></div>
      <div><dt>Target 2 · 2R{r.two?' (tested exit)':' (reference only)'}</dt><dd className={r.two?'positive-text':''}>{money(x.target2)}</dd></div>
    </dl>}
    <p className="small" role="status"><b>Now:</b> {STATE[x.state]||x.state||'—'}{x.at?' · '+x.at:''}{Number.isFinite(x.price)&&x.state!=='WAITING'?' at '+money(x.price):''}{result?<> · {result}</>:null}{Number.isFinite(x.last)?' · last '+money(x.last):''}</p>
    <details className="small"><summary>Why, and what to do next</summary><p className="small"><b>Footprints:</b> {(x.why||[]).join(', ')} · steady volume {Math.round(100*(x.persist||0))}% of 5-minute bars · VWAP {money(x.vwap)} · heavy-volume price {money(x.node)}</p>
      {fno&&!x.skip&&<p className="small"><b>Stock option:</b> {buy?'a CE':'a PE'} near the money moves with the share, but only the share trade was tested; take it only on the same break, and exit it at the share's stop or target.</p>}
      <Guide g={x.guide} open/></details>
  </article>;
}

function Read({d,at,fno,fnoKnown}){
  const r=READS[at],all=d?.picks||[];
  const picks=fno?all.filter(x=>x.fno):all;
  const wide=(d?.wide||[]),watch=(d?.watch||[]);
  return <div className="top5-read">
    <h4>{r.title}</h4>
    {d?.note&&<p className="notice small">{d.note}</p>}
    {d?.day&&<p role="status" className="small muted">List of {d.day} · built {when(d.built)}{d.late?` (the app started late: the ${r.minutes} were read from the candles; a share that was busy at ${at} but quiet later may be missing)`:''}{d.followed?' · followed '+when(d.followed):''}</p>}
    {fno&&!fnoKnown&&<p className="notice warning small">The list of shares with stock options could not be read from Dhan just now, so no pick is marked F&amp;O.</p>}
    {d?.day&&!picks.length&&<p className="empty">{fno&&all.length?`The ${at} picks today are not F&O shares; see the Intraday tab.`:
      wide.length?`No share met every rule at ${at}: the busy shares with a clear footprint had no tested stop (too wide, or the VWAP on the wrong side).`:
      `No share had 3 times its usual volume with a clear footprint at ${at}.`} No picks.</p>}
    <div className="top5-grid">{picks.map((x,i)=><Pick key={x.symbol} x={x} rank={i+1} at={at} fno={fno}/>)}</div>
 {!fno&&(wide.length>0||watch.length>0)&&<details className="small"><summary>Other busy shares, without a trade</summary>
    {wide.length>0&&<p className="small muted">Clear footprint but no tested stop: {wide.map(w=>`${w.symbol} ${w.side} (${n2(w.rvol)}×${Number.isFinite(w.risk_pct)?`, stop ${n2(w.risk_pct)}% away`:', VWAP on the wrong side'})`).join(' · ')}</p>}
    {watch.length>0&&<p className="small muted">Also busy at {at} but without a clear lean: {watch.map(w=>`${w.symbol} (${n2(w.rvol)}×, ${signed(w.change)})`).join(' · ')}</p>}</details>}
  </div>;
}

export default function OpeningTop5({tab='intraday'}){
  const [data,setData]=useState(null),[error,setError]=useState('');
  useEffect(()=>{let alive=true;
    const load=()=>fetch('/api/v1/market-insights/opening-top5',{cache:'no-store'}).then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.note||'Unavailable');return d;})
      .then(d=>{if(alive){setData(d);setError('');}}).catch(x=>alive&&setError(x.message));
    load();const id=setInterval(load,60000);return()=>{alive=false;clearInterval(id);};},[]);
  const fno=tab==='fno';
  return <section className="section top5" aria-label={fno?'F&O shares where big money came in by 09:30 and 09:40':'Top 5 at 09:30 and 09:40'}>
    <h3>{fno?'F&O shares where institutions and big money came in · 09:30 and 09:40':'Where institutions and big money came in · Top 5 at 09:30 and 09:40'}</h3>
    <Tested line="their moves were about 1.45 times the usual, and trading only a break of the opening range made a little in both periods, not yet proven. Enter only on the break, by 11:15."><p>The app checks the 300 most traded NSE shares and reads the first minutes of the busiest: volume against usual for the time of day,
      steady volume bar after bar (how VWAP and TWAP algorithms split a large order), the price holding above or below VWAP, buyers or sellers closing each minute,
      heavy volume absorbed near the low or high, and strength against the average share. A pick needs volume at least 3 times usual and three of four signs
      agreeing. <b>First look at 09:30</b> (the first 15 minutes), so big moves that start by 09:40 are not missed; <b>second look at 09:40</b> (the first 25
      minutes). <b>Enter only if the price breaks the opening range in the listed direction by 11:15;</b> exit at the stop, at the tested target, or at 15:15.
      {fno?' Only shares with stock options are shown here; the Intraday tab has every pick.':''}</p>
      {data?.early?.tested&&<p><b>09:30:</b> {data.early.tested}</p>}{data?.tested&&<p><b>09:40:</b> {data.tested}</p>}</Tested>
    {error&&<p className="notice warning">{error}</p>}
    <Read d={data?.early} at="09:30" fno={fno} fnoKnown={data?.fno_known}/>
    <Read d={data} at="09:40" fno={fno} fnoKnown={data?.fno_known}/>
  </section>;
}
