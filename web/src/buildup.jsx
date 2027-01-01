import React,{useEffect,useState} from 'react';

// Call buildup against put buildup, the OI walls and the plan (server: insights/expiry/buildup.py), at the top of Index
// Options and as the "Smart money" view of the Expiry tool. Watch-only; nothing here places an order.
const n0=v=>Number.isFinite(v)?Math.round(v).toLocaleString('en-IN'):'—';
const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const big=v=>!Number.isFinite(v)?'—':(v>0?'+':v<0?'−':'')+(Math.abs(v)>=1e7?(Math.abs(v)/1e7).toFixed(2)+' Cr':Math.abs(v)>=1e5?(Math.abs(v)/1e5).toFixed(1)+' L':n0(Math.abs(v)));
const time=s=>s?new Date(s).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'}):'—';
const sideTone=s=>s==='BULLISH'?'up':s==='BEARISH'?'down':'flat';
const wallTone=s=>s==='BEING BUILT'?'up':s==='BEING CUT'?'warn':'flat';
const Chip=({t,children})=><span className={'ta-chip '+(t||'flat')}>{children}</span>;

function Bars({w}){
  if(!w)return null;
  const m=Math.max(Math.abs(w.ce_added),Math.abs(w.pe_added),1);
  const bar=(name,v,cls)=><div className="smb-bar"><span>{name}</span><i><b className={cls+(v<0?' cut':'')} style={{width:Math.max(2,100*Math.abs(v)/m)+'%'}}/></i><strong>{big(v)}</strong></div>;
  return <div className="smb-window">
    <div className="small muted">Since {w.since}</div><b className={sideTone(w.side)}>{w.word}{w.ratio&&w.ratio>=1.2?` · ${w.ratio}×`:''}</b>
    {bar('Calls',w.ce_added,'ce')}{bar('Puts',w.pe_added,'pe')}
    <ul className="small xp-list">{Object.entries(w.who||{}).slice(0,4).map(([k,v])=><li key={k}>{k}: {big(v)}</li>)}</ul></div>;
}

export function BuildupCard({b,name}){
  if(!b?.available)return <p className="small ta-tested-warn">{name?name+': ':''}{b?.reason||'No option chain to read.'}</p>;
  const wall=(w,label)=><div className="smb-wall"><span className="small muted">{label}</span><b>{n0(w?.strike)}</b>
    {w&&<><Chip t={wallTone(w.state)}>{w.state}</Chip><small className="muted">OI {big(w.oi).replace('+','')} · today {big(w.oi_chg)}{Number.isFinite(w.hour_chg)?` · last hour ${big(w.hour_chg)}`:''}</small></>}</div>;
  return <article className={'xp-card smb-card '+sideTone(b.side)}>
    <header><div><span className="small muted">WHERE OPTION WRITERS SIT</span><h4>{name} {n2(b.spot)} · {b.buildup}</h4></div>
      <div className="xp-sig"><Chip t={sideTone(b.side)}>{b.side}</Chip><span className="small muted">{b.agree}</span></div>
      <div className="smb-action"><b>{b.action}</b><span className="small muted">watch-only · {b.live?'live':'market closed'}</span></div></header>
    <p className="small">{b.why}</p>
    <div className="smb-row"><Bars w={b.day}/>{b.hour?<Bars w={b.hour}/>:<div className="smb-window small muted">The last-hour reading starts about 20 minutes after the app's first read of the day.</div>}
      <div className="smb-window"><div className="small muted">Support and resistance</div>
        <b>{b.where}</b>{wall(b.resistance,'Resistance (call wall)')}{wall(b.support,'Support (put wall)')}
        {b.pin&&<p className="small warn">Both walls are at {n0(b.pin)}: price tends to stay near it.</p>}</div></div>
    {b.plans?.length>0&&<div className="tablewrap"><table className="ta-table"><thead><tr><th>Plan{b.expiry_day?' (levels only: expiry day)':''}</th><th>Trigger</th><th>Option</th><th>Entry</th><th>SL1</th><th>SL2</th><th>Target 1</th><th>Target 2</th><th>Target 3</th></tr></thead>
      <tbody>{b.plans.map(p=><tr key={p.kind}><td><Chip t={p.option==='CE'?'up':'down'}>{p.option}</Chip> {p.kind==='pullback'?'on a pullback':'on a break'}</td><td className="small">{p.trigger}</td>
        {p.levels?<><td>{n0(p.levels.strike)} {p.option}</td><td><b>₹{n2(p.levels.entry)}</b><div className="small muted">index {n0(p.entry)}</div></td><td className="down"><b>₹{n2(p.levels.sl1??p.levels.stop)}</b></td><td className="down"><b>₹{n2(p.levels.sl2)}</b></td>{p.levels.targets.map((t,i)=><td key={i} className="up"><b>₹{n2(t)}</b></td>)}</>
          :<td colSpan={7} className="small muted">The option price could not be read. Index levels: entry {n0(p.entry)}, stop {n0(p.stop)}, target {n0(p.target)}</td>}</tr>)}</tbody></table>
      <p className="small muted">Option prices expected when the index reaches the entry, from the chain's own volatility. SL1 is never more than 15% of the option price, SL2 never more than 25%. Target 1 is the next wall; 2 and 3 are 1.6 and 2.2 times as far.</p></div>}
    {[...(b.text||[]).slice(b.hour?2:1),...(b.notes||[])].map((x,i)=><p key={i} className="small">• {x}</p>)}
  </article>;
}

export default function Buildup({name='NIFTY'}){
  const [d,setD]=useState(null),[msg,setMsg]=useState('');
  useEffect(()=>{let on=true;const go=()=>fetch('/api/v1/expiry/buildup',{cache:'no-store'}).then(r=>r.json()).then(x=>{if(on){setD(x);setMsg('');}}).catch(()=>on&&setMsg('The app did not answer.'));
    go();const id=setInterval(go,30000);return()=>{on=false;clearInterval(id);};},[]);
  const rows=d?.rows||[],cur=rows.find(r=>r.name===name);
  return <section className="section xp" aria-label="Smart money: call and put buildup">
    <div className="ta-paper-head"><h3>Smart money · call buildup or put buildup, support and resistance</h3>
      <span className="small muted">Open interest near the money on {name}, read every 5 minutes{cur?.built?`, last at ${time(cur.built)}`:''}. No order is placed.</span></div>
    {msg&&<p className="small ta-tested-warn" role="alert">{msg}</p>}
    {d&&!cur&&<p className="muted">{name} has not been read yet.</p>}
    {cur&&<BuildupCard b={cur} name={cur.name}/>}
    {d?.tested&&<p className="small ta-tested-warn">{d.tested.label}</p>}
  </section>;
}
