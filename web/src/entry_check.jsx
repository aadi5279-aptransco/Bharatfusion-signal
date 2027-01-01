import React,{useEffect,useState} from 'react';

// The seven checks before an option entry, for the call and the put side of every index (server: insights/expiry/entry_check.py).
const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const n0=v=>Number.isFinite(v)?Math.round(v).toLocaleString('en-IN'):'—';
const rs=v=>Number.isFinite(v)?'₹'+n2(v):'—';
const time=s=>s?new Date(s).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'}):'—';
const MARK={YES:['yes','✓','backs it'],NO:['no','✗','against it'],WAIT:['wait','•','not yet'],'NO DATA':['none','?','no data']};
const tone=w=>w==='CHECKS MET'?'up':w==='ALMOST'?'warn':w.startsWith('NO ENTRY')?'down':'flat';

// Entry, stop-loss and targets 1 to 3 of one option, always as option prices in rupees.
export function OptionLevels({l,lot}){
  if(!l)return <p className="small muted">The option price could not be read, so there is no entry, stop or target now.</p>;
  return <dl className="ec-levels"><div><dt>{n2(l.strike)} {l.option} · entry</dt><dd>{rs(l.entry)}</dd>{Number.isFinite(l.no_chase)&&<small className="muted">not above {rs(l.no_chase)}</small>}</div>
    <div><dt>SL1{Number.isFinite(l.stop_pct)?` (${l.stop_pct}%)`:''}</dt><dd className="down">{rs(l.sl1??l.stop)}</dd><small className="muted">−{rs(l.risk_per_lot)} a lot of {n0(l.lot||lot)}</small></div>
    {Number.isFinite(l.sl2)&&<div><dt>SL2 ({l.sl2_pct}%)</dt><dd className="down">{rs(l.sl2)}</dd><small className="muted">−{rs(l.risk2_per_lot)} a lot</small></div>}
    {(l.targets||[]).map((t,i)=><div key={i}><dt>Target {i+1}</dt><dd className="up">{rs(t)}</dd>{Number.isFinite(l.reward_per_lot?.[i])&&<small className="muted">{l.reward_per_lot[i]>=0?'+':'−'}{rs(Math.abs(l.reward_per_lot[i]))} a lot</small>}</div>)}</dl>;
}

export function Side({opt,x,lot,need}){
  const l=x.levels;
  return <article className={'ec-side '+(opt==='CE'?'ce':'pe')} aria-label={opt==='CE'?'Call side':'Put side'}>
    <header><h4>{opt==='CE'?'Buy CE (call)':'Buy PE (put)'}</h4><div><span className={'ta-chip '+tone(x.word)}>{x.word}</span> <b>{x.yes} of 7</b></div></header>
    <OptionLevels l={l} lot={lot}/>
    <ol>{x.checks.map(c=>{const [cls,mark,word]=MARK[c.state]||MARK['NO DATA'];
      return <li key={c.name} className={cls}><span className="ec-mark" aria-hidden="true">{mark}</span><div><b>{c.name}</b> <span className="small muted">{word}</span><div className="small">{c.text}</div></div></li>;})}</ol>
    {x.warnings?.length>0&&<div className="ec-warn"><b className="small">Watch out: false breakouts, sweeps and traps</b><ul>{x.warnings.map(w=><li key={w} className="small">{w}</li>)}</ul></div>}
    <p className="small muted">{x.trigger?`Trigger: ${x.trigger}.`:l?'No entry trigger yet. The prices show what an entry now would mean.':''}{Number.isFinite(l?.index_points)?` The stop is about ${n0(l.index_points)} index points away.`:''}{x.yes>=need?'':` At least ${need} checks must back a side, with none against it.`}</p>
  </article>;
}

export default function EntryCheck({name='NIFTY',levelsOnly=false}){
  const [d,setD]=useState(null),[msg,setMsg]=useState('');
  useEffect(()=>{let on=true;const go=()=>fetch('/api/v1/expiry/entry-check',{cache:'no-store'}).then(r=>r.json()).then(x=>{if(on){setD(x);setMsg('');}}).catch(()=>on&&setMsg('The app did not answer.'));
    go();const id=setInterval(go,30000);return()=>{on=false;clearInterval(id);};},[]);
  const rows=d?.rows||[],cur=rows.find(r=>r.name===name);
  // ATM premium: the option prices of both sides only.
  if(levelsOnly)return <section className="section ec" aria-label="ATM option prices"><h3>ATM option prices of {name} · CE and PE</h3>{msg&&<p className="notice warning small" role="alert">{msg}</p>}
    {cur?.available?<><p role="status" className="small muted">{n2(cur.spot)} · expiry {cur.expiry} · read {time(cur.built)}{cur.market==='LIVE'?'':' (market closed)'}</p><div className="ec-sides">{['CE','PE'].map(o=><article key={o} className={'ec-side '+o.toLowerCase()}><header><h4>{o==='CE'?'Buy CE (call)':'Buy PE (put)'}</h4></header><OptionLevels l={cur.sides[o].levels} lot={cur.lot}/><p className="small muted">{cur.sides[o].trigger?`Trigger: ${cur.sides[o].trigger}.`:'No entry trigger yet.'} {cur.sides[o].yes} of 7 checks back it.</p></article>)}</div><p className="small muted">What an entry now would cost and risk. It is not a signal: enter only when the plan at the top says CONFIRMED.</p></>:<p className="muted">{cur?.reason||'Reading…'}</p>}</section>;
  return <section className="section ec" aria-label="Seven checks before an entry">
    <h3>Seven checks before an entry <span className="badge warning">{d?.tested?.watch===false?'passed its test':'watch only'}</span></h3>
    <p className="small muted">Market direction, option chain, FII and PRO, price action, volume, volatility and the risk plan, read every 5 minutes for the call and the put side of {name}.</p>
    {msg&&<p className="notice warning small" role="alert">{msg}</p>}
    {cur&&(cur.available?<><p role="status" className="small">{cur.name} {n2(cur.spot)} · expiry {cur.expiry} · read {time(cur.built)}{cur.market==='LIVE'?'':' (market closed)'}{cur.better?` · the ${cur.better} side has more checks behind it`:' · neither side leads'}</p>
      <div className="ec-sides"><Side opt="CE" x={cur.sides.CE} lot={cur.lot} need={d.need}/><Side opt="PE" x={cur.sides.PE} lot={cur.lot} need={d.need}/></div></>:<p className="notice small">{cur.name}: {cur.reason}</p>)}
    {d?.stop_rule&&<p className="small muted">{d.stop_rule}</p>}
    {d?.tested?.text&&<p className="small notice warning">{d.tested.text}</p>}
    <p className="small muted">A checklist from public prices, open interest and NSE reports, not advice and not a win probability. No order is ever placed by the app.</p>
  </section>;
}
