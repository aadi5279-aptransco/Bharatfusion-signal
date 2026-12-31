import React,{useEffect,useState} from 'react';
import {Few,Tested} from './compact.jsx';

const n0=v=>Number.isFinite(v)?Math.round(v).toLocaleString('en-IN'):'—';
const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const signed=v=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+'%':'—';
const tone=v=>!Number.isFinite(v)||v===0?'':v>0?'positive-text':'negative-text';
const when=s=>s?new Date(s).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',hour:'numeric',minute:'2-digit'}):'—';

// NSE's 09:08 pre-open list ranked by the buy or sell side waiting near the opening price (the user, 22 Dec 2026),
// with Dhan's order book after 09:15. Not back-tested yet: a watch list.
function Table({title,rows,buy}){
  if(!rows?.length)return <p className="small muted">{title}: none with a clear side.</p>;
  return <div><h4>{title}</h4><Few rows={rows}>{few=><div className="tablewrap"><table aria-label={title}>
    <thead><tr><th>Share</th><th>Opening price</th><th>Waiting near it: buy · sell</th><th>Since the open</th></tr></thead>
    <tbody>{few.map(r=><tr key={r.symbol} title={`All orders ${n0(r.total_buy)} · ${n0(r.total_sell)}${Number.isFinite(r.dhan_buy)?`; Dhan book ${n0(r.dhan_buy)} · ${n0(r.dhan_sell)}`:''}`}>
      <td><b>{r.symbol}</b></td>
      <td>{n2(r.iep)} <span className={tone(r.change)}>{signed(r.change)}</span></td>
      <td className={buy?'positive-text':'negative-text'}>{n0(r.near_buy)} · {n0(r.near_sell)} <span className="small muted">(₹{n2(Math.abs(r.near_net_cr))} cr)</span></td>
      <td className={tone(r.since_iep)}>{Number.isFinite(r.since_iep)?`${signed(r.since_iep)} (now ${n2(r.last)})`:'—'}</td>
    </tr>)}</tbody></table></div>}</Few></div>;
}

export default function PreOpenImbalance({tab='pre-market'}){
  const [d,setD]=useState(null),[error,setError]=useState(''),[all,setAll]=useState(tab==='intraday');
  useEffect(()=>{let alive=true;
    const load=()=>fetch('/api/v1/market-insights/preopen-imbalance',{cache:'no-store'}).then(async r=>{const x=await r.json();if(!r.ok)throw Error(x.note||'Unavailable');return x;})
      .then(x=>{if(alive){setD(x);setError('');}}).catch(x=>alive&&setError(x.message));
    load();const id=setInterval(load,60000);return()=>{alive=false;clearInterval(id);};},[]);
  const side=all?'intraday':'fo';
  return <section className="section top5" aria-label="09:08 pre-open buy and sell side">
    <h3>09:08 pre-open list · where the biggest buy or sell side is waiting <span className="badge warning">watch only</span></h3>
    <Tested line="not yet. NSE keeps no history of it, so the app saves each day's list first."><p>From 09:00 to 09:08 NSE collects orders and fixes each share's opening price (IEP). Ranked by the quantity still waiting on the five price levels around that price: buyers just below it, sellers just above. Point at a row to see all orders and Dhan's order book. "All liquid shares" trade at least ₹10 crore a day.</p>{d?.tested&&<p>{d.tested}</p>}</Tested>
    {error&&<p className="notice warning">{error}</p>}
    {d?.note&&<p className="notice small">{d.note}</p>}
    {d?.day&&<p role="status" className="small muted">List of {d.day}, NSE time {(d.nse_time||'—').split(' ').pop()}{d.followed?' · prices '+when(d.followed):''}</p>}
    {tab==='pre-market'&&<div className="tools dk-tools" role="tablist" aria-label="Shares">{[[false,'F&O shares'],[true,'All liquid shares']].map(([v,label])=><button key={label} type="button" role="tab" aria-selected={all===v} className={'shortlist-chip'+(all===v?' on':'')} onClick={()=>setAll(v)}>{label}</button>)}</div>}
    <Table key={side+'b'} title="Buy side" rows={d?.[side+'_buy']} buy/><Table key={side+'s'} title="Sell side" rows={d?.[side+'_sell']}/>
  </section>;
}
