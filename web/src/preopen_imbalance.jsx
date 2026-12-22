import React,{useEffect,useState} from 'react';

const n0=v=>Number.isFinite(v)?Math.round(v).toLocaleString('en-IN'):'—';
const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const signed=v=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+'%':'—';
const tone=v=>!Number.isFinite(v)||v===0?'':v>0?'positive-text':'negative-text';
const when=s=>s?new Date(s).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',hour:'numeric',minute:'2-digit'}):'—';

// NSE's 09:08 pre-open list ranked by the buy or sell side waiting near the opening price (the user, 22 Dec 2026),
// with Dhan's order book after 09:15. Not back-tested yet: a watch list.
function Table({title,rows,buy}){
  if(!rows?.length)return <p className="small muted">{title}: none with a clear side.</p>;
  return <div className="table-wrap"><h4>{title}</h4><table className="data-table">
    <thead><tr><th>Share</th><th>Opening price (IEP)</th><th>Near the price: buy · sell</th><th>All orders: buy · sell</th><th>Dhan book now: buy · sell</th><th>Since the open</th></tr></thead>
    <tbody>{rows.map(r=><tr key={r.symbol}>
      <td><b>{r.symbol}</b>{r.fno?<span className="small muted"> F&amp;O</span>:null}</td>
      <td>{n2(r.iep)} <span className={tone(r.change)}>{signed(r.change)}</span></td>
      <td className={buy?'positive-text':'negative-text'}>{n0(r.near_buy)} · {n0(r.near_sell)} <span className="small muted">(₹{n2(Math.abs(r.near_net_cr))} cr)</span></td>
      <td className="small">{n0(r.total_buy)} · {n0(r.total_sell)}</td>
      <td className="small">{Number.isFinite(r.dhan_buy)?`${n0(r.dhan_buy)} · ${n0(r.dhan_sell)}`:'after 09:15'}</td>
      <td className={tone(r.since_iep)}>{Number.isFinite(r.since_iep)?`${signed(r.since_iep)} (now ${n2(r.last)})`:'—'}</td>
    </tr>)}</tbody></table></div>;
}

export default function PreOpenImbalance({tab='pre-market'}){
  const [d,setD]=useState(null),[error,setError]=useState('');
  useEffect(()=>{let alive=true;
    const load=()=>fetch('/api/v1/market-insights/preopen-imbalance',{cache:'no-store'}).then(async r=>{const x=await r.json();if(!r.ok)throw Error(x.note||'Unavailable');return x;})
      .then(x=>{if(alive){setD(x);setError('');}}).catch(x=>alive&&setError(x.message));
    load();const id=setInterval(load,60000);return()=>{alive=false;clearInterval(id);};},[]);
  const fo=tab!=='intraday',intra=tab!=='fno';
  return <section className="section top5" aria-label="09:08 pre-open buy and sell side">
    <h3>09:08 pre-open list · where the biggest buy or sell side is waiting</h3>
    <p className="small muted">From 09:00 to 09:08 NSE collects orders and fixes each share's opening price (IEP). Ranked by the quantity still waiting on
      the five price levels around that price: buyers just below it, sellers just above. All orders are shown too, but they include orders far
      from the price. After 09:15 Dhan's order book is added and each share is followed. Intraday: shares trading at least ₹10 crore a day.</p>
    {error&&<p className="notice warning">{error}</p>}
    {d?.note&&<p className="notice small">{d.note}</p>}
    {d?.day&&<p role="status" className="small">List of {d.day} · NSE time {d.nse_time||'—'} · read {when(d.built)}{d.followed?' · Dhan book '+when(d.followed):''} · {d.counted?.fo??'—'} F&amp;O and {d.counted?.liquid??'—'} liquid shares · {d.days_saved||0} days saved for testing</p>}
    {fo&&<><Table title="F&O shares · buy side" rows={d?.fo_buy} buy/><Table title="F&O shares · sell side" rows={d?.fo_sell}/></>}
    {intra&&<><Table title="Intraday shares · buy side" rows={d?.intraday_buy} buy/><Table title="Intraday shares · sell side" rows={d?.intraday_sell}/></>}
    {d?.tested&&<p className="notice warning small">{d.tested}</p>}
  </section>;
}
