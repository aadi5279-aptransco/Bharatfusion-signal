import React,{useEffect,useState} from 'react';

// Sector-led intraday lists: sectors moving up with shares to buy, sectors falling with shares to sell.
// Built on the server from the 2-minute quote round of the 300 most traded shares (insights/sector_flow.py).
const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const money=v=>Number.isFinite(v)?'₹'+v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const sg=v=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+'%':'—';
const tone=v=>v>0?'up':v<0?'down':'flat';
const when=s=>s?new Date(s).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'}):'—';

function Bar({v,max}){
  const w=Math.min(50,50*Math.abs(v||0)/(max||1));
  return <span className="sf-bar"><span className="sf-mid"/><span className={'sf-fill '+tone(v)} style={{width:w+'%',left:v>=0?'50%':(50-w)+'%'}}/></span>;
}

function Pick({p}){
  const buy=p.side==='BUY';
  return <article className={'ta-plan sf-pick '+(buy?'up':'down')}>
    <header><h4>{p.symbol}</h4><span className={'ta-chip '+(buy?'up':'down')}>{p.side}</span>
      <span className={'ta-chip '+(p.state==='SMC CONFIRMED'?'up':p.state==='LATE'?'flat':'warn')}>{p.state}</span>
      <span className="small muted">{p.sector}</span></header>
    <p className="small">{p.why}</p>
    <div className="ta-levels">
      <div><span>Entry near</span><b>{money(p.entry)}</b><small>now {money(p.price)} ({sg(p.change)})</small></div>
      <div className="stop"><span>Stop-loss</span><b>{money(p.stop)}</b><small>beyond VWAP · {n2(p.risk_pct)}% risk</small></div>
      <div className="target"><span>Target 1 · 2</span><b>{money(p.target1)} · {money(p.target2)}</b><small>1R · 2R (reference)</small></div>
    </div>
    {p.smc&&<ul className="ta-checks small">{p.smc.checks.map((c,i)=><li key={i} className={c.ok?'ok':'no'}>{c.ok?'✓':'✗'} {c.name}</li>)}
      {p.smc.pullback&&<li>Pullback entry: {p.smc.pullback.name} {money(p.smc.pullback.low)} – {money(p.smc.pullback.high)}</li>}</ul>}
    <p className="small muted">Tested exit: hold to 15:15 unless the stop is hit. The SMC checks are extra and were not part of the test. Last entries by 14:30.</p>
  </article>;
}

export default function SectorFlow(){
  const [d,setD]=useState(null),[err,setErr]=useState('');
  const load=()=>fetch('/api/v1/market-insights/sector-flow',{cache:'no-store'}).then(r=>r.json().then(j=>{if(!r.ok)throw Error(j.error);setD(j);setErr('');})).catch(x=>setErr(x.message));
  useEffect(()=>{load();const id=setInterval(load,60000);return()=>clearInterval(id);},[]);
  if(err&&!d)return <section className="section"><h3>Sector strength · shares to buy and sell</h3><p className="small muted">{err}</p></section>;
  if(!d)return null;
  const max=Math.max(.5,...(d.sectors||[]).map(s=>Math.abs(s.vs_market)));
  const R=d.result||{};
  return <section className="section sf" aria-label="Sector strength">
    <div className="ta-paper-head"><h3>Sector strength · buy in sectors moving up, sell in sectors falling</h3>
      <span className="small muted">{d.status} · quotes {when(d.checked)} · {d.universe||0} shares · market (middle share) {sg(d.market)}</span></div>
    {d.message&&<p className="small muted">{d.message}</p>}
    {d.sectors?.length>0&&<div className="table-wrap"><table className="ta-table sf-table"><thead><tr><th>Sector</th><th>State</th><th>Median change</th><th>Against the market</th><th/><th>Shares up / down</th><th>Volume vs usual</th></tr></thead>
      <tbody>{d.sectors.map(s=><tr key={s.sector} className={s.state==='Moving up'?'sf-up':s.state==='Falling'?'sf-down':''}>
        <td>{s.sector}</td><td><span className={'ta-chip '+(s.state==='Moving up'?'up':s.state==='Falling'?'down':'flat')}>{s.state}</span></td>
        <td className={tone(s.change)}>{sg(s.change)}</td><td className={tone(s.vs_market)}>{sg(s.vs_market)}</td><td><Bar v={s.vs_market} max={max}/></td>
        <td>{s.up} / {s.down} <small className="muted">({s.breadth}% up)</small></td><td>{n2(s.rvol)}x</td></tr>)}</tbody></table></div>}
    <div className="sf-cols">
      <div><h4 className="up">BUY · sectors moving up {d.up?.length?'('+d.up.join(', ')+')':''}</h4>
        <p className="small ta-tested-warn">{R.buy?.text}</p>
        {(d.buy||[]).map(p=><Pick key={p.symbol} p={p}/>)}{!d.buy?.length&&<p className="small muted">No share passes the buy rule now.</p>}</div>
      <div><h4 className="down">SELL · sectors falling {d.down?.length?'('+d.down.join(', ')+')':''}</h4>
        <p className="small ta-tested-warn">{R.sell?.text}</p>
        {(d.sell||[]).map(p=><Pick key={p.symbol} p={p}/>)}{!d.sell?.length&&<p className="small muted">No share passes the sell rule now.</p>}</div>
    </div>
    {d.ten?.length>0&&<><h4>The 10:00 list (the tested moment), followed live</h4>
      <div className="table-wrap"><table className="ta-table"><thead><tr><th>Share</th><th>Side</th><th>Entry</th><th>Stop</th><th>Now</th><th>Move</th><th>State</th></tr></thead>
        <tbody>{d.ten.map(p=><tr key={p.symbol+p.side}><td>{p.symbol} <small className="muted">{p.sector}</small></td><td className={p.side==='BUY'?'up':'down'}>{p.side}</td>
          <td>{money(p.entry)}</td><td>{money(p.stop)}</td><td>{money(p.exit||p.last)}</td><td className={tone(p.move)}>{sg(p.move)}</td><td>{p.state}</td></tr>)}</tbody></table></div></>}
    <p className="small muted">{R.note} Rule: a sector at least {n2(100*(d.rule?.margin||0))}% ahead of (behind) the market with {Math.round(100*(d.rule?.breadth||0))}% of its shares up (down); shares leading it, above (below) VWAP with {d.rule?.rvol}x usual volume. Research only; no orders are placed.</p>
  </section>;
}
