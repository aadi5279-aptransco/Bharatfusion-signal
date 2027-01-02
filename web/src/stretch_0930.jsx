import React,{useEffect,useState} from 'react';
import {Tested} from './compact.jsx';

const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const money=v=>Number.isFinite(v)?'₹'+n2(v):'—';
const signed=(v,unit='%')=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+unit:'—';
const tone=v=>!Number.isFinite(v)||v===0?'':v>0?'positive-text':'negative-text';
const when=s=>s?new Date(s).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',hour:'numeric',minute:'2-digit'}):'—';

// The user's rule (21 Dec 2026): by 09:30, SELL shares 25% or more above their 20-day average and BUY those 25% or more
// below it. Back-tested in stretch_study.py (results.STRETCH) before it was shown; the plan is the one that was tested.
export default function Stretch0930({tab='intraday'}){
  const [data,setData]=useState(null),[error,setError]=useState('');
  useEffect(()=>{let alive=true;
    const load=()=>fetch('/api/v1/market-insights/stretch-0930',{cache:'no-store'}).then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.note||'Unavailable');return d;})
      .then(d=>{if(alive){setData(d);setError('');}}).catch(x=>alive&&setError(x.message));
    load();const id=setInterval(load,60000);return()=>{alive=false;clearInterval(id);};},[]);
  const fno=tab==='fno';
  const rows=(data?.rows||[]).filter(x=>!fno||x.fno);
  const stuck=rows.filter(x=>x.circuit==='DO NOT TRADE').length;
  return <section className="section top5" aria-label="Stretched 25% from the 20-day average at 09:30">
    <h3>Stretched {data?.stretch||25}% from the 20-day average · 09:30{fno?' · F&O shares':''}</h3>
    <Tested line="made money after costs in both periods (+0.65% and +0.39% a trade). SELLs won 57 to 59%, BUYs did not. In at 09:30, out at the close, no stop tested."><p>At 09:30 every NSE share trading at least 10 crore a day is checked against the average of its last 20 closes.
      <b> 25% or more above it: SELL; 25% or more below it: BUY</b> — a stretch that far tends to give some of it back during the day. The tested plan:
      in at the 09:30 price, out at the close. No stop was tested; if you use one, it is your own. A share within 1% of a circuit limit at 09:30 is marked <b>DO NOT TRADE</b>:
      you may not be able to get in or out.</p>{data?.tested&&<p>{data.tested}</p>}</Tested>
    {error&&<p className="notice warning">{error}</p>}
    {data?.note&&<p className="notice small">{data.note}</p>}
    {fno&&data&&!data.fno_known&&<p className="notice warning small">The list of shares with stock options could not be read from Dhan just now.</p>}
    {data?.day&&<p role="status" className="small muted">List of {data.day} · built {when(data.built)}{data.late?' (the app started after 09:40: the prices are from then, not 09:30)':''}{data.followed?' · followed '+when(data.followed):''}{data.closed?' · closed for the day':''}</p>}
    {data?.day&&!rows.length&&<p className="empty">{fno&&(data.rows||[]).length?'No F&O share is stretched that far today; see the Intraday tab.':'No share is 25% or more away from its 20-day average at 09:30 today.'}</p>}
    {stuck>0&&<p className="notice warning small">{stuck===rows.length?(stuck===1?'The only share':'All '+stuck+' shares')+' here '+(stuck===1?'is':'are'):stuck+' of '+rows.length+(stuck===1?' shares is':' shares are')} at or near a circuit limit: do not trade {stuck===1?'it':'them'}.</p>}
    {rows.length>0&&<div className="tablewrap"><table className="data-table">
      <thead><tr><th>Share</th><th>Signal</th><th>From the 20-day average</th><th>09:30 price</th><th>20-day average</th><th>Now</th><th>Circuit</th><th>Result after costs</th><th></th></tr></thead>
      <tbody>{rows.map(x=>{const no=x.circuit==='DO NOT TRADE';return <tr key={x.symbol} className={no?'stretch-stuck':''}>
        <td><b>{x.symbol}</b></td>
        <td className={no?'':x.side==='BUY'?'positive-text':'negative-text'}>{no?<><b className="stretch-no">DO NOT TRADE</b><div className="small muted">was {x.side}</div></>:<b>{x.side}</b>}</td>
        <td className={x.stretch>0?'positive-text':'negative-text'}>{signed(x.stretch)}</td>
        <td>{money(x.entry)}</td><td>{money(x.ma20)}</td><td>{money(x.last)}</td>
        <td className="small stretch-circuit">{x.circuit&&x.circuit!=='OK'&&<b className={no?'stretch-no':'stretch-near'}>{no?'⛔ ':'⚠ '}</b>}{x.circuit_text||'—'}{x.locked_now&&!no?<div className="stretch-no"><b>Locked at its circuit now: you may not be able to exit.</b></div>:null}</td>
        <td className={tone(x.net)}>{no?<span className="muted">not traded</span>:signed(x.net)}</td>
        <td className="small muted">{x.fno?'F&O':x.side==='SELL'?'not F&O *':''}</td>
      </tr>;})}</tbody></table></div>}
    {rows.some(x=>!x.fno&&x.side==='SELL')&&<p className="small muted">* Not an F&amp;O share: selling it intraday may not be allowed (trade-to-trade series). Check with your broker.</p>}
    {!fno&&data?.more>0&&<p className="small muted">{data.more} more stretched shares are not shown (the {(data.rows||[]).length} furthest are).</p>}
  </section>;
}
