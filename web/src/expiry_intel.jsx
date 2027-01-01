import React,{useEffect,useState} from 'react';

// The six engines of the Expiry tool (server: insights/expiry/intel.py): one decision for an index, Crude Oil or an F&O share, the core chain step by step, the
// levels as option prices, and the limits the user set. Read-only; nothing here places an order.
const API='/api/v1/expiry';
const ok=Number.isFinite;
const n2=v=>ok(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const n0=v=>ok(v)?Math.round(v).toLocaleString('en-IN'):'—';
const rs=v=>ok(v)?'₹'+n2(v):'—';
const r0=v=>ok(v)?(v<0?'−':'')+'₹'+Math.abs(Math.round(v)).toLocaleString('en-IN'):'—';
const pc=(v,d=1)=>ok(v)?(v>0?'+':v<0?'−':'')+Math.abs(v).toFixed(d)+'%':'—';
const time=s=>s?new Date(s).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'}):'—';
const day=s=>s?new Date(s+'T00:00:00+05:30').toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',year:'numeric'}):'—';
const tone=s=>s==='CE'?'up':s==='PE'?'down':'flat';
const call=async(url,body)=>{const r=await fetch(url,body===undefined?{cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const d=await r.json();if(!r.ok)throw Error(d.error||'The app did not answer');return d;};
const MARK={YES:['✓','up','yes'],NO:['✕','down','no'],'NO DATA':['–','muted','not known']};
const RULE='A candidate needs 70 of 100 points and four of the six steps, with nothing against it.';

const Score=({side,v,lead})=><div className={'xi-score '+(lead?'on':'')}><span>{side} score</span><b className={lead?tone(side):''}>{v}</b><i className="xp-bar"><i style={{width:v+'%'}} className={v>=70?'up':v>=60?'warn':''}/></i></div>;

function Steps({core,of}){
  return <ol className="xi-steps" aria-label="Core signal, step by step">{core.map(x=>{const [m,t,w]=MARK[x.state];return <li key={x.name}><b className={t} aria-label={w}>{m}</b><div><strong>{x.name}</strong><div className="small muted">{x.text}</div></div></li>;})}</ol>;
}

function Levels({x}){
  const l=x.levels,c=x.contract,s=x.size;
  return <><div className="ta-levels">
      <div><span>Entry, {c.symbol}</span><b>{rs(l.entry)}</b><small>not above {rs(l.no_chase)}</small></div>
      <div className="stop"><span>SL1</span><b>{rs(l.sl1??l.stop)}</b><small>{r0(l.risk_per_lot)} a lot</small></div>
      {ok(l.sl2)&&<div className="stop"><span>SL2</span><b>{rs(l.sl2)}</b><small>{r0(l.risk2_per_lot)} a lot</small></div>}
      {l.targets.map((t,i)=><div key={i} className="target"><span>Target {i+1}</span><b>{rs(t)}</b><small>{l.rr_net?.[i]} to 1 after costs</small></div>)}</div>
    <p className="small muted">{l.trigger}. The setup fails at {x.name} {n2(l.underlying_stop)}. Price of {time(x.quote_at)}, bid {n2(c.bid)}, ask {n2(c.ask)}; buying and selling again costs about {r0(x.slippage?.rupees)} a lot in spread ({x.slippage?.pct??'—'}%). Lot {c.lot||'not loaded yet'}.</p>
    {s&&<p className={'small '+(s.lots?'':'warn')}><b>Your size:</b> {s.text}{s.lots?`, about ${r0(s.needs)} to buy`:''}.</p>}</>;
}

function Engines({x}){
  return <div className="tablewrap"><table className="ta-table xi-engines"><thead><tr><th>Engine</th><th>CE</th><th>PE</th><th>For and against a {x.side}</th></tr></thead><tbody>{x.engines.map(e=>{const p=e[x.side];return <tr key={e.key}>
    <td><b>{e.name}</b></td><td>{e.CE.points} / {e.max}</td><td>{e.PE.points} / {e.max}</td>
    <td className="small">{p.pro.map((t,i)=><div key={'p'+i}><b className="up">＋</b> {t}</div>)}{p.con.map((t,i)=><div key={'c'+i}><b className="down">−</b> {t}</div>)}{p.missing.map((t,i)=><div key={'m'+i} className="muted">not available: {t}</div>)}</td></tr>;})}</tbody></table></div>;
}

function Contracts({x}){
  return <div className="tablewrap"><table className="ta-table"><thead><tr><th>Strike</th><th>Quality</th><th>Price</th><th>Spread</th><th>Delta</th><th>Decay a day</th><th>IV</th><th/></tr></thead><tbody>{x.contracts.map(c=><tr key={c.strike} className={c.strike===x.contract.strike?'xp-atm':''}>
    <td><b>{n0(c.strike)} {c.option}</b><div className="small muted">{c.where}</div></td><td><b>{c.quality}</b> / 100</td><td>{rs(c.premium)}</td><td>{ok(c.spread_pct)?c.spread_pct+'%':'—'}</td><td>{n2(c.delta)}</td><td>{ok(c.theta_pct)?c.theta_pct+'%':'—'}</td><td>{ok(c.iv)?n2(c.iv)+'%':'—'}</td>
    <td className="small">{c.refused.length?<span className="warn">{c.refused.join(', ')}</span>:c.strike===x.contract.strike?'chosen':''}</td></tr>)}</tbody></table></div>;
}

export function RiskForm({risk,onSaved}){
  const [f,setF]=useState(null),[msg,setMsg]=useState('');
  const v=f||{capital:risk.capital??'',trade_pct:risk.trade_pct,day_pct:risk.day_pct,max_trades:risk.max_trades,pause_minutes:risk.pause_minutes};
  const set=k=>ev=>setF({...v,[k]:ev.target.value});
  const save=async ev=>{ev.preventDefault();setMsg('');try{const d=await call(API+'/risk',v);setF(null);setMsg('Saved on this PC.');onSaved?.(d);}catch(x){setMsg(x.message);}};
  const box=(k,label,unit)=><label className="small">{label}<span><input inputMode="decimal" value={v[k]} onChange={set(k)} size={k==='capital'?12:5}/>{unit}</span></label>;
  return <form className="xi-risk" onSubmit={save}>
    {box('capital','Your trading capital','₹')}{box('trade_pct','Risk a trade','%')}{box('day_pct','Loss allowed a day','%')}{box('max_trades','Trades a day','')}{box('pause_minutes','Pause after two losses','minutes')}
    <button type="submit" className="refresh-btn">Save</button>
    <p className="small muted">{msg&&<b>{msg} </b>}Today on paper: {r0(risk.today.net)} from {risk.today.trades} trade{risk.today.trades===1?'':'s'}. When a limit is reached the tool says NO TRADE. The lots are rounded down; a score of 70 to 79 gets half the size.</p></form>;
}

export function Intel({x,market,busy,paper,onRisk}){
  const [open,setOpen]=useState('');
  if(!x?.available)return <p className="small ta-tested-warn">DATA UNAVAILABLE: {x?.reason||'not read yet'}</p>;
  const buy=x.decision!=='NO TRADE',cand=x.candidate,best=x.scores[x.side],b=x.breadth;
  const folds=[['engines','How the points were given'],['contracts','Compare the strikes'],b&&['breadth','Breadth and sectors'],['risk','Your limits']].filter(Boolean);
  return <article className={'xp-card xi '+(buy?tone(x.side):'flat')}>
    <header><div><span className="small muted">{x.expiry_type} expiry {day(x.expiry)}{x.expiry_day?' · today':''}{x.phase?` · ${x.phase.name.toLowerCase()}`:''}</span>
        <h4>{buy?(x.kind==='share'?`${x.decision} candidate`:`${x.decision} confirmed`):'NO TRADE'} <small className="muted">{x.name}</small></h4></div>
      <div className="xi-scores"><Score side="CE" v={x.scores.CE} lead={x.side==='CE'}/><Score side="PE" v={x.scores.PE} lead={x.side==='PE'}/></div></header>
    <p className="xi-why">{buy?<><b>{x.band}.</b> {best} points and {x.steps[x.side]} of 6 steps{x.kind==='share'?', nothing against it. Not tested on shares: paper trade only':', and the plan of the four tools agrees'}.</>:<>{x.side} leads with {best} points and {x.steps[x.side]} of 6 steps. {x.gates[0]?<><b>Why not:</b> {x.gates[0]}.</>:RULE}</>}</p>
    {x.gates.length>1&&<details className="small"><summary>{x.gates.length-1} more reason{x.gates.length>2?'s':''} against a trade now</summary><ul className="xp-list">{x.gates.slice(1).map((g,i)=><li key={i}>{g}</li>)}</ul></details>}
    <h5>CORE SIGNAL FOR A {x.side}</h5><Steps core={x.core}/>
    {x.levels?<Levels x={x}/>:<p className="small muted">No entry, stop or targets yet: they come with the entry trigger.</p>}
    {cand&&<div className="ta-paper-row"><button type="button" className="refresh-btn" disabled={busy||market!=='LIVE'||!x.contract.lot} onClick={paper}>Paper trade 1 lot</button><span className="small muted">A paper record only. No order is placed.</span></div>}
    <div className="xp-grid"><section><h5>SPEAKS FOR IT</h5>{x.pro.length?<ul className="small xp-list">{x.pro.map((t,i)=><li key={i}>{t}</li>)}</ul>:<p className="small muted">Nothing clear.</p>}</section>
      <section><h5>SPEAKS AGAINST IT</h5>{x.con.length?<ul className="small xp-list">{x.con.map((t,i)=><li key={i}>{t}</li>)}</ul>:<p className="small muted">Nothing found.</p>}</section></div>
    <p className="small"><b>Market regime: {x.regime.name.toLowerCase()}</b> ({x.regime.why.join('; ')}). <span className="muted">{x.regime.facts.join(' · ')}</span></p>
    {x.kind==='share'&&<p className="small muted">Options on shares are settled by delivery of the shares: be out before the expiry day.</p>}
    {x.missing.length>0&&<p className="small muted">Not available now, so not counted: {x.missing.join(', ')}.</p>}
    <div className="dk-tools">{folds.map(([k,l])=><button key={k} type="button" className={'shortlist-chip'+(open===k?' on':'')} aria-expanded={open===k} onClick={()=>setOpen(open===k?'':k)}>{l}</button>)}</div>
    {open==='engines'&&<Engines x={x}/>}
    {open==='contracts'&&<Contracts x={x}/>}
    {open==='breadth'&&b&&<><p className="small"><b>{b.text}</b>, {pc(b.average,2)} on average; every share counts the same.</p><div className="tablewrap"><table className="ta-table"><thead><tr><th>Sector</th><th>Shares up</th><th>Average today</th></tr></thead><tbody>{b.sectors.map(s=><tr key={s.name}><td>{s.name}</td><td>{s.up} of {s.shares}</td><td className={s.average>0?'up':s.average<0?'down':''}>{pc(s.average,2)}</td></tr>)}</tbody></table></div></>}
    {open==='risk'&&x.risk&&<RiskForm risk={x.risk} onSaved={onRisk}/>}
  </article>;
}

/** Today's events of one underlying, or a past day reading by reading. */
export function History({name}){
  const [d,setD]=useState(null),[msg,setMsg]=useState('');
  const load=x=>call(API+'/history?'+new URLSearchParams({name,...(x&&{day:x})})).then(r=>{setD(r);setMsg('');}).catch(x=>setMsg(x.message));
  useEffect(()=>{load('');const id=setInterval(()=>setD(c=>{if(!c||c.day===c.today)load(c?.day||'');return c;}),60000);return()=>clearInterval(id);},[name]);
  if(msg)return <p className="small ta-tested-warn" role="alert">{msg}</p>;
  if(!d)return <p className="small muted">Loading…</p>;
  if(!d.days.length)return <p className="small muted">Nothing kept yet. The app writes a reading every five minutes while the market is open and keeps twenty days.</p>;
  return <>
    <label className="small">Day <select value={d.day} onChange={ev=>load(ev.target.value)}>{[...new Map(d.days.map(x=>[x.day,x])).values()].map(x=><option key={x.day} value={x.day}>{day(x.day)} ({x.readings} readings)</option>)}</select></label>
    <h5>TIMELINE</h5>
    {d.timeline.length?<ul className="xi-time">{d.timeline.map((t,i)=><li key={i}><time>{t.at}</time><b className={t.side>0?'up':t.side<0?'down':'muted'}>{t.kind}</b><span>{t.text}</span></li>)}</ul>:<p className="small muted">No event yet.</p>}
    <h5>REPLAY, READING BY READING</h5>
    <div className="tablewrap"><table className="ta-table"><thead><tr><th>Time</th><th>{d.name}</th><th>CE</th><th>PE</th><th>Steps</th><th>Decision</th><th>Regime</th><th>Put / call wall</th><th>PCR</th><th>Straddle</th><th>Next hour</th></tr></thead>
      <tbody>{d.replay.map((r,i)=><tr key={i} title={r.gate||''}><td>{r.at}</td><td>{n2(r.spot)}</td><td>{r.ce}</td><td>{r.pe}</td><td>{r.steps}</td><td className={tone(r.decision)}>{r.decision}</td><td className="small">{r.regime}</td><td>{n0(r.support)} / {n0(r.resistance)}</td><td>{n2(r.pcr)}</td><td>{rs(r.straddle)}</td><td className={r.hour>0?'up':r.hour<0?'down':''}>{pc(r.hour,2)}</td></tr>)}</tbody></table></div>
    <p className="small muted">“Next hour” is what the underlying did in the 60 minutes after the reading. Point at a row to see why there was no trade.</p>
  </>;
}

/** The best three readings; NO TRADE is an answer too. */
export function TopThree({stocks,pick}){
  const [d,setD]=useState(null);
  useEffect(()=>{let on=true;const go=()=>call(API+'/candidates'+(stocks?'?kind=stocks':'')).then(x=>on&&setD(x)).catch(()=>{});go();const id=setInterval(go,60000);return()=>{on=false;clearInterval(id);};},[stocks]);
  if(!d)return null;
  return <div className="xi-top" role="group" aria-label={stocks?'Best three F&O shares':'Best three indices'}>
    <p className="small"><b>{d.trades?`${d.trades} candidate${d.trades>1?'s':''} now`:d.rows.length?'NO TRADE: no candidate now':'Nothing read yet today'}</b><span className="muted">{d.rows.length?` · the best three of ${d.read} read`:stocks?'. The strongest shares are read every 15 minutes from 09:30.':'. Read every five minutes from 09:20.'}</span></p>
    {d.rows.length>0&&<div className="xi-three">{d.rows.map(r=><button type="button" key={r.name} className={'xp-stock '+(r.decision!=='NO TRADE'?'on':'')} onClick={()=>pick?.(r.name)} disabled={!pick}>
      <b>{r.name} <span className={tone(r.side)}>{r.side} {r.score}</span></b><span>{r.decision==='NO TRADE'?'No trade':`${r.symbol}, entry ${rs(r.entry)}, SL1 ${rs(r.sl1)}, target 1 ${rs(r.targets?.[0])}`}</span><small>{r.steps} of 6 steps · {r.regime.toLowerCase()}{r.decision==='NO TRADE'&&r.gate?' · '+r.gate:''}</small></button>)}</div>}</div>;
}

/** One line on a share's card in F&O Stocks, and the way into the tool. */
export function InTool({x,symbol}){
  const go=()=>window.dispatchEvent(new CustomEvent('open-tool',{detail:{title:'Expiry tool',arg:symbol}}));
  return <p className="small xi-line">{x?<><b>Expiry tool:</b> <b className={x.side==='CE'?'positive-text':'negative-text'}>{x.side} {x.score}</b> of 100, {x.steps} of 6 steps · {x.decision==='NO TRADE'?`no trade${x.gate?'. '+x.gate:''}`:`${x.symbol} candidate`} </>:null}<button type="button" className="link-button" onClick={go}>Open {symbol} in the Expiry tool</button></p>;
}
