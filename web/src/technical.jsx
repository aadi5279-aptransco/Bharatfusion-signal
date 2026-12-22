import React,{useEffect,useMemo,useRef,useState} from 'react';
import {PaperTrades,usePaperBook} from './paper_trades.jsx';

const ROOT='/api/v1/technical';
const money=v=>Number.isFinite(v)?'₹'+v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const pct=v=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+'%':'—';
const vol=v=>!Number.isFinite(v)?'—':v>=1e7?(v/1e7).toFixed(2)+' Cr':v>=1e5?(v/1e5).toFixed(2)+' L':v.toLocaleString('en-IN');
const when=s=>s?new Date(s).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',hour:'numeric',minute:'2-digit'}):'—';
const day=s=>s?new Date(s).toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',year:'2-digit'}):'—';
const tone=v=>v>0?'up':v<0?'down':'flat';
const trendTone=t=>t==='Up'?'up':t==='Down'?'down':'flat';
const sideTone=d=>/buy|bull|accum|markup|breakout|up/i.test(d||'')?'up':/sell|bear|distrib|markdown|breakdown|down/i.test(d||'')?'down':'flat';
const range=z=>z?money(z.low)+' – '+money(z.high):'—';
const QUICK=[['NIFTY 50','NIFTY'],['BANK NIFTY','BANKNIFTY'],['FINNIFTY','FINNIFTY'],['MIDCAP NIFTY','MIDCPNIFTY'],['SENSEX','SENSEX'],['CRUDE OIL','CRUDEOIL']];
const KIND={index:'Index',commodity:'MCX future',share:'NSE share'};

async function get(url){const r=await fetch(url,{cache:'no-store'});const d=await r.json();if(!r.ok)throw Error(d.error||'Request failed');return d;}
async function post(url,body){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})});const d=await r.json();if(!r.ok)throw Error(d.error||'Request failed');return d;}

function Chip({t,children,title}){return <span className={'ta-chip '+(t||'flat')} title={title}>{children}</span>;}

function Step({n,title,hint,open=false,children}){
  return <details className="section fold ta-step" open={open}>
    <summary><span className="fold-title"><span className="ta-num">{n}</span>{title}</span>{hint&&<span className="fold-hint">{hint}</span>}</summary>
    <div className="ta-step-body">{children}</div>
  </details>;
}

function Score({v}){
  const w=Math.min(50,Math.abs(v||0)/2);
  return <span className="ta-score" title={'Score '+v}><span className="ta-score-mid"/><span className={'ta-score-bar '+tone(v)} style={{width:w+'%',left:v>=0?'50%':(50-w)+'%'}}/><b>{v>0?'+':''}{v}</b></span>;
}

function Candles({c,height=330}){
  const [hover,setHover]=useState(null);
  const ref=useRef(null);
  if(!c||!c.t?.length)return <p className="empty">No candles for the chart.</p>;
  const W=960,H=height,P={l:6,r:70,t:12,b:24},n=c.t.length;
  const lo=Math.min(...c.l),hi=Math.max(...c.h),pad=(hi-lo)*.12;
  const min=lo-pad,max=hi+pad;
  const y=v=>P.t+(max-v)/(max-min)*(H-P.t-P.b);
  const bw=(W-P.l-P.r)/n,x=i=>P.l+i*bw+bw/2;
  const inView=v=>v>=min&&v<=max;
  const ticks=[0,1,2,3,4].map(k=>min+(max-min)*(k+.5)/5);
  const line=arr=>arr.map((v,i)=>Number.isFinite(v)?`${x(i)},${y(v)}`:null).filter(Boolean).join(' ');
  const zones=(c.zones||[]).filter(z=>z.high>=min&&z.low<=max);
  // Level labels on the right edge pushed apart so close levels stay readable.
  const lv=(c.levels||[]).filter(l=>inView(l.price)).map(l=>({...l,y:y(l.price)})).sort((a,b)=>a.y-b.y);
  lv.forEach((l,i)=>{l.ty=i&&l.y-3-lv[i-1].ty<11?lv[i-1].ty+11:l.y-3;});
  const move=ev=>{const r=ref.current.getBoundingClientRect();const i=Math.floor(((ev.clientX-r.left)/r.width*W-P.l)/bw);setHover(i>=0&&i<n?i:null);};
  const h=hover!=null?hover:n-1;
  return <div className="ta-chart">
    <div className="ta-chart-legend">
      <span>{day(c.t[h])}{c.t[h]?.includes('T09')||c.t[h]?.includes('T1')?' '+new Date(c.t[h]).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'}):''}</span>
      <span>O {n2(c.o[h])}</span><span>H {n2(c.h[h])}</span><span>L {n2(c.l[h])}</span><span className={c.c[h]>=c.o[h]?'up':'down'}>C {n2(c.c[h])}</span><span>Vol {vol(c.v[h])}</span>
      <span className="ema21">EMA21</span><span className="ema50">EMA50</span>
    </div>
    <svg ref={ref} viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Candle chart with zones and levels" onMouseMove={move} onMouseLeave={()=>setHover(null)}>
      {ticks.map((v,i)=><g key={i}><line x1={P.l} x2={W-P.r} y1={y(v)} y2={y(v)} className="ta-grid"/><text x={W-P.r+6} y={y(v)+4} className="ta-axis">{n2(v)}</text></g>)}
      {zones.map((z,i)=><g key={'z'+i}><rect x={P.l} width={W-P.l-P.r} y={y(Math.min(z.high,max))} height={Math.max(2,y(Math.max(z.low,min))-y(Math.min(z.high,max)))} className={'ta-zone '+(z.side>0?'up':'down')}/>
        <text x={P.l+6+i*170} y={y(Math.min(z.high,max))+12} className={'ta-zone-label '+(z.side>0?'up':'down')}>{z.name}</text></g>)}
      {lv.map((l,i)=><g key={'l'+i}><line x1={P.l} x2={W-P.r} y1={l.y} y2={l.y} className="ta-level"/>
        <text x={W-P.r-4} y={l.ty} textAnchor="end" className="ta-level-label">{l.name} {n2(l.price)}</text></g>)}
      <polyline points={line(c.ema50)} className="ta-ema50"/><polyline points={line(c.ema21)} className="ta-ema21"/>
      {c.t.map((t,i)=>{const up=c.c[i]>=c.o[i];const top=y(Math.max(c.o[i],c.c[i])),bot=y(Math.min(c.o[i],c.c[i]));
        return <g key={i} className={up?'ta-up':'ta-down'}><line x1={x(i)} x2={x(i)} y1={y(c.h[i])} y2={y(c.l[i])}/>
          <rect x={x(i)-Math.max(1,bw*.34)} width={Math.max(2,bw*.68)} y={top} height={Math.max(1,bot-top)}/></g>;})}
      {hover!=null&&<line x1={x(hover)} x2={x(hover)} y1={P.t} y2={H-P.b} className="ta-cross"/>}
      <line x1={P.l} x2={W-P.r} y1={y(c.c[n-1])} y2={y(c.c[n-1])} className="ta-last"/>
      <rect x={W-P.r+2} y={y(c.c[n-1])-9} width={P.r-4} height={18} rx={4} className="ta-last-box"/>
      <text x={W-P.r+6} y={y(c.c[n-1])+4} className="ta-last-text">{n2(c.c[n-1])}</text>
      {[0,Math.floor(n/3),Math.floor(2*n/3),n-1].map(i=><text key={'d'+i} x={Math.min(x(i),W-P.r-40)} y={H-6} className="ta-axis">{day(c.t[i])}</text>)}
    </svg>
  </div>;
}

function PlanCard({p,tested,kind='share'}){
  const st=p.status||'No trade';
  const live=st==='Confirmed'||st==='Developing';
  const t=tested?.[p.style];
  return <article className={'ta-plan '+(st==='No trade'?'muted-card':'')}>
    <header><h4>{p.style==='intraday'?'Intraday':p.style==='swing'?'Swing':'Positional'}</h4>
      <Chip t={sideTone(p.direction)}>{p.direction||'—'}</Chip><Chip t={st==='Confirmed'?'up':st==='Developing'?'warn':st==='Watchlist'?'info':'flat'}>{st}</Chip>
      {t?.watch_only&&st!=='No trade'&&<Chip t="warn" title={t.label}>Watch-only</Chip>}
      {p.timeframe&&<span className="small muted">{p.timeframe} chart{p.confirm_tf?.length?' · entry on '+p.confirm_tf.join('/'):''}</span>}</header>
    {p.reason&&<p className="ta-reason">{p.reason}</p>}
    {p.entry!=null&&<>
      {st==='No trade'&&<p className="small muted">Conditional levels, not a signal: they apply only if the reason above goes away.</p>}
      {p.how&&<p className="small">{p.how}.</p>}
      <div className="ta-levels">
        <div><span>Entry (ideal)</span><b>{money(p.entry)}</b></div>
        <div><span>Aggressive</span><b>{money(p.aggressive)}</b></div>
        <div><span>Conservative</span><b>{money(p.conservative)}</b></div>
        <div className="stop"><span>Stop-loss</span><b>{money(p.stop)}</b><small>{p.risk_pct}% risk</small></div>
        {(p.targets||[]).map((x,i)=><div key={i} className="target"><span>Target {i+1}</span><b>{money(x.price)}</b><small>{x.r}R · {x.source}</small></div>)}
      </div>
      <p className="small"><b>Zone:</b> {p.zone?.name} {money(p.zone?.low)} – {money(p.zone?.high)}{p.zone?.reasons?.length?' ('+p.zone.reasons.join(', ')+')':''}</p>
      {live||st==='Watchlist'?<div className="ta-conf"><span>Rule score {p.confidence}/100</span><i style={{width:p.confidence+'%'}}/></div>:null}
      <details className="ta-more"><summary>Entry, exit and risk rules</summary><ul>
        <li><b>Trigger:</b> {p.trigger}</li><li><b>Stop logic:</b> {p.stop_logic}</li><li><b>Trailing stop:</b> {p.trailing}</li>
        <li><b>Partial profits:</b> {p.partial}</li><li><b>Exit completely:</b> at T3, at the trailing stop, on the invalidation below, or at the time limit.</li>
        <li><b>Invalidation:</b> {p.invalidation}</li><li><b>Holding period:</b> {p.holding}</li>
        <li><b>Bias timeframes:</b> {(p.bias_tf||[]).join(', ')} (score {p.alignment>0?'+':''}{p.alignment})</li></ul></details>
    </>}
    {t&&<p className={'small '+(t.tested&&t.profitable?'':'ta-tested-warn')}>Past test{kind!=='share'&&t.tested?' (on NSE shares; not tested on '+(kind==='index'?'indices':'crude oil')+')':''}: {t.label}</p>}
  </article>;
}

function OptionCard({x,onPaper,paperBusy}){
  if(!x)return null;
  const lv=x.levels;
  const t_=x.side==='CE'?'up':x.side==='PE'?'down':'flat';
  const live=/^BUY/.test(x.action||'');
  const rs=v=>'₹'+Math.round(v).toLocaleString('en-IN');
  return <article className={'ta-plan ta-option '+(x.side?t_:'muted-card')}>
    <header><h4>{x.style==='swing'?'Swing option':'Intraday option'}</h4>
      <Chip t={live?t_:x.side?'warn':'flat'}>{x.action||'No option trade'}</Chip>
      {x.status&&x.side&&<Chip t={x.status==='Confirmed'?'up':x.status==='Developing'?'warn':x.status==='Watchlist'?'info':'flat'}>{x.status}</Chip>}
      {x.side&&<Chip t="warn" title={x.tested}>Watch-only</Chip>}</header>
    {x.contract&&<p className="ta-big">{x.contract}</p>}
    {x.reason&&<p className="ta-reason">{x.reason}</p>}
    {lv&&<>
      <p className="small">Premium now {money(x.premium)}{x.bid&&x.ask?` (bid ${n2(x.bid)} / ask ${n2(x.ask)})`:''}{x.iv?' · IV '+n2(x.iv)+'%':''} · delta {n2(lv.delta)} · lot {x.lot} · {x.days} days to expiry · {x.underlying} {money(lv.spot)}{x.spot_live?' live':''}{x.atm_now&&x.atm_now!==x.strike?` · ATM now ${x.atm_now}`:''}</p>
      <div className="ta-levels">
        <div><span>Buy {x.side} near</span><b>{money(lv.entry)}</b><small>when {x.underlying} is at {money(x.underlying_entry)}</small></div>
        <div className="stop"><span>Stop-loss (premium)</span><b>{money(lv.stop)}</b><small>{x.underlying} {money(x.underlying_stop)} · risk {rs(lv.risk_per_lot)}/lot</small></div>
        {lv.targets.map((t,i)=><div key={i} className="target"><span>Target {i+1} (premium)</span><b>{money(t)}</b>
          <small>{x.underlying} {money(x.underlying_targets?.[i])} · {lv.reward_per_lot[i]>=0?'+':'−'}{rs(Math.abs(lv.reward_per_lot[i]))}/lot</small></div>)}
      </div>
      <p className="small">Exit on whichever comes first: the premium stop or {x.underlying} trading beyond {money(x.underlying_stop)}. After T1 move the stop to the entry premium, after T2 to T1.
        {x.style==='intraday'?' Square off by '+x.square_off+'.':' Exit by '+x.square_off+' on expiry day.'} Rupee figures include about {rs(lv.cost_per_lot)}/lot of brokerage, taxes and the bid-ask gap. Premiums from {lv.model}.</p>
      {onPaper&&x.security_id&&<div className="ta-paper-row">
        <button type="button" className="refresh-btn" disabled={paperBusy} onClick={()=>onPaper(x.style)}>Paper trade 1 lot ({x.lot})</button>
        <span className="small muted">Records a paper BUY at the live ask and follows it with live profit and loss. No order is placed.{!live?' The plan is not active yet, so this enters before the planned entry.':''}</span></div>}
    </>}
    {x.note&&<p className="small muted">{x.note}</p>}
    {x.tested&&<p className="small ta-tested-warn">{x.tested}</p>}
  </article>;
}

function Overview({o,tf}){
  if(!o?.available)return <p className="empty">No price data.</p>;
  const pos=Number.isFinite(o.high_52w)&&o.high_52w>o.low_52w?100*(o.price-o.low_52w)/(o.high_52w-o.low_52w):null;
  const rs=Object.entries(o.relative_strength||{});
  return <>
    <div className="tile-grid">
      <div className="tile"><div className="kicker">PREVIOUS CLOSE</div><div className="tile-value">{money(o.prev_close)}</div><div className="small muted">Change {n2(o.change)} ({pct(o.change_pct)})</div></div>
      <div className="tile"><div className="kicker">TODAY ({day(o.session)})</div><div className="tile-value small-value">O {n2(o.open)} · H {n2(o.high)} · L {n2(o.low)}</div>
        <div className="small muted">{o.has_volume?<>Volume {vol(o.volume)} · 20-day average {vol(o.avg_volume_20)}{o.kind==='commodity'?' lots':''}</>:'No volume in index candles'}</div></div>
      <div className="tile"><div className="kicker">52-WEEK RANGE</div><div className="tile-value small-value">{money(o.low_52w)} – {money(o.high_52w)}</div>
        {pos!=null&&<div className="ta-range"><i style={{left:Math.max(0,Math.min(100,pos))+'%'}}/></div>}<div className="small muted">{pos!=null?pos.toFixed(0)+'% of the range':''}</div></div>
      {o.kind==='share'||!o.kind?<div className="tile"><div className="kicker">MARKET CAP · LIQUIDITY</div><div className="tile-value small-value">{o.market_cap_cr?'₹'+Math.round(o.market_cap_cr).toLocaleString('en-IN')+' Cr':'Not loaded'}</div>
        <div className="small muted">{o.market_cap_cr?o.market_cap_source:'Open this share once in Fundamental Analysis to load it'} · traded ₹{n2(o.avg_value_cr)} Cr a day</div></div>
      :<div className="tile"><div className="kicker">{o.kind==='commodity'?'CONTRACT':'INSTRUMENT'}</div><div className="tile-value small-value">{o.kind==='commodity'?'MCX Crude Oil future':'Index'}</div>
        <div className="small muted">{o.kind==='commodity'?'Expiry '+(o.expiry||'—')+'; candles are this contract\'s only, MCX hours 09:00–23:30/23:55':'No market cap, delivery or traded value for an index'}</div></div>}
    </div>
    <p>{o.kind==='share'||!o.kind?<><b>Sector / industry:</b> {[o.sector,o.industry].filter(Boolean).join(' · ')||'Not in the NIFTY 500 list'} · </>:null}<b>Market direction:</b> <Chip t={sideTone(o.direction)}>{o.direction}</Chip></p>
    <ul className="ta-list">{(o.direction_why||[]).map((x,i)=><li key={i}>{x}</li>)}</ul>
    {rs.length>0?<div className="tablewrap"><table><thead><tr><th>Against</th><th>1 month</th><th>3 months</th><th>6 months</th><th>RS line</th></tr></thead>
      <tbody>{rs.map(([k,v])=><tr key={k}><td>{k}</td>{['1M','3M','6M'].map(p=><td key={p}><span className={tone(v[p]?.excess)}>{v[p]?.excess>0?'+':''}{n2(v[p]?.excess)} pts</span> <span className="small muted">({pct(v[p]?.stock)} vs {pct(v[p]?.bench)})</span></td>)}
        <td><Chip t={v.rs_line==='rising'?'up':'down'}>{v.rs_line==='rising'?'Outperforming':'Underperforming'}</Chip></td></tr>)}</tbody></table></div>
      :<p className="small muted">{o.kind==='commodity'?'Relative strength against NIFTY is not used for crude oil.':o.kind==='index'?'Relative strength is measured against NIFTY 50, so it is not shown for NIFTY 50 itself.':'Relative strength needs the NIFTY 50 candles, which were unavailable.'}</p>}
  </>;
}

function MTF({rows,conflicts}){
  return <>
    <div className="tablewrap"><table className="ta-table"><thead><tr>{['Timeframe','Trend','Swings','Last break','Support','Resistance','Demand / supply','Moving averages','Momentum','Volume','Reading','Score'].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{rows.map(r=><tr key={r.tf}>
        <td><b>{r.tf}</b><div className="small muted">{r.role}</div></td>
        <td><Chip t={trendTone(r.trend)}>{r.trend}</Chip><div className="small muted">internal {r.internal.toLowerCase()}</div></td>
        <td className="small">{r.swings.map((s,i)=><span key={i} className={'ta-sw '+(/H/.test(s.label)&&s.label!=='LH'?'up':/LH|LL/.test(s.label)?'down':'')}>{s.label} {n2(s.price)}</span>)}</td>
        <td className="small">{r.event?<>{r.event.kind} {r.event.dir} {n2(r.event.level)}<div className="muted">{r.event.bars_ago} candles ago</div></>:'—'}</td>
        <td>{n2(r.support)}</td><td>{n2(r.resistance)}</td>
        <td className="small"><span className="up">{r.demand?range(r.demand):'—'}</span><br/><span className="down">{r.supply?range(r.supply):'—'}</span></td>
        <td className="small"><Chip t={r.ma.stack==='Bullish'?'up':r.ma.stack==='Bearish'?'down':'flat'}>{r.ma.stack}</Chip><div className="muted">above {r.ma.above.join(', ')||'none'}</div></td>
        <td className="small">RSI {n2(r.rsi)} · MACD {r.macd}<div className="muted">ADX {n2(r.adx)} ({r.strength})</div></td>
        <td className="small">{r.rvol==null?<span className="muted">no volume</span>:<>RVOL {n2(r.rvol)}x<div className={r.volume_ok?'up':'muted'}>{r.volume_ok?'confirms trend':'up/down '+n2(r.up_down)}</div></>}</td>
        <td className="small">{r.outlook}</td><td><Score v={r.score}/></td></tr>)}</tbody></table></div>
    {conflicts?.length?<div className="notice warning"><b>Timeframes in conflict.</b><ul className="ta-list">{conflicts.map((c,i)=><li key={i}>{c}</li>)}</ul></div>
      :<p className="small muted">No strong conflict between the higher and lower timeframes. The higher timeframe sets the direction; lower ones only time the entry.</p>}
  </>;
}

function Gauge({r}){
  if(!r)return null;
  const p=Math.max(0,Math.min(1,r.position));
  const ote=r.ote_long&&r.high>r.low?[(r.ote_long[0]-r.low)/(r.high-r.low),(r.ote_long[1]-r.low)/(r.high-r.low)]:null;
  return <div className="ta-gauge">
    <div className="ta-gauge-bar"><span className="disc">Discount (buy side)</span><span className="prem">Premium (sell side)</span>
      {ote&&<i className="ote" style={{left:100*ote[0]+'%',width:100*(ote[1]-ote[0])+'%'}} title="OTE for buys"/>}<b style={{left:100*p+'%'}}/></div>
    <div className="ta-gauge-scale"><span>{money(r.low)}</span><span>EQ {money(r.eq)}</span><span>{money(r.high)}</span></div>
    <p className="small">Price is in <Chip t={r.zone==='Discount'?'up':r.zone==='Premium'?'down':'flat'}>{r.zone}</Chip> at {(100*r.position).toFixed(0)}% of the dealing range.
      Buy OTE {money(r.ote_long?.[0])} – {money(r.ote_long?.[1])} · Sell OTE {money(r.ote_short?.[0])} – {money(r.ote_short?.[1])}.</p>
  </div>;
}

export function SMC({smc}){
  const tfs=Object.keys(smc||{});
  const [tf,setTf]=useState(tfs[0]);
  const s=smc?.[tf]||smc?.[tfs[0]];
  if(!s)return <p className="empty">Not enough candles.</p>;
  return <>
    <div className="ta-tabs">{tfs.map(t=><button key={t} type="button" className={'direction-tab '+(t===tf?'is-active':'')} onClick={()=>setTf(t)}>{t}</button>)}</div>
    <div className="ta-grid2">
      <div className="ta-card"><h4>3.1 Market structure</h4>
        <p>External <Chip t={trendTone(s.structure.external)}>{s.structure.external}</Chip> · internal <Chip t={trendTone(s.structure.internal)}>{s.structure.internal}</Chip></p>
        {s.structure.strong&&<p className="small">{s.structure.strong.kind}: <b>{money(s.structure.strong.price)}</b> ({day(s.structure.strong.when)})</p>}
        {s.structure.weak&&<p className="small">{s.structure.weak.kind}: <b>{money(s.structure.weak.price)}</b></p>}
        <ul className="ta-list">{s.structure.events.map((e,i)=><li key={i}><Chip t={e.dir==='up'?'up':'down'}>{e.kind} {e.dir}</Chip> {money(e.level)} · {e.scope} · {when(e.when)}</li>)}</ul></div>
      <div className="ta-card"><h4>3.2 Liquidity</h4>
        <p className="small"><b className="up">Buy-side (above):</b> {s.liquidity.bsl.map(n2).join(' · ')||'none untaken'}</p>
        <p className="small"><b className="down">Sell-side (below):</b> {s.liquidity.ssl.map(n2).join(' · ')||'none untaken'}</p>
        <p className="small">Equal highs {s.liquidity.equal_highs.map(n2).join(', ')||'—'} · equal lows {s.liquidity.equal_lows.map(n2).join(', ')||'—'}</p>
        <ul className="ta-list">{s.liquidity.sweeps.map((w,i)=><li key={i}>{w.hunt?'Stop hunt':'Sweep'} of {w.side} {n2(w.level)} · {when(w.when)}{w.rvol!=null?' · '+n2(w.rvol)+'x volume':''}</li>)}</ul>
        <p className="small">{s.liquidity.swept_before}</p>{s.liquidity.inducement&&<p className="small">{s.liquidity.inducement}</p>}</div>
    </div>
    <div className="ta-card"><h4>3.5 Premium and discount</h4><Gauge r={s.range}/></div>
    <div className="ta-grid2">
      <div className="ta-card"><h4>3.3 Order, breaker and mitigation blocks</h4>
        <div className="tablewrap"><table><thead><tr><th>Type</th><th>Range</th><th>State</th><th>Formed</th></tr></thead><tbody>
          {s.blocks.map((b,i)=><tr key={i}><td className={b.type.startsWith('Bull')?'up':'down'}>{b.type}</td><td>{range(b)}</td>
            <td>{b.valid?(b.tested?'Valid · tested':'Valid · fresh'):'Broken (invalid)'}</td><td>{day(b.when)}</td></tr>)}</tbody></table></div></div>
      <div className="ta-card"><h4>3.4 Fair value gaps</h4>
        <div className="tablewrap"><table><thead><tr><th>Type</th><th>Range</th><th>CE (50%)</th><th>Filled</th></tr></thead><tbody>
          {s.fvgs.map((g,i)=><tr key={i}><td className={g.type.startsWith('Bull')?'up':'down'}>{g.type}</td><td>{range(g)}</td><td>{n2(g.ce)}</td>
            <td>{g.filled?'Filled':Math.round(100*g.depth)+'%'}</td></tr>)}</tbody></table></div></div>
    </div>
    <div className="ta-card"><h4>3.6 Institutional footprint (evidence in candles, not confirmed orders)</h4>
      {s.footprints==null?<p className="small muted">Not available: these candles carry no volume.</p>:s.footprints.length?<ul className="ta-list">{s.footprints.map((x,i)=><li key={i} className={x.side>0?'up':'down'}>{x.text}{x.count>1?' · '+x.count+' times':''}{x.last?' · last '+when(x.last):''}</li>)}</ul>
        :<p className="small muted">No absorption, aggressive candle or repeated zone defence in the last 20 candles.</p>}</div>
  </>;
}

export function Volume({v,kind='share'}){
  const tfs=Object.entries(v?.by_tf||{});
  return <>
    {v?.note&&<div className="notice">{v.note}</div>}
    <div className="ta-grid2">{tfs.map(([tf,x])=><div key={tf} className="ta-card"><h4>{tf} chart</h4>
      <p className="small"><b>Last candle:</b> {x.vpa.last} · RVOL {n2(x.vpa.rvol)}x ({n2(x.vpa.prev_ratio)}x the candle before)</p>
      <p className="small"><b>Effort vs result:</b> {x.vpa.effort||'—'}</p>
      <p className="small"><b>Last 20 candles:</b> up candles carried {n2(x.vpa.up_down)}x the volume of down candles; volume supports the {x.vpa.supports==='neither'?'move in neither direction':x.vpa.supports+'-move'}.</p>
      {x.leg&&<p className="small"><b>Current leg ({x.leg.direction}):</b> {n2(x.leg.ratio)}x the volume of the leg before{x.leg.ratio<.8?' — contraction':x.leg.ratio>1.2?' — expansion':''}.</p>}
      {x.profile&&<p className="small"><b>Volume profile ({x.profile.candles} candles):</b> POC {money(x.profile.poc)} · value area {money(x.profile.val)} – {money(x.profile.vah)}</p>}
      <p className="small"><b>VSA:</b> <Chip t={x.vsa.bias>=2?'up':x.vsa.bias<=-2?'down':'flat'}>{x.vsa.verdict}</Chip></p>
      <ul className="ta-list">{x.vsa.signals.map((s,i)=><li key={i} className={s.weight>0?'up':'down'}>{s.name} · {when(s.when)} · {n2(s.rvol)}x</li>)}</ul></div>)}</div>
    {kind==='share'&&<div className="ta-card"><h4>Delivery (NSE daily file)</h4>{v?.delivery?<>
      <p>Latest {v.delivery.latest}% ({day(v.delivery.day)}){v.delivery.avg20!=null?<> · 20-day average {v.delivery.avg20}% · 60-day {v.delivery.avg60}%</>:null}</p>
      {v.delivery.up_days!=null&&<p className="small">Up days {n2(v.delivery.up_days)}% against down days {n2(v.delivery.down_days)}% · delivered quantity last 5 days {n2(v.delivery.qty_ratio)}x the 20-day average</p>}
      <p className="small"><b>{v.delivery.read}</b></p></>:<p className="small muted">No delivery figures for this share in the last 60 sessions of the saved NSE table (indices are not covered, and the table may have missing days).</p>}</div>}
    <div className="notice"><b>4.4 Order flow:</b> {v?.order_flow} {v?.oi}</div>
  </>;
}

function Indicators({ind}){
  const tfs=Object.keys(ind||{});
  const [tf,setTf]=useState(tfs.includes('daily')?'daily':tfs[0]);
  const x=ind?.[tf];
  if(!x)return <p className="empty">Not enough candles.</p>;
  const val=v=>v==null?'':typeof v==='object'?Object.entries(v).map(([k,y])=>k+' '+n2(y)).join(' · '):n2(v);
  return <>
    <div className="ta-tabs">{tfs.map(t=><button key={t} type="button" className={'direction-tab '+(t===tf?'is-active':'')} onClick={()=>setTf(t)}>{t}</button>)}</div>
    <div className="tablewrap"><table><thead><tr><th>Indicator</th><th>Value</th><th>Reading</th></tr></thead>
      <tbody>{x.rows.map(r=><tr key={r.name}><td>{r.name}</td><td>{val(r.value)}</td><td>{r.read}</td></tr>)}</tbody></table></div>
    <p className="small"><b>{x.extension}.</b> {x.pullback||''} Signals from indicator crossovers alone are not used.</p>
  </>;
}

function ZoneCard({z}){
  return <article className={'ta-zonecard '+(z.side>0?'up':'down')}>
    <header><h4>{z.name}</h4>{z.inside&&<Chip t="warn">price inside now</Chip>}<span className="small muted">{z.kind}</span></header>
    <p className="ta-big">{money(z.low)} – {money(z.high)}</p>
    {z.reasons?.length>0&&<p className="small">{z.reasons.join(' · ')}</p>}
    <ul className="ta-list small">{z.conditions.map((c,i)=><li key={i}>{c}</li>)}</ul>
    <p className="small"><b>Trigger:</b> {z.trigger}</p>
    <p className="small"><b>Entry</b> {money(z.entry)} · <b>Stop</b> {money(z.stop)} · <b>Targets</b> {(z.targets||[]).map(t=>money(t.price)).join(' / ')}</p>
  </article>;
}

export default function TechnicalAnalysis(){
  const [symbol,setSymbol]=useState(''),[r,setR]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[saved,setSaved]=useState(null);
  const [chartTf,setChartTf]=useState('daily'),[auto,setAuto]=useState(true);
  const [book,setBook]=usePaperBook(),[paperBusy,setPaperBusy]=useState(false),[paperMsg,setPaperMsg]=useState('');
  const paper=async(style)=>{setPaperBusy(true);setPaperMsg('');try{setBook(await post(ROOT+'/paper',{symbol:r.symbol,style}));}catch(x){setPaperMsg(x.message);}finally{setPaperBusy(false);}};
  const closePaper=async id=>{setPaperBusy(true);try{setBook(await post(ROOT+'/paper/'+id+'/close'));}catch(x){setPaperMsg(x.message);}finally{setPaperBusy(false);}};
  const list=()=>get(ROOT).then(setSaved).catch(()=>{});
  const run=async(sym,refresh=false,quiet=false)=>{
    const s=(sym||symbol).trim().toUpperCase();if(!s)return;if(!quiet){setBusy(true);setError('');}
    try{const d=await get(ROOT+'/'+encodeURIComponent(s)+(refresh?'?refresh=1':''));setR(d);setSymbol(d.symbol||s);list();}
    catch(x){if(!quiet)setError(x.message);}finally{if(!quiet)setBusy(false);}};
  useEffect(()=>{list();const s=sessionStorage.getItem('ta-symbol');if(s){sessionStorage.removeItem('ta-symbol');setSymbol(s);run(s);}},[]);
  useEffect(()=>{if(!auto||r?.market!=='LIVE'||!r?.symbol)return;const id=setInterval(()=>run(r.symbol,true,true),60000);return()=>clearInterval(id);},[auto,r?.market,r?.symbol]);
  const d=r?.decision,o=r?.overview;
  const plans=useMemo(()=>{const rank={Confirmed:0,Developing:1,Watchlist:2,'No trade':3};return [...(r?.plans||[])].sort((a,b)=>(rank[a.status]-rank[b.status])||((b.confidence||0)-(a.confidence||0)));},[r]);
  const mon=r?.monitor||[];
  return <section className="ta" aria-label="Technical Analysis">
    <form className="ta-search" onSubmit={ev=>{ev.preventDefault();run();}}>
      <div><h3>Technical Analysis · intraday, swing and positional decision for any NSE share, index or Crude Oil</h3>
        <p className="small muted">Ten timeframes (1 minute to monthly) from completed Dhan candles: market structure, Smart Money Concepts, volume, VSA, delivery,
          divergences, indicators, Wyckoff phase, zones and breakout checks, then a trade plan for each style or a reason to wait.</p></div>
      <div className="ta-search-row">
        <input value={symbol} onChange={ev=>setSymbol(ev.target.value)} placeholder="RELIANCE, NIFTY, BANKNIFTY or CRUDEOIL" maxLength={40} required aria-label="Share, index or Crude Oil"/>
        <button type="submit" className="refresh-btn" disabled={busy}>{busy?'Reading 10 timeframes… (10 to 40 s)':'Analyse'}</button>
        {r&&<button type="button" className="theme-btn" disabled={busy} onClick={()=>run(r.symbol,true)}>↻ Refresh</button>}
        {r&&<button type="button" className="theme-btn" onClick={()=>window.print()}>Print / PDF</button>}
        {r&&<label className="small ta-auto"><input type="checkbox" checked={auto} onChange={ev=>setAuto(ev.target.checked)}/> update every minute while the market is open</label>}
      </div>
      <div className="ta-recent"><span className="small muted">Indices and crude:</span>{QUICK.map(([l,s_])=><button type="button" key={s_} className="shortlist-chip" disabled={busy} onClick={()=>{setSymbol(s_);run(s_);}}>{l}</button>)}</div>
      {saved?.rows?.length>0&&<div className="ta-recent">{saved.rows.slice(0,12).map(x=><button type="button" key={x.symbol+x.day} className="shortlist-chip" onClick={()=>run(x.symbol)} title={'Analysed '+when(x.built)}>
        {x.symbol} <span className={sideTone(x.decision)}>{x.decision}</span></button>)}</div>}
    </form>
    <PaperTrades book={book} onClose={closePaper} busy={paperBusy}/>
    {error&&<p className="notice warning" role="alert">{error}</p>}
    {!r&&!busy&&<div className="empty">Enter a share, an index or CRUDEOIL to see its full technical analysis. Analyses are saved with their date and price; the recent ones appear above.</div>}
    {r&&<>
      <section className="ta-hero">
        <div className="ta-hero-left">
          <p className="small muted">{KIND[r.kind]||'NSE share'} · {r.symbol}{r.sector_index?' · sector '+r.sector_index:''}{r.expiry?' · expiry '+r.expiry:''}</p>
          <h2>{r.name||r.symbol}</h2>
          <p className="ta-price">{money(o?.price)} <span className={tone(o?.change)}>{o?.change>0?'+':''}{n2(o?.change)} ({pct(o?.change_pct)})</span></p>
          <p className="small"><Chip t={r.market==='LIVE'?'up':'flat'}>{r.market==='LIVE'?'● Market live':'Market closed'}</Chip> price from the {o?.price_source} at {when(o?.price_time)} · built {when(r.built)}</p>
        </div>
        <div className="ta-hero-right">
          <div className="kicker">DECISION</div>
          <p className="ta-decision"><span className={sideTone(d?.primary)}>{d?.primary}</span></p>
          <p><Chip t={sideTone(d?.classification)}>{d?.classification}</Chip> <Chip t={sideTone(d?.zone)}>{d?.zone}</Chip>
            {d?.recommendations?.slice(1).map(x=><Chip key={x} t={sideTone(x)}>{x}</Chip>)}</p>
          <p className="small">{d?.primary_why}</p>
          <p className="small ta-tested-warn">Watch-only: in past tests on NSE shares the swing and positional rules lost money after costs (numbers on each card). Use the levels as research.</p>
        </div>
      </section>
      {r.options?.length>0&&<section className="section ta-options"><h3>Option to trade on {r.name||r.symbol} · CE or PE at the ATM strike</h3>
        <div className="ta-plans">{r.options.map((x,i)=><OptionCard key={i} x={x} onPaper={r.market==='LIVE'?paper:null} paperBusy={paperBusy}/>)}</div>
        {paperMsg&&<p className="small ta-tested-warn" role="alert">{paperMsg}</p>}
        {r.options_note&&<p className="small muted">{r.options_note}</p>}</section>}
      {!r.options?.length&&r.options_note&&<p className="small muted">{r.options_note}</p>}
      <div className="ta-plans">{plans.map(p=><PlanCard key={p.style} p={p} tested={r.tested} kind={r.kind||'share'}/>)}</div>
      <section className="section ta-chart-wrap">
        <div className="ta-chart-head"><h3>Chart · zones and levels</h3>
          <div className="ta-tabs">{Object.keys(r.charts||{}).map(t=><button key={t} type="button" className={'direction-tab '+(t===chartTf?'is-active':'')} onClick={()=>setChartTf(t)}>{t}</button>)}</div></div>
        <Candles c={r.charts?.[chartTf]||r.charts?.daily}/>
      </section>
      <div className="ta-grid2">
        <section className="section"><h3>Final decision table</h3>
          <div className="tablewrap"><table><thead><tr><th>Category</th><th>Decision</th><th>Entry</th><th>Stop</th><th>Targets</th><th>Score</th></tr></thead>
            <tbody>{(d?.table||[]).map(x=><tr key={x.category}><td><b>{x.category}</b></td><td className={sideTone(x.decision)}>{x.decision}{x.range?' · '+money(x.range[0])+' – '+money(x.range[1]):''}
              {x.reason&&<div className="small muted">{x.reason}</div>}</td><td>{money(x.entry)}</td><td>{money(x.stop)}</td><td>{(x.targets||[]).map(money).join(' / ')||'—'}</td><td>{x.confidence??'—'}</td></tr>)}</tbody></table></div></section>
        <section className="section"><h3>Most important levels</h3>
          <div className="ta-keys">{[['Immediate support','immediate_support'],['Major support','major_support'],['Immediate resistance','immediate_resistance'],['Major resistance','major_resistance'],
            ['Bullish breakout level','breakout_level'],['Bearish breakdown level','breakdown_level'],['Liquidity target above','liquidity_above'],['Liquidity target below','liquidity_below']].map(([l,k])=>
            <div key={k}><span>{l}</span><b>{money(d?.key_levels?.[k])}</b></div>)}
            <div className="wide up"><span>Institutional demand zone</span><b>{d?.key_levels?.demand_zone?money(d.key_levels.demand_zone[0])+' – '+money(d.key_levels.demand_zone[1]):'—'}</b></div>
            <div className="wide down"><span>Institutional supply zone</span><b>{d?.key_levels?.supply_zone?money(d.key_levels.supply_zone[0])+' – '+money(d.key_levels.supply_zone[1]):'—'}</b></div></div></section>
      </div>
      <section className="section"><h3>Final verdict</h3>
        <dl className="ta-verdict">{(d?.verdict||[]).map((x,i)=><div key={i}><dt>{i+1}. {x.q}</dt><dd>{x.a}</dd></div>)}</dl></section>
      <Step n="1" title="Stock overview and market condition" hint={o?.direction} open><Overview o={o}/></Step>
      <Step n="2" title="Multi-timeframe analysis" hint={r.timeframes?.length+' timeframes'+(Object.keys(r.missing||{}).length?' · '+Object.keys(r.missing).length+' unavailable':'')} open>
        {(r.notes||[]).map((x,i)=><p key={i} className="notice">{x}</p>)}
        <MTF rows={r.timeframes||[]} conflicts={r.conflicts}/>
        {Object.keys(r.missing||{}).length>0&&<p className="small muted">Unavailable: {Object.entries(r.missing).map(([k,v])=>k+' ('+v+')').join('; ')}.</p>}
        {(r.forming?.weekly||r.forming?.monthly)&&<p className="small muted">Still forming (left out of the signals): {['weekly','monthly'].filter(k=>r.forming?.[k]).map(k=>`${k} from ${r.forming[k].start}: O ${n2(r.forming[k].open)} H ${n2(r.forming[k].high)} L ${n2(r.forming[k].low)} C ${n2(r.forming[k].close)}`).join(' · ')}</p>}
      </Step>
      <Step n="3" title="Smart Money Concepts" hint="structure · liquidity · order blocks · FVG · premium/discount · footprints"><SMC smc={r.smc}/></Step>
      <Step n="4" title="Volume, VPA, VSA and delivery" hint={r.volume?.by_tf?.daily?.vsa?.verdict}><Volume v={r.volume} kind={r.kind||'share'}/></Step>
      <Step n="5" title="Divergences" hint={(r.divergences||[]).length+' found'}>
        {(r.divergences||[]).length?<div className="tablewrap"><table><thead><tr><th>Timeframe</th><th>Indicator</th><th>Divergence</th><th>State</th><th>Between</th></tr></thead>
          <tbody>{r.divergences.map((x,i)=><tr key={i}><td>{x.timeframe}</td><td>{x.indicator}</td><td className={x.bullish?'up':'down'}>{x.kind}</td><td>{x.state}</td><td className="small">{when(x.since)} → {when(x.at)}</td></tr>)}</tbody></table></div>
          :<p className="small muted">No regular or hidden divergence on RSI, MACD or OBV between the last two swings of any timeframe.</p>}
        {Object.entries(r.momentum_notes||{}).map(([tf,xs])=>xs.length?<p key={tf} className="small"><b>{tf} volume and price:</b> {xs.join('; ')}.</p>:null)}
      </Step>
      <Step n="6" title="Trend and momentum indicators" hint="EMA · SMA · RSI · MACD · ADX · VWAP · ATR · Supertrend · OBV"><Indicators ind={r.indicators}/></Step>
      <Step n="7" title="Market phase (accumulation, distribution, markup, markdown)" hint={r.phase?.phase} open>
        {r.phase?<div className="ta-phase"><div><div className="kicker">DAILY PHASE</div><p className="ta-big"><span className={r.phase.bullish?'up':'down'}>{r.phase.phase}</span></p>
          <p className="small">Range {money(r.phase.range?.[0])} – {money(r.phase.range?.[1])}</p>{r.phase_weekly&&<p className="small muted">Weekly: {r.phase_weekly.phase}</p>}</div>
          <div><ul className="ta-list">{r.phase.evidence.map((x,i)=><li key={i}>{x}</li>)}</ul>
            <p className="small"><b>Confirmation:</b> {r.phase.confirm}</p><p className="small"><b>Invalidation:</b> close beyond {money(r.phase.invalidation)}</p><p className="small"><b>Expected next:</b> {r.phase.next}</p></div></div>
          :<p className="empty">Not enough daily candles.</p>}
      </Step>
      <Step n="8" title="Buy, sell and pullback zones" hint={Object.keys(r.zones||{}).length+' zones'} open>
        <div className="ta-zones">{Object.values(r.zones||{}).map(z=><ZoneCard key={z.name} z={z}/>)}</div>
        {!Object.keys(r.zones||{}).length&&<p className="empty">No valid zone near the price on the daily chart.</p>}
      </Step>
      <Step n="9" title="Breakout and breakdown checks" hint={Object.values(r.breakouts||{}).filter(Boolean).map(b=>b.type).join(' · ')||'none recent'}>
        <div className="ta-zones">{Object.entries(r.breakouts||{}).map(([tf,b])=><article key={tf} className="ta-card"><h4>{tf}</h4>
          {b?<><p className={sideTone(b.type)+' ta-big'}>{b.type}</p><p className="small">Level {money(b.level)} · {when(b.when)}</p>
            <ul className="ta-checks">{(b.checks||[]).map(c=><li key={c.name} className={c.ok==null?'na':c.ok?'ok':'no'}>{c.ok==null?'–':c.ok?'✓':'✗'} {c.name}{c.ok==null?' (not available: no volume)':''}</li>)}</ul>
            {b.note&&<p className="small">{b.note}</p>}{b.warnings?.length>0&&<p className="small ta-tested-warn">Fake-breakout warnings: {b.warnings.join('; ')}{b.avoid?' — AVOID':''}</p>}</>
            :<p className="small muted">No close through the 20-candle high or low in the last 10 candles.</p>}</article>)}</div>
      </Step>
      <Step n="13" title="What to watch: live update conditions" hint={mon.filter(m=>m.state==='Confirmed').length+' confirmed · '+mon.filter(m=>m.state==='Developing').length+' developing'} open>
        <div className="ta-monitor">{['Confirmed','Developing','Watchlist'].map(s=><div key={s}><h4><Chip t={s==='Confirmed'?'up':s==='Developing'?'warn':'info'}>{s}</Chip></h4>
          <ul className="ta-list">{mon.filter(m=>m.state===s).map((m,i)=><li key={i}>{m.text}</li>)}</ul>{!mon.some(m=>m.state===s)&&<p className="small muted">None.</p>}</div>)}</div>
      </Step>
      <p className="small muted">{r.disclaimer}</p>
    </>}
  </section>;
}
