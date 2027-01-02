import React,{useEffect,useRef,useState} from 'react';
import {PaperTrades,usePaperBook} from './paper_trades.jsx';
import {BuildupCard} from './buildup.jsx';
import {OptionLevels} from './entry_check.jsx';
import {History,Intel,TopThree} from './expiry_intel.jsx';

// Expiry tool (Index Options and F&O Stocks): one underlying read through price action, SMC, volume, futures OI and the
// option chain, scored out of 100, with the Big Move Radar and trap warnings. Read-only Dhan data; nothing here places
// an order. The server is insights/expiry.
const API='/api/v1/expiry';
const PICKS=[['NIFTY','NIFTY 50'],['BANKNIFTY','BANK NIFTY'],['FINNIFTY','FINNIFTY'],['MIDCPNIFTY','MIDCAP NIFTY'],['SENSEX','SENSEX'],['CRUDEOIL','CRUDE OIL (MCX)'],['CRUDEOILM','CRUDE OIL MINI (MCX)']];
const TFS=['1m','3m','5m','15m','30m','1h','daily'];
const VIEWS=[['intel','Signal'],['time','Timeline and replay'],['chain','Option chain'],['oi','Institutional OI'],['smc','Structure (SMC)'],['traps','Traps']];
const MORE=[['perf','Performance'],['smart','Smart money'],['radar','Big Move Radar'],['div','Volume divergence'],['card','Nine-part checklist']];
const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const n0=v=>Number.isFinite(v)?Math.round(v).toLocaleString('en-IN'):'—';
const money=v=>Number.isFinite(v)?'₹'+n2(v):'—';
const rs=v=>Number.isFinite(v)?(v<0?'−':'')+'₹'+Math.abs(Math.round(v)).toLocaleString('en-IN'):'—';
const sg=(v,d=2)=>Number.isFinite(v)?(v>0?'+':v<0?'−':'')+Math.abs(v).toLocaleString('en-IN',{maximumFractionDigits:d}):'—';
const big=v=>!Number.isFinite(v)?'—':Math.abs(v)>=1e7?sg(v/1e7,2)+' Cr':Math.abs(v)>=1e5?sg(v/1e5,2)+' L':sg(v,0);
const bigu=v=>!Number.isFinite(v)?'—':Math.abs(v)>=1e7?n2(v/1e7)+' Cr':Math.abs(v)>=1e5?n2(v/1e5)+' L':n0(v);
const tone=v=>v>0?'up':v<0?'down':'flat';
const sideTone=s=>s==='bullish'||s==='CE'||s==='BULLISH'?'up':s==='bearish'||s==='PE'||s==='BEARISH'?'down':'flat';
const stateTone=s=>s==='CONFIRMED'?'up':s==='INVALIDATED'?'down':s==='DEVELOPING'?'warn':'flat';
const time=s=>s?new Date(s).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'}):'—';
async function call(url,body){const r=await fetch(url,body===undefined?{cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const d=await r.json();if(!r.ok)throw Error(d.error||'Request failed');return d;}
const Chip=({t,children,title})=><span className={'ta-chip '+(t||'flat')} title={title}>{children}</span>;
const KV=({k,v,t})=><div className="xp-kv"><span>{k}</span><b className={t||''}>{v??'—'}</b></div>;

function Tiles({sum,pick,active}){
  if(!sum)return null;
  return <div className="xp-tiles">{sum.tiles.map(t=><button type="button" key={t.name} className={'xp-tile'+(active===t.name?' on':'')} onClick={()=>pick(t.name)} disabled={false}>
    <div className="xp-tile-head"><b>{t.name}</b>{t.available?<Chip t={sideTone(t.bias)}>{t.signal==='NO TRADE'?(t.bias||'NEUTRAL'):t.signal}</Chip>:<Chip>not read yet</Chip>}</div>
    {t.available?<>
      <div className="xp-tile-px">{n2(t.spot)} <small className="muted">{t.market==='LIVE'?'live':'closed'} · {time(t.built)}</small></div>
      <div className="xp-tile-row"><span>Score</span><b>{t.score??'—'}/100</b><span>PCR</span><b>{t.pcr??'—'}</b></div>
      <div className="xp-tile-row"><span>Call wall</span><b>{n0(t.max_call)}</b><span>Put wall</span><b>{n0(t.max_put)}</b></div>
      <div className="xp-tile-row"><span>ATM IV</span><b>{t.iv??'—'}%</b><span>Move</span><b>±{n0(t.move)}</b></div>
      <div className="small muted xp-clip">{t.trend||'—'} · {t.futures}</div>
      <div className="small"><span className="up">▲ {t.bullish}</span> <span className="down">▼ {t.bearish}</span> <span className="muted">radar</span></div>
    </>:<div className="small muted">Click to analyse. Refreshed every 5 minutes in market hours.</div>}
  </button>)}</div>;
}

function Card({d,busy,paper}){
  const c=d.card,o=c.option||{},lv=c.levels,ev=c.evidence||{},tr=c.traps||{},u=c.underlying||{},inv=c.invalidation||{};
  const buy=String(c.signal||'').startsWith('BUY');
  return <article className={'xp-card '+(buy?sideTone(c.side):'flat')}>
    <header><div><span className="small muted">INSTRUMENT</span><h4>{c.instrument} · {c.expiry} expiry</h4></div>
      <div className="xp-sig"><Chip t={sideTone(c.direction)}>{c.direction}</Chip><b className={buy?sideTone(c.side):'muted'}>{c.signal}</b></div>
      <div className="xp-score" title="A weighted checklist out of 100, not a probability">
        <b>{c.score??'—'}</b><span className="small muted">/100 · {c.classification}</span>
        <div className="xp-bar"><i style={{width:(c.score||0)+'%'}} className={c.score>=75?'up':c.score>=65?'warn':'flat'}/></div>
        {c.scores&&<span className="small muted">CE {c.scores.CE} · PE {c.scores.PE}</span>}</div></header>
    {c.gates?.length>0&&<div className="xp-gates">{c.gates.map((g,i)=><p key={i} className="small">⛔ {g}</p>)}</div>}
    <ExpiryTraps x={c.expiry_traps}/>
    <div className="xp-grid">
      <section><h5>UNDERLYING</h5>
        <KV k="Spot" v={n2(u.spot)}/><KV k="Futures" v={n2(u.futures)}/><KV k="Trend" v={u.trend}/><KV k="Structure" v={u.structure}/><KV k="Liquidity" v={u.liquidity}/></section>
      <section><h5>OPTIONS</h5>
        <KV k="ATM strike" v={n0(o.atm)}/><KV k="Selected" v={o.symbol} t={sideTone(o.type)}/>
        <KV k="Premium" v={`${money(o.premium)}${o.bid&&o.ask?` (bid ${n2(o.bid)} / ask ${n2(o.ask)}, spread ${o.spread_pct}%)`:''}`}/>
        <KV k="Greeks" v={`Δ ${n2(o.delta)} · Γ ${o.gamma?o.gamma.toPrecision(2):'—'} · Θ ${n2(o.theta)}/day · IV ${n2(o.iv)}% (${o.greeks_source||'—'})`}/>
        <KV k="Lot" v={o.lot?`${o.lot} units`:'not loaded yet'}/>
        {o.strike!==o.atm&&o.strike&&<p className="small muted">The ATM option was too wide or thin, so the nearest liquid strike was chosen.</p>}</section>
    </div>
    {lv?<><div className="ta-levels">
        <div><span>Entry zone</span><b>{money(lv.entry_low)}–{n2(lv.entry_high)}</b><small>do not chase above {money(lv.no_chase)}</small></div>
        <div className="stop"><span>SL1</span><b>{money(lv.sl1??lv.stop)}</b><small>risk {rs(lv.risk_per_lot)}/lot{Number.isFinite(lv.stop_pct)?` · ${lv.stop_pct}%`:''}</small></div>
        {Number.isFinite(lv.sl2)&&<div className="stop"><span>SL2</span><b>{money(lv.sl2)}</b><small>risk {rs(lv.risk2_per_lot)}/lot · {lv.sl2_pct}%</small></div>}
        {lv.targets.map((t,i)=><div key={i} className="target"><span>T{i+1} (premium)</span><b>{money(t)}</b><small>{rs(lv.reward_per_lot[i])}/lot · RR {lv.rr_net?.[i]}</small></div>)}
      </div>
      <p className="small muted">Trigger: <b>{lv.trigger}</b>. SL1 is the smallest stop that still works, at most 15% of the option price; SL2 at most 25%. Targets are the next index levels. The setup itself fails at {d.name} {n2(lv.underlying_stop)}. RR is after about {rs(lv.cost_per_lot)}/lot of costs.</p>
      {buy&&<div className="ta-paper-row"><button type="button" className="refresh-btn" disabled={busy||d.market!=='LIVE'||!o.lot} onClick={paper}>Paper trade 1 lot ({o.lot||'—'})</button>
        <span className="small muted">{d.market!=='LIVE'?'Paper trades start only while the market is open.':'Records a paper BUY at the live ask; live profit and loss shows below. No order is placed.'}</span></div>}</>
      :<><p className="small muted">{buy?'The option has no usable price yet.':'No entry trigger yet, so this is not a trade. For reference, an entry at the present price would be:'}</p>
        {!buy&&<OptionLevels l={d.entry_check?.sides?.[c.side]?.levels} lot={o.lot}/>}</>}
    <div className="xp-grid">
      <section><h5>INSTITUTIONAL EVIDENCE</h5>
        <KV k="Futures OI" v={ev.futures}/><KV k="Options positioning" v={ev.positioning}/><KV k="PCR (OI)" v={ev.pcr}/>
        <KV k="Highest call / put OI" v={`${n0(ev.highest_call_oi)} / ${n0(ev.highest_put_oi)}`}/>
        <KV k="Volume" v={ev.volume}/><KV k="Divergence" v={ev.divergence}/><KV k="SMC" v={ev.smc}/><KV k="Gamma / IV" v={ev.gamma_iv}/></section>
      <section><h5>TRAP WARNING</h5>
        <KV k="Buyer trap" v={tr.buyers}/><KV k="Seller trap" v={tr.sellers}/><KV k="Liquidity sweep" v={tr.sweep}/><KV k="False breakout risk" v={tr.false_breakout}/>
        {tr.options?.map((x,i)=><p key={i} className="small warn">⚠ {x}</p>)}
        <h5>INVALIDATION</h5>
        <KV k="Underlying" v={n2(inv.underlying)}/><KV k="Premium" v={money(inv.premium)}/>
        {(inv.conditions||[]).map((x,i)=><p key={i} className="small">✕ {x}</p>)}</section>
    </div>
    <section><h5>REASON</h5><ul className="small xp-list">{(c.reasons||[]).map((x,i)=><li key={i}>{x}</li>)}</ul></section>
    <details><summary className="small">How the {c.score??'—'} points were given</summary>
      <div className="tablewrap"><table className="ta-table"><thead><tr><th>Part</th><th>Points</th><th>Why</th></tr></thead>
        <tbody>{(c.components||[]).map(x=><tr key={x.key}><td>{x.name}</td><td>{x.points} / {x.max}</td><td className="small">{x.why.join('; ')}</td></tr>)}</tbody></table></div>
      {c.other_side&&<p className="small muted">Other side {c.other_side.side}: {c.other_side.score}/100{c.other_side.gates?.length?' · '+c.other_side.gates.join('; '):''}</p>}</details>
  </article>;
}

function Chain({ch}){
  if(!ch?.available)return <p className="small ta-tested-warn">DATA UNAVAILABLE: {ch?.reason||'no option chain'}</p>;
  const rows=ch.heatmap||[];
  const mx=k=>Math.max(1,...rows.map(r=>Math.abs(r.ce[k]||0)),...rows.map(r=>Math.abs(r.pe[k]||0)));
  const mo=mx('oi'),mc=mx('oi_chg');
  const bar=(v,m,side)=><i className={'xp-heat '+side} style={{width:Math.min(100,100*Math.abs(v||0)/m)+'%'}}/>;
  const leg=(l,side)=><><td className="xp-cell">{bar(l.oi,mo,side)}<span>{bigu(l.oi)}</span></td>
    <td className={'xp-cell '+tone(l.oi_chg)}>{bar(l.oi_chg,mc,l.oi_chg>=0?'add':'cut')}<span>{big(l.oi_chg)}</span>{Number.isFinite(l.flow)&&<small className="muted"> ({big(l.flow)})</small>}</td>
    <td>{n2(l.ltp)} <small className={tone(l.chg_pct)}>{sg(l.chg_pct,1)}%</small></td><td>{n2(l.iv)}</td><td className="small">{l.position||'—'}</td></>;
  return <>
    <div className="xp-grid xp-mini">
      <KV k="PCR OI / change / volume" v={`${ch.pcr?.oi??'—'} / ${ch.pcr?.change??'—'} / ${ch.pcr?.volume??'—'}`}/>
      <KV k="PCR ATM±5 · yesterday" v={`${ch.pcr?.atm5??'—'} · ${ch.pcr?.previous??'—'}`}/>
      <KV k="Forward (put-call parity)" v={n2(ch.forward)}/><KV k="Max pain (descriptive only)" v={n0(ch.max_pain)}/>
      <KV k="ATM IV · skew" v={`${ch.atm_view?.iv??'—'}% · ${sg(ch.atm_view?.skew,2)}`}/>
      <KV k="IV percentile / rank" v={ch.iv_rank?.percentile!=null?`${ch.iv_rank.percentile} / ${ch.iv_rank.rank} (${ch.iv_rank.days} days)`:ch.iv_rank?.note}/>
      <KV k="Straddle · expected move" v={`${money(ch.atm_view?.straddle)} · ±${n0(ch.atm_view?.move_straddle)}`}/>
      <KV k="Expected expiry range" v={ch.atm_view?.range_straddle?`${n0(ch.atm_view.range_straddle[0])} – ${n0(ch.atm_view.range_straddle[1])}`:'—'}/>
      <KV k="Theta of the straddle" v={`${money(ch.atm_view?.theta_day)}/day (${ch.atm_view?.theta_pct??'—'}%)`}/>
      <KV k="IV since first read today" v={Number.isFinite(ch.iv_change)?sg(ch.iv_change,1)+'%':'—'}/>
    </div>
    <div className="tablewrap"><table className="ta-table xp-chain"><thead><tr><th>CE OI</th><th>CE OI chg</th><th>CE LTP</th><th>CE IV</th><th>CE reading</th><th className="xp-k">Strike</th><th>PE OI</th><th>PE OI chg</th><th>PE LTP</th><th>PE IV</th><th>PE reading</th></tr></thead>
      <tbody>{rows.map(r=><tr key={r.strike} className={r.strike===ch.atm?'xp-atm':''}>{leg(r.ce,'ce')}<td className="xp-k"><b>{n0(r.strike)}</b></td>{leg(r.pe,'pe')}</tr>)}</tbody></table></div>
    <p className="small muted">OI change is since yesterday{ch.flows_since?'; in brackets, since the previous five-minute snapshot':''}. Readings come from the premium and OI change together (price up and OI up on a call = long calls; price down and OI up = call writing).</p>
  </>;
}

function OI({d}){
  const ch=d.chain,f=d.futures||{},w=ch?.walls||{},g=ch?.gamma||{},m=ch?.migration;
  if(!ch?.available)return <p className="small ta-tested-warn">DATA UNAVAILABLE: {ch?.reason}</p>;
  const list=(xs,lab)=>(xs||[]).slice(0,3).map(x=><span key={x.strike} className="xp-pill">{n0(x.strike)} <small>{lab}{bigu(Math.abs(x.value??x.oi))}</small></span>);
  return <div className="xp-grid">
    <section><h5>FUTURES ({d.name})</h5>
      {f.available?<><KV k="Today" v={`${f.day?.label} (price ${sg(f.day?.price_pct)}%, OI ${sg(f.day?.oi_pct)}%)`} t={tone(f.day?.bias)}/>
        <KV k="Last 30 minutes" v={`${f.recent?.label} (price ${sg(f.recent?.price_pct)}%, OI ${sg(f.recent?.oi_pct)}%)`} t={tone(f.recent?.bias)}/>
        <KV k="Basis" v={`${sg(f.basis)} (${sg(f.basis_pct)}%)`}/><KV k="Relative volume" v={f.rvol_session}/></>
        :<p className="small ta-tested-warn">{f.reason||'Futures OI unavailable'}</p>}
      <h5>OPTION POSITIONING (TODAY'S OI CHANGE)</h5>
      {Object.entries(ch.bias?.buckets||{}).map(([k,v])=><KV key={k} k={k} v={big(v)}/>)}
      <KV k="Net reading" v={`${sg(ch.bias?.score)} (−1 bearish … +1 bullish)`} t={tone(ch.bias?.score)}/></section>
    <section><h5>WALLS AND MIGRATION</h5>
      <KV k="Resistance (call wall)" v={w.resistance?`${n0(w.resistance.strike)} · OI ${bigu(w.resistance.oi)} · chg ${big(w.resistance.oi_chg)}`:'—'}/>
      <KV k="Support (put wall)" v={w.support?`${n0(w.support.strike)} · OI ${bigu(w.support.oi)} · chg ${big(w.support.oi_chg)}`:'—'}/>
      <div className="xp-pills"><span className="small muted">Biggest call adds</span>{list(w.max_call_add,'+')}</div>
      <div className="xp-pills"><span className="small muted">Biggest put adds</span>{list(w.max_put_add,'+')}</div>
      <div className="xp-pills"><span className="small muted">Call unwinding</span>{list(w.call_unwinding,'−')}</div>
      <div className="xp-pills"><span className="small muted">Put unwinding</span>{list(w.put_unwinding,'−')}</div>
      <KV k="Strike migration" v={m?.text||'Needs a first snapshot today (taken on the first read)'}/>
      {(w.notes||[]).map((x,i)=><p key={i} className="small">• {x}</p>)}
      <h5>GAMMA (THEORETICAL)</h5>
      <KV k="Gamma near ATM±2" v={g.concentration_pct!=null?g.concentration_pct+'% of all':'—'}/>
      <KV k="Gamma-sensitive strikes" v={(g.sensitive||[]).map(x=>`${n0(x.strike)} (${x.share_pct}%)`).join(', ')||'—'}/>
      <KV k="Net sign · flip" v={`${g.net_sign||'—'} · ${g.flip?n0(g.flip):'no flip in ±3%'}`}/>
      <KV k="Pinning" v={ch.pinning?.text||(ch.pinning?.pinning?'Yes':'Not on expiry day / no pin')}/>
      <p className="small muted">{g.note}</p></section>
    {ch.unusual?.length>0&&<section className="xp-wide"><h5>UNUSUAL OI AND VOLUME</h5>
      <div className="tablewrap"><table className="ta-table"><thead><tr><th>Strike</th><th>Side</th><th>Why</th><th>Reading</th></tr></thead>
        <tbody>{ch.unusual.map((x,i)=><tr key={i}><td>{n0(x.strike)}</td><td><Chip t={x.side==='CE'?'up':'down'}>{x.side}</Chip></td><td className="small">{x.why.join('; ')}</td><td className="small">{x.position}</td></tr>)}</tbody></table></div></section>}
  </div>;
}

const Keys=({rows})=>rows?.length?<><h5>KEY LEVELS</h5><div className="xp-grid xp-mini">{rows.map(x=><KV key={x.name} k={x.name} v={`${n2(x.level)} (${sg(x.distance_pct)}%)`}/>)}</div></>:null;

function SMC({p}){
  if(!p?.available)return <p className="small ta-tested-warn">DATA UNAVAILABLE: {p?.reason}</p>;
  const s5=p.smc5||{},s15=p.smc15||{};
  const zones=(xs,lab)=>(xs||[]).map((z,i)=><tr key={lab+i}><td>{lab}</td><td>{z.type}</td><td><Chip t={sideTone(z.side)}>{z.side}</Chip></td><td>{n2(z.low)} – {n2(z.high)}</td><td className="small">{z.state}</td><td className="small muted">{z.when}</td></tr>);
  return <>
    <div className="tablewrap"><table className="ta-table"><thead><tr><th>Timeframe</th><th>Regime</th><th>Score</th><th>ADX</th><th>RSI 14 / 7</th><th>Supertrend</th><th>RVOL</th><th>BB squeeze</th></tr></thead>
      <tbody>{TFS.filter(t=>p.regimes?.[t]).map(t=>[t,p.regimes[t]]).map(([t,r])=><tr key={t}><td>{t}</td><td className={tone(r.score)}>{r.label}</td><td>{sg(r.score,0)}</td><td>{r.adx??'—'}</td><td>{r.rsi14??'—'} / {r.rsi7??'—'}</td><td className={r.supertrend==='up'?'up':r.supertrend==='down'?'down':''}>{r.supertrend||'—'}</td><td>{r.rvol??'—'}</td><td>{r.bb_squeeze_pct!=null?r.bb_squeeze_pct+'%':'—'}</td></tr>)}</tbody></table></div>
    <p className="small">Bias 15m/60m <b className={tone(p.htf)}>{p.htf_word} ({sg(p.htf,0)})</b> · execution 3m/5m <b className={tone(p.exec)}>{p.exec_word} ({sg(p.exec,0)})</b>{p.conflict?' · the two disagree':''}</p>
    <div className="xp-grid">
      <section><h5>STRUCTURE (5m)</h5>
        {(s5.events||[]).map((e,i)=><p key={i} className="small"><Chip t={e.dir==='up'?'up':'down'}>{e.kind} {e.dir}</Chip> {n2(e.level)} · {e.scope} · {e.bars_ago} candles ago</p>)}
        {s5.mss&&<p className="small warn">{s5.mss.text}</p>}
        <KV k="15m range" v={s15.range?`${s15.range.zone} (${n2(s15.range.low)} – ${n2(s15.range.high)}, EQ ${n2(s15.range.eq)})`:'—'}/>
        <KV k="Swings" v={(s5.swings||[]).map(w=>`${w.label||''} ${n2(w.price)}`).join(' → ')}/>
        <KV k="VWAP / anchored" v={p.vwap?`${n2(p.vwap.vwap)} / from low ${n2(p.vwap.avwap_low)}, from high ${n2(p.vwap.avwap_high)}${p.vwap.event?' · '+p.vwap.event:''}`:'—'}/>
        <KV k="Volume profile" v={p.vwap?.profile?`POC ${n2(p.vwap.profile.poc)} · VAH ${n2(p.vwap.profile.vah)} · VAL ${n2(p.vwap.profile.val)}`:'—'}/></section>
      <section><h5>LIQUIDITY MAP</h5>
        {(p.liquidity||[]).slice(0,10).map((x,i)=><KV key={i} k={`${x.side} · ${x.name}`} v={`${n2(x.level)} (${sg(x.distance_pct)}%)`} t={x.side==='BSL'?'up':'down'}/>)}
        <h5>BREAKOUTS</h5>
        {(p.breakouts||[]).map((b,i)=><p key={i} className="small"><Chip t={b.verdict>0?'up':b.verdict<0?'down':'warn'}>{b.direction==='up'?'↑':'↓'} {b.name}</Chip> {n2(b.level)} · {b.state}</p>)}</section>
    </div>
    <div className="tablewrap"><table className="ta-table"><thead><tr><th/><th>Type</th><th>Side</th><th>Zone</th><th>State</th><th>Made</th></tr></thead>
      <tbody>{zones(s5.fvgs,'FVG 5m')}{zones(s5.blocks,'Block 5m')}{zones(s15.fvgs,'FVG 15m')}{zones(s15.blocks,'Block 15m')}</tbody></table></div>
  </>;
}

const Radar=({rows})=>rows?.length?<div className="xp-radar">{rows.map((r,i)=><div key={i} className={'xp-radar-row '+stateTone(r.state)}>
  <div><Chip t={stateTone(r.state)}>{r.state}</Chip> <b>{r.name}</b> <Chip t={sideTone(r.side)}>{r.side}</Chip>{r.level?<span className="small muted"> at {n2(r.level)}</span>:null}</div>
  <ul className="small xp-list">{r.evidence.map((e,j)=><li key={j}>{e}</li>)}</ul>{r.why&&<p className="small muted">{r.why}</p>}</div>)}</div>
  :<p className="small muted">No pattern is forming now. The radar checks 13 patterns every refresh; CONFIRMED needs price, volume or OI together, never one candle or one OI change.</p>;

const SIDE={1:'traps a CE buy','-1':'traps a PE buy',0:'traps both sides'};
function ExpiryTraps({x}){
  if(!x)return null;
  const items=x.items||[];
  return <div className={'xp-traps'+(x.enforced&&items.length?' xp-gates':'')}>
    <h5>EXPIRY-DAY TRAP CHECK</h5>
    {items.length?<ul className="small xp-list">{items.map((t,i)=><li key={i}><b>{t.rule}</b> ({SIDE[t.side]}{t.at?`, ${t.at}`:''}{(x.shown_only||[]).includes(t.rule)?', shown only: it did not help in the back-test':''}): {t.text}</li>)}</ul>
      :<p className="small muted">No trap found now: no fake break of last week's or yesterday's high/low or the opening range, no stop hunt at the OI walls, no premium collapse, no whipsaw, no weaker-volume new high/low and no unfollowed volume spike.</p>}
    <p className="small muted">{x.note} The rules and their back-test are in Help → Expiry tool.</p>
  </div>;
}

function Traps({t}){
  const parts=[['buyers','Trapped buyers'],['sellers','Trapped sellers'],['sweeps','Liquidity sweeps'],['false_breakout_risk','False-breakout risk'],['options','Option traps']];
  const any=parts.some(([k])=>t?.[k]?.length);
  return any?<div className="xp-grid">{parts.filter(([k])=>t[k]?.length).map(([k,l])=><section key={k}><h5>{l.toUpperCase()}</h5><ul className="small xp-list">{t[k].map((x,i)=><li key={i}>{x}</li>)}</ul></section>)}</div>
    :<p className="small muted">No trap detected now.</p>;
}

const Div=({rows})=>rows?.length?<div className="tablewrap"><table className="ta-table"><thead><tr><th>Indicator</th><th>TF</th><th>Price</th><th>Volume / indicator</th><th>Type</th><th>Confirmation</th><th>Implication</th></tr></thead>
  <tbody>{rows.map((r,i)=><tr key={i}><td>{r.indicator}</td><td>{r.timeframe}</td><td className="small">{r.price}</td><td className="small">{r.volume}</td><td className={tone(r.bias)}>{r.type}</td><td className="small">{r.status}</td><td className="small">{r.implication}</td></tr>)}</tbody></table></div>
  :<p className="small muted">No divergence on the checked timeframes.</p>;

const tcell=c=>!c||!c.n?'—':`${c.n} · ${sg(c.diff)}`;
function TrapStudy({t}){
  const b=t.base||{},rp=t.replay||{};
  return <>
    <h5>EXPIRY-DAY TRAPS: BACK-TEST</h5>
    <p className="small muted">Every 15 minutes on past expiry days: what happened in the next 60 minutes when a rule blocked a side, against all moments.
      NIFTY: the ATM option's change in % of the premium (all moments {sg(b.EARLIER?.nifty_all)}% earlier, {sg(b.LATER?.nifty_all)}% later). F&amp;O shares
      on monthly expiry days: price move in the side's direction, basis points (all {sg(b.EARLIER?.shares_all)} / {sg(b.LATER?.shares_all)}).
      Cells: blocked moments · difference from all. Below zero = the rule kept you out of worse moments. A two-sided rule blocks both directions, so a share column reads 0 by construction; the NIFTY option columns judge it.</p>
    <div className="tablewrap"><table className="ta-table"><thead><tr><th>Rule</th><th>NIFTY earlier</th><th>NIFTY later</th><th>Shares earlier</th><th>Shares later</th></tr></thead>
      <tbody>{t.rows.map(r=><tr key={r.rule}><td>{r.rule}</td>{['nifty_earlier','nifty_later','shares_earlier','shares_later'].map(k=>
        <td key={k} className={r[k]?.n>=30?tone(-(r[k].diff||0)):'muted'} title={r[k]?.verdict||''}>{tcell(r[k])}</td>)}</tr>)}</tbody></table></div>
    {['EARLIER','LATER'].map(k=>rp[k]?.without&&<p key={k} className="small">Study variant on {k==='EARLIER'?'the earlier period':'the later year (read once before)'}: expiry days {rp[k].expiry_days_without.trades} trades, {sg(rp[k].expiry_days_without.expectancy)}% per trade without the trap gate; {rp[k].expiry_days_with.trades} trades, {sg(rp[k].expiry_days_with.expectancy)}% with it. The {rp[k].removed.n} trades it removed averaged {sg(rp[k].removed.mean_pct)}%.
      {rp[k].no_expiry_day_buys&&<> With no option buys on expiry day (the rule now in force): {rp[k].no_expiry_day_buys.trades} trades, {sg(rp[k].no_expiry_day_buys.expectancy)}% per trade (all days {sg(rp[k].without.expectancy)}%), {rs(rp[k].no_expiry_day_buys.net_rupees_1lot)} on 1 lot.</>}</p>)}
    {(t.verdicts||[]).map((v,i)=><p key={i} className="small ta-tested-warn">{v}</p>)}
    {t.note&&<p className="small muted">{t.note}</p>}
  </>;
}

function Perf(){
  const [p,setP]=useState(null),[err,setErr]=useState('');
  useEffect(()=>{call(API+'/performance').then(setP).catch(x=>setErr(x.message));},[]);
  if(err)return <p className="small ta-tested-warn">{err}</p>;
  if(!p)return <p className="small muted">Loading…</p>;
  const bt=p.backtest;
  return <>
    <Six x={p.six}/>
    <details><summary className="small">The older nine-part checklist: back-test, traps and live record</summary>
    {bt?<><h5>BACK-TEST (NIFTY weekly ATM options, {bt.period})</h5>
      <div className="xp-grid xp-mini"><KV k="Trades" v={bt.trades}/><KV k="Win rate" v={bt.win_rate+'%'}/><KV k="Profit factor" v={bt.profit_factor}/><KV k="Expectancy" v={sg(bt.expectancy)+'% per trade'}/>
        <KV k="Max drawdown (1 lot)" v={rs(bt.max_dd)}/><KV k="Net on 1 lot" v={rs(bt.net_rupees_1lot)} t={tone(bt.net_rupees_1lot)}/>
        <KV k="Avg win / loss" v={`${sg(bt.avg_win)}% / ${sg(bt.avg_loss)}%`}/></div>
      {bt.by&&<div className="tablewrap"><table className="ta-table"><thead><tr><th>Group</th><th>Trades</th><th>Win</th><th>Avg</th></tr></thead>
        <tbody>{Object.entries(bt.by).map(([k,v])=><tr key={k}><td>{k}</td><td>{v.n}</td><td>{v.win}%</td><td className={tone(v.avg)}>{sg(v.avg)}%</td></tr>)}</tbody></table></div>}
      {p.backtest_later&&<p className="small">Later year {p.backtest_later.period} (read once, after the choice): {p.backtest_later.trades} trades, win {p.backtest_later.win_rate}%, PF {p.backtest_later.profit_factor}, expectancy {sg(p.backtest_later.expectancy)}% per trade, {rs(p.backtest_later.net_rupees_1lot)} on 1 lot.</p>}
      <p className="small ta-tested-warn">{bt.note}</p></>
      :<p className="small ta-tested-warn">No back-test result saved yet.</p>}
    {p.traps&&<TrapStudy t={p.traps}/>}
    <h5>LIVE RECORD OF THE NINE-PART CHECKLIST</h5>
    <div className="xp-grid xp-mini"><KV k="Issued" v={p.issued}/><KV k="Closed" v={p.closed}/><KV k="Win rate" v={p.win_rate!=null?p.win_rate+'%':'—'}/><KV k="Profit factor" v={p.profit_factor??'—'}/><KV k="Expectancy" v={p.expectancy!=null?sg(p.expectancy)+'%':'—'}/></div>
    {p.rows?.length>0&&<div className="tablewrap"><table className="ta-table"><thead><tr><th>Day</th><th>Underlying</th><th>Option</th><th>Score</th><th>Entry</th><th>Stop</th><th>Result</th></tr></thead>
      <tbody>{p.rows.map(r=><tr key={r.id}><td>{r.day}</td><td>{r.underlying}</td><td>{r.card.strike} {r.card.side}</td><td>{r.card.score}</td><td>{money(r.card.entry)}</td><td>{money(r.card.stop)}</td>
        <td className={tone(r.outcome?.pct)}>{r.outcome?`${sg(r.outcome.pct)}% (${r.outcome.why})`:'open'}</td></tr>)}</tbody></table></div>}
    <p className="small muted">Live results use five-minute chain snapshots, so a touch between snapshots can be missed; percentages are on the premium and before costs.</p>
    </details>
  </>;
}

function Six({x}){
  if(!x)return null;
  const s=x.study;
  return <><h5>THE SIX ENGINES</h5>
    {s&&<><p className="small">{s.text}</p><div className="tablewrap"><table className="ta-table"><thead><tr><th>On past NIFTY options</th><th>Trades</th><th>Won</th><th>Average a trade</th><th>95% range</th><th>Profit factor</th><th>Biggest fall</th></tr></thead>
      <tbody>{s.rows.map((r,i)=><tr key={i}><td>{r.name}</td><td>{r.trades}</td><td>{r.won!=null?r.won+'%':'—'}</td><td className={tone(r.avg)}>{r.avg!=null?sg(r.avg)+'%':'—'}</td><td>{r.low!=null?`${sg(r.low)} to ${sg(r.high)}`:'—'}</td><td>{r.pf??'—'}</td><td>{r.drawdown!=null?r.drawdown+'%':'—'}</td></tr>)}</tbody></table></div></>}
    <p className="small"><b>Live candidates since 2 January 2027:</b> {x.issued} candidate{x.issued===1?'':'s'}, {x.closed} finished{x.closed?<>, {x.win_rate}% won, {sg(x.expectancy)}% on average, profit factor {x.profit_factor??'—'}, biggest fall {x.drawdown}%</>:null}.</p>
    {x.rows?.length>0&&<div className="tablewrap"><table className="ta-table"><thead><tr><th>Day</th><th>Underlying</th><th>Option</th><th>Score</th><th>Regime</th><th>Entry</th><th>SL1</th><th>Result</th></tr></thead><tbody>{x.rows.map(r=><tr key={r.id}><td>{r.day}</td><td>{r.underlying}</td><td>{r.card.strike} {r.card.side}</td><td>{r.card.score}</td><td>{r.card.regime}</td><td>{money(r.card.entry)}</td><td>{money(r.card.stop)}</td><td className={tone(r.outcome?.pct)}>{r.outcome?`${sg(r.outcome.pct)}% (${r.outcome.why})`:'open'}</td></tr>)}</tbody></table></div>}</>;
}

function StockRadar({pick}){
  const [s,setS]=useState(null);
  useEffect(()=>{const go=()=>call(API+'/stocks').then(setS).catch(()=>{});go();const id=setInterval(go,60000);return()=>clearInterval(id);},[]);
  if(!s)return null;
  const list=(xs,t)=>xs.map(r=><button type="button" key={r.symbol} className="xp-stock" onClick={()=>pick(r.symbol)}>
    <b>{r.symbol}</b><span className={t}>{r.label}</span><small>price {sg(r.price_pct)}% · OI {sg(r.oi_pct)}%</small></button>);
  return <div className="xp-stocks">
    <p className="small muted">{s.status}{s.updated_at?` · read ${time(s.updated_at)}`:''}. Every F&O stock future is read in one batch every 10 minutes; the strongest four each way get the full expiry analysis every 15 minutes.</p>
    {s.deep?.length>0&&<div className="tablewrap"><table className="ta-table"><thead><tr><th>Rank</th><th>Stock</th><th>Signal</th><th>Score</th><th>Option</th><th>Spread</th><th>Futures</th><th>Trend</th></tr></thead>
      <tbody>{s.deep.map((r,i)=><tr key={r.name} onClick={()=>pick(r.name)} className="xp-click"><td>{i+1}</td><td><b>{r.name}</b></td>
        <td>{r.error?<span className="small muted">{r.error}</span>:<Chip t={String(r.signal).startsWith('BUY')?sideTone(r.direction):'flat'}>{r.signal}</Chip>}</td>
        <td>{r.score??'—'}</td><td>{r.symbol||'—'} {r.premium?money(r.premium):''}</td><td>{r.spread_pct!=null?r.spread_pct+'%':'—'}</td><td className="small">{r.futures}</td><td className="small">{r.trend}</td></tr>)}</tbody></table></div>}
    {(s.bullish?.length>0||s.bearish?.length>0)&&<div className="xp-grid"><section><h5>BULLISH BUILD-UP (LONG BUILD-UP, SHORT COVERING)</h5><div className="xp-stock-list">{list(s.bullish||[],'up')}</div></section>
      <section><h5>BEARISH BUILD-UP (SHORT BUILD-UP, LONG UNWINDING)</h5><div className="xp-stock-list">{list(s.bearish||[],'down')}</div></section></div>}
  </div>;
}

export default function Expiry({tab='index',name:fixed='',start=''}){
  const stocks=tab==='stocks';
  const [name,setName]=useState(stocks?start:fixed||'NIFTY'),[expiry,setExpiry]=useState(''),[view,setView]=useState('intel'),[more,setMore]=useState(false);
  const [d,setD]=useState(null),[sum,setSum]=useState(null),[busy,setBusy]=useState(false),[msg,setMsg]=useState('');
  const [book,setBook]=usePaperBook();
  const cur=useRef(null);
  const load=async(nm=name,ex=expiry,quiet=false,refresh=false)=>{
    if(!nm)return;if(!quiet){setBusy(true);setMsg('');}
    try{const q=new URLSearchParams({name:nm});if(ex)q.set('expiry',ex);if(refresh)q.set('refresh','1');else if(!quiet&&!ex)q.set('kept','1');
      const r=await call(API+'/analyse?'+q);setD(r);cur.current={nm,ex};if(!quiet){setExpiry(r.expiry);if(r.kept>45&&r.market==='LIVE')load(nm,ex,true);}}      // the background reading is there at once; a new one follows
    catch(x){if(!quiet)setMsg(x.message);}finally{if(!quiet)setBusy(false);}};
  useEffect(()=>{if(fixed){load(fixed,'');return;}if(stocks&&start){load(start,'');return;}if(!stocks){load('NIFTY','');const go=()=>call(API+'/summary').then(setSum).catch(()=>{});go();const id=setInterval(go,60000);return()=>clearInterval(id);}},[]);
  // While the market is open the analysis refreshes every 60 seconds (the server reuses reads younger than 45 seconds).
  useEffect(()=>{if(d?.market!=='LIVE')return;const id=setInterval(()=>{const c=cur.current;if(c)load(c.nm,c.ex,true);},60000);return()=>clearInterval(id);},[d?.market,d?.name,d?.expiry]);
  const pick=nm=>{setName(nm);setExpiry('');load(nm,'');};
  const paper=async rule=>{setBusy(true);setMsg('');try{setBook(await call('/api/v1/technical/paper/expiry',{name:d.name,expiry:d.expiry,...(rule==='six'&&{rule})}));}catch(x){setMsg(x.message);}finally{setBusy(false);}};
  const close=async id=>{setBusy(true);try{setBook(await call('/api/v1/technical/paper/'+id+'/close',{}));}catch(x){setMsg(x.message);}finally{setBusy(false);}};
  return <section className="section xp" aria-label="Expiry tool">
    <div className="ta-paper-head"><h3>Expiry tool · institutional read of {stocks?'F&O stock':'index and crude'} options</h3>
      <span className="small muted">Six engines give a CE and a PE score out of 100. Read-only; no order is placed.</span></div>
    <TopThree stocks={stocks} pick={fixed?null:pick}/>
    {!stocks&&!fixed&&<Tiles sum={sum} pick={pick} active={d?.name}/>}
    {stocks&&<details className="small"><summary>Build-up in all F&O futures, and the shares read in full</summary><StockRadar pick={pick}/></details>}
    <form className="ta-search-row" onSubmit={ev=>{ev.preventDefault();load(name.trim(),expiry,false,true);}}>
      {stocks?<input value={name} onChange={ev=>setName(ev.target.value.toUpperCase().replace(/[^A-Z0-9&-]/g,''))} placeholder="F&O stock, e.g. RELIANCE" maxLength={20} aria-label="Stock"/>
        :fixed?<b>{fixed}</b>:<select value={name} aria-label="Underlying" onChange={ev=>pick(ev.target.value)}>{PICKS.map(([v,t])=><option key={v} value={v}>{t}</option>)}</select>}
      {d?.expiries?.length>0&&d.name===name&&<select value={expiry} aria-label="Expiry" onChange={ev=>{setExpiry(ev.target.value);load(name,ev.target.value);}}>
        {d.expiries.map(x=><option key={x} value={x}>{new Date(x+'T00:00:00').toLocaleDateString('en-IN',{day:'numeric',month:'short',year:'2-digit'})}{x===d.built.slice(0,10)?' (expiry day)':''}</option>)}</select>}
      <button type="submit" className="refresh-btn" disabled={busy||!name}>Analyse</button>
      {busy&&<span className="small muted">Reading candles, futures and the option chain (10 to 60 seconds; longer while other scans are running)…</span>}
    </form>
    {msg&&<p className="small ta-tested-warn" role="alert">{msg}</p>}
    {d&&<div className="xp-term">
      <div className="xp-status small"><b>{d.name}</b> {n2(d.spot)} · {d.exchange} · {d.expiry} expiry · {d.market==='LIVE'?<span className="up">live</span>:<span className="muted">market closed</span>} · read {time(d.built)}
        {Object.entries(d.data||{}).map(([k,v])=><Chip key={k} t={v?'up':'down'}>{k.replace('_',' ')} {v?'✓':'UNVERIFIED'}</Chip>)}</div>
      {(d.notes||[]).map((x,i)=><p key={i} className="small warn">{x}</p>)}
      <nav className="xp-views" role="tablist">{[...VIEWS,...(more||MORE.some(([k])=>k===view)?MORE:[])].map(([k,l])=><button type="button" role="tab" aria-selected={view===k} key={k} className={view===k?'on':''} onClick={()=>setView(k)}>{l}
        {k==='radar'&&d.radar?.length?<small> {d.radar.length}</small>:null}</button>)}<button type="button" aria-expanded={more} onClick={()=>setMore(!more)}>{more?'Fewer views':'More views'}</button></nav>
      {view==='intel'&&<Intel x={d.intel} market={d.market} busy={busy} paper={()=>paper('six')} onRisk={()=>load(d.name,expiry,true,true)}/>}
      {view==='time'&&<History name={d.name}/>}
      {view==='card'&&<><p className="small muted">The older checklist of nine parts. The plan at the top of Index Options uses its entry trigger; the decision of this tool is under Signal.</p><Card d={d} busy={busy} paper={paper}/></>}
      {view==='smart'&&<><BuildupCard b={d.buildup} name={d.name}/><p className="small ta-tested-warn">{d.buildup?.tested?.label}</p></>}
      {view==='chain'&&<Chain ch={d.chain}/>}
      {view==='oi'&&<OI d={d}/>}
      {view==='smc'&&<><Keys rows={d.intel?.key_levels}/><SMC p={d.price}/></>}
      {view==='radar'&&<Radar rows={d.radar}/>}
      {view==='traps'&&<Traps t={d.traps}/>}
      {view==='div'&&<Div rows={d.divergences}/>}
      {view==='perf'&&<Perf/>}
      <p className="small ta-tested-warn">{view==='card'?d.card?.not_proven:d.intel?.tested||'Watch-only: not proven.'} The score is a weighted checklist, not a probability or a trained AI model. {d.disclaimer}</p>
    </div>}
    <PaperTrades book={book&&{...book,closed:[],recent:null}} onClose={close} busy={busy} bare/>
  </section>;
}
