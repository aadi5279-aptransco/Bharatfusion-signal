import React,{useEffect,useState} from 'react';
import {Side} from './entry_check.jsx';

// The F&O shares most likely to make a big move today (server: insights/fno_movers.py), at the top of F&O Stocks.
const ok=Number.isFinite;
const n2=v=>ok(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const n0=v=>ok(v)?Math.round(v).toLocaleString('en-IN'):'—';
const rs=v=>ok(v)?'₹'+n2(v):'—';
const pc=(v,d=1)=>ok(v)?(v>0?'+':'')+v.toFixed(d)+'%':'—';
const tone=v=>!ok(v)||v===0?'':v>0?'positive-text':'negative-text';
const time=s=>s?new Date(s).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'}):'—';

function Card({x,i}){
  const [show,setShow]=useState(false);
  const o=x.option,c=o?.check?.available?o.check:null,side=x.side||c?.better,s=side&&c?c.sides[side]:null,l=s?.levels,f=x.future;
  return <article className={'strong-card '+(x.side==='CE'?'buy':x.side==='PE'?'sell':'')} aria-label={x.symbol}>
    <header><div><b className="strong-name">{i+1}. {x.symbol}</b> {x.side?<b className={x.side==='CE'?'positive-text':'negative-text'}>leans {x.side}</b>:<b className="muted">no clear side</b>}
        <div className="small muted">{f?`${f.label} · futures ${pc(f.price_pct)}, open interest ${pc(f.oi_pct)}`:'futures build-up not read yet'}</div></div>
      <div className="strong-score"><b>{x.score.toFixed(1)}</b><div className="small muted">move score</div></div></header>
    <dl><div><dt>Price</dt><dd>{rs(x.price)}<div className={'small '+tone(x.change)}>{pc(x.change,2)}</div></dd></div>
      <div><dt>Volume</dt><dd>{ok(x.rvol)?x.rvol.toFixed(1)+'×':'—'}<div className="small muted">of usual</div></dd></div>
      <div><dt>Move still likely</dt><dd>{ok(x.left)?'about '+x.left+'%':'—'}<div className="small muted">high to low; usual day {n2(x.usual)}%</div></dd></div>
      {l&&<><div><dt>{n2(l.strike)} {l.option}, entry</dt><dd>{rs(l.entry)}</dd></div><div><dt>Stop-loss{ok(l.stop_pct)?` (${l.stop_pct}%)`:''}</dt><dd className="negative-text">{rs(l.stop)}</dd></div>
        <div><dt>Target 1</dt><dd className="positive-text">{rs(l.targets?.[0])}</dd></div><div><dt>Target 2</dt><dd className="positive-text">{rs(l.targets?.[1])}</dd></div></>}
      {s&&<div><dt>Checks</dt><dd>{s.yes} of 7<div className="small muted">{s.word.toLowerCase()}</div></dd></div>}</dl>
    {!o&&<p className="small muted">{x.option_note}</p>}
    <p className="small">{x.why.length?x.why.join(' · '):'The five readings do not agree on a side.'}{x.against.length?<span className="muted"> · Against: {x.against.join(', ')}</span>:null}</p>
    {x.limit&&<p className="small notice warning"><b>Do not enter now.</b> {x.limit}</p>}
    {s?.warnings?.length>0&&<p className="small notice warning">{s.warnings[0]}</p>}
    {c&&<button type="button" className="strong-more" aria-expanded={show} onClick={()=>setShow(!show)}>{show?'Hide':'Show'} all checks, traps and option activity</button>}
    {show&&c&&<div className="strong-detail"><div className="ec-sides"><Side opt="CE" x={c.sides.CE} lot={o.lot} need={6}/><Side opt="PE" x={c.sides.PE} lot={o.lot} need={6}/></div>
      <p className="small">Option chain of {o.expiry}, read {time(o.built)} · put-call ratio {n2(o.pcr)} · support {n0(o.support)} · resistance {n0(o.resistance)}</p>
      {o.unusual.length>0&&<><b className="small">Unusual option activity</b><ul className="small">{o.unusual.map((u,k)=><li key={k}><b>{n2(u.strike)} {u.side}</b>: {(u.why||[]).join(', ')}{u.position?` · ${u.position}`:''}</li>)}</ul></>}
      {o.divergences.length>0&&<><b className="small">Divergence</b><ul className="small">{o.divergences.map((d,k)=><li key={k}>{d.indicator} ({d.timeframe}): {d.type}{d.implication?' — '+d.implication:''}</li>)}</ul></>}</div>}
  </article>;
}

export default function FnoMovers(){
  const [d,setD]=useState(null),[msg,setMsg]=useState('');
  useEffect(()=>{let on=true;const go=()=>fetch('/api/v1/market-insights/fno-movers',{cache:'no-store'}).then(async r=>{const x=await r.json();if(!r.ok)throw Error(x.error);return x;}).then(x=>{if(on){setD(x);setMsg('');}}).catch(x=>on&&setMsg(x.message||'The app did not answer.'));
    go();const id=setInterval(go,30000);return()=>{on=false;clearInterval(id);};},[]);
  return <section className="section strong" aria-label="Big movers">
    <h3>Big movers · F&O shares likely to make a strong move today <span className="badge positive">move size passed its test</span> <span className="badge warning">CE or PE: a lean</span></h3>
    <p className="small muted">Every F&O share is ranked every 2 minutes by its usual day's range and by how much more it is trading than usual. CE or PE follows futures build-up, VWAP, strength against the market, the institutional footprint and the daily trend.</p>
    {msg&&<p className="notice warning small" role="alert">{msg}</p>}
    {d&&<p role="status" className="small">{d.status==='LIVE'?`Live · ${time(d.checked)}`:'Waiting for the first quote round (from 09:20 on trading days)'} · futures: {d.futures||'not read yet'}{d.futures_at?` (${time(d.futures_at)})`:''}</p>}
    {d?.rows?.length>0&&<div className="strong-cards">{d.rows.map((x,i)=><Card key={x.symbol} x={x} i={i}/>)}</div>}
    {d?.picks?.length>0&&<details className="strong-record" open={d.day!==d.today}><summary>{d.day===d.today?"Today's":'The '+d.day} lists: how far each share moved after it was listed</summary>
      <div className="tablewrap"><table><thead><tr><th>Share</th><th>Listed</th><th>Leaned</th><th>Price then</th><th>Moved, high to low</th><th>Now</th></tr></thead><tbody>{d.picks.map(p=><tr key={p.symbol}><td><b>{p.symbol}</b></td><td>{time(p.at)}</td><td>{p.side||'—'}</td><td>{rs(p.entry)}</td><td>{pc(p.moved)}</td><td className={tone(p.result)}>{pc(p.result,2)}</td></tr>)}</tbody></table></div></details>}
    <p className="small notice warning">{d?.tested?.text}</p>
    <p className="small muted">Research from public prices, volume and open interest, not advice. Institutional activity is inferred, it does not prove who traded. No order is ever placed by the app.</p>
  </section>;
}
