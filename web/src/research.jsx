// INSTITUTIONAL RESEARCH (continuation spec, Phase 10): ten tabs for one company, read from the app's own engines:
// the chart link (Dhan candles, drawings, period levels), the Technical Analysis, the fundamental report and the
// combined assessment. Nothing here works anything out: every number comes from those engines with its source.
import React,{useEffect,useMemo,useRef,useState} from 'react';
import {SMC,Volume} from './technical.jsx';
import {Report,Combined} from './fundamental.jsx';

export const TABS=['Live Chart Analysis','Trendline Analysis','Support & Resistance','Previous Week OHLC','Fibonacci & Harmonic Patterns',
  'SMC Analysis','Volume & Divergence','Fundamental Analysis','Valuation Dashboard','Combined Investment Assessment'];
const TFS=[['5m','5 min'],['15m','15 min'],['1h','1 hour'],['1D','Daily'],['1W','Weekly']];
const LAYERS=[['zones','Zones'],['trendlines','Trendlines'],['channels','Channels'],['pitchfork','Pitchfork'],['fibonacci','Fibonacci'],
  ['patterns','Patterns'],['harmonics','Harmonics'],['levels','Previous week & day'],['levels_all','Other period levels']];
const LAYERS_ON=new Set(['zones','trendlines','channels','pitchfork','fibonacci','patterns','harmonics','levels']);
const COLOR={trendlines:'#f59e0b',channels:'#22d3ee',pitchfork:'#c084fc',fibonacci:'#facc15',patterns:'#e879f9',harmonics:'#a3e635',levels:'#94a3b8'};
const LEVEL_COLOR={PW:'#f59e0b',PD:'#38bdf8',CD:'#a78bfa',OR:'#f472b6',PM:'#34d399',PQ:'#fb7185'};

async function get(url,options){const r=await fetch(url,{cache:'no-store',...options});const d=await r.json();if(!r.ok)throw Error(d.error||'Request failed');return d;}
const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const money=v=>Number.isFinite(v)?'₹'+n2(v):'—';
const pct=v=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+'%':'—';
const dirWord=d=>d>0?'Up':d<0?'Down':'Either way';
const when=s=>s?new Date(s).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',year:'numeric',hour:'numeric',minute:'2-digit'}):'—';
const tgt=t=>t==null?'—':typeof t==='object'?`${money(t.price)}${t.basis?' ('+t.basis+')':''}`:money(t);
const verdict=tested=>{if(!tested)return 'not back-tested';const parts=Object.entries(tested).filter(([,v])=>v).map(([k,v])=>`${k.toLowerCase()}: ${v.works?'worked':'lost after costs'}${v.earlier?.pf?' (PF '+v.earlier.pf+')':''}`);return parts.join(' · ')||'not back-tested';};

function Pending({busy,error,what,children}){
  if(error)return <p className="notice warning" role="alert">{what}: {error}</p>;
  if(busy)return <p className="small muted">Loading {what}…</p>;
  return children||<p className="small muted">{what}: not loaded.</p>;
}

// The candles of the chosen timeframe with every drawing on them, in the drawings' own candle positions.
export function ResearchChart({chart,drawings,levels,layers}){
  const [hover,setHover]=useState(null);
  const ref=useRef(null);
  const rows=chart?.candles||[];
  if(!rows.length)return <p className="empty">No candles for the chart.</p>;
  const W=1000,H=430,P={l:8,r:86,t:14,b:24},n=rows.length;
  const lastDone=n-1-(chart.last_forming?1:0);
  const idx=back=>lastDone-back;
  let lo=Math.min(...rows.map(r=>r.l)),hi=Math.max(...rows.map(r=>r.h));const pad=(hi-lo)*.08;lo-=pad;hi+=pad;
  const y=v=>P.t+(hi-v)/(hi-lo)*(H-P.t-P.b),bw=(W-P.l-P.r)/(n+4),x=i=>P.l+(i+.5)*bw,right=x(n+3);
  const inView=v=>Number.isFinite(v)&&v>=lo&&v<=hi;
  const ds=(drawings?.drawings||[]).filter(dw=>layers[dw.layer]);
  const shapes=[];
  for(const dw of ds){
    const col=COLOR[dw.layer]||'#e5e7eb',broken=String(dw.status||'').startsWith('BROKEN')||String(dw.status||'').startsWith('FAILED');
    if(dw.type==='zone'){const b=dw.boundaries;if(b.high<lo||b.low>hi)continue;const x1=Math.max(P.l,x(idx(dw.start?.back??n)));
      shapes.push(<g key={'z'+shapes.length}><rect x={x1} width={right-x1} y={y(Math.min(b.high,hi))} height={Math.max(2,y(Math.max(b.low,lo))-y(Math.min(b.high,hi)))}
        className={'ir-zone '+(dw.role||'inside')}/><text x={x1+4} y={y(Math.min(b.high,hi))+11} className="ir-label">{dw.name}</text></g>);}
    else if(dw.type==='fibonacci'){for(const l of dw.levels||[]){if(!inView(l.price))continue;const x1=Math.max(P.l,x(idx(dw.start?.back??n)));
      shapes.push(<g key={'f'+shapes.length}><line x1={x1} x2={right} y1={y(l.price)} y2={y(l.price)} stroke={col} strokeDasharray="2 3"/>
        <text x={right-2} y={y(l.price)-2} textAnchor="end" className="ir-label">{l.label} {n2(l.price)}</text></g>);}}
    else if(dw.boundaries?.points){const pts=dw.boundaries.points.map(p=>[x(idx(p.back)),y(p.price),p.label]).filter(p=>p[0]>=P.l);
      if(pts.length>1)shapes.push(<g key={'h'+shapes.length}><polyline points={pts.map(p=>p[0]+','+p[1]).join(' ')} fill="none" stroke={col}/>
        {pts.map((p,i)=><text key={i} x={p[0]+3} y={p[1]-3} className="ir-label">{p[2]}</text>)}</g>);
      const z=dw.boundaries.prz;if(z&&z.high>=lo&&z.low<=hi)shapes.push(<rect key={'p'+shapes.length} x={pts.length?pts[pts.length-1][0]:P.l} width={right-(pts.length?pts[pts.length-1][0]:P.l)}
        y={y(Math.min(z.high,hi))} height={Math.max(2,y(Math.max(z.low,lo))-y(Math.min(z.high,hi)))} className="ir-prz"/>);}
    else if(Array.isArray(dw.boundaries)){dw.boundaries.forEach((ln,k)=>{if(!ln?.p1||!ln?.p2)return;
      const i1=idx(ln.p1.back),i2=idx(ln.p2.back);if(i1===i2)return;const s=(ln.p2.price-ln.p1.price)/(i2-i1);const at=i=>ln.p1.price+s*(i-i1);
      const a=Math.max(i1,0),b=n+3;shapes.push(<g key={'l'+shapes.length+'_'+k}><line x1={x(a)} y1={y(at(a))} x2={x(b)} y2={y(at(b))} stroke={col} strokeDasharray={broken?'6 4':''} strokeWidth="1.4"/>
        {k===0&&<text x={x(b)-2} y={y(at(b))-3} textAnchor="end" className="ir-label">{String(dw.name).split(' (')[0]}</text>}</g>);});}
  }
  const key=k=>k.startsWith('PW')||k.startsWith('PD');
  const lvls=Object.entries(levels?.flat||{}).filter(([k,v])=>inView(v)&&(key(k)?layers.levels:layers.levels_all));
  lvls.sort((a,b)=>b[1]-a[1]);
  let lastY=-99;const lvlShapes=lvls.map(([k,v])=>{let ty=y(v)-2;if(ty-lastY<10)ty=lastY+10;lastY=ty;const col=LEVEL_COLOR[k.slice(0,2)]||COLOR.levels;
    return <g key={'v'+k}><line x1={P.l} x2={W-P.r} y1={y(v)} y2={y(v)} stroke={col} strokeDasharray={k.endsWith('E')?'5 4':''} strokeWidth="1"/>
      <text x={W-P.r+4} y={ty} className="ir-level">{k} {n2(v)}</text></g>;});
  const ticks=[0,1,2,3,4,5].map(k=>lo+(hi-lo)*k/5);
  const move=ev=>{const r=ref.current.getBoundingClientRect();const i=Math.floor(((ev.clientX-r.left)/r.width*W-P.l)/bw);setHover(i>=0&&i<n?i:null);};
  const h=rows[hover??n-1];
  const t=new Date(h.t*1000);
  return <div className="ir-chart">
    <div className="ta-chart-legend"><span>{t.toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',year:'2-digit',hour:'2-digit',minute:'2-digit'})}</span>
      <span>O {n2(h.o)}</span><span>H {n2(h.h)}</span><span>L {n2(h.l)}</span><span className={h.c>=h.o?'up':'down'}>C {n2(h.c)}</span>
      {hover==null&&chart.last_forming&&<span className="muted">last candle still forming: drawings use completed candles only</span>}</div>
    <svg ref={ref} viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Candle chart with drawings and period levels" onMouseMove={move} onMouseLeave={()=>setHover(null)}>
      {ticks.map((v,i)=><g key={i}><line x1={P.l} x2={W-P.r} y1={y(v)} y2={y(v)} className="ta-grid"/><text x={W-P.r+4} y={y(v)+4} className="ta-axis">{n2(v)}</text></g>)}
      {shapes}{lvlShapes}
      {rows.map((r,i)=>{const up=r.c>=r.o;const top=y(Math.max(r.o,r.c)),bot=y(Math.min(r.o,r.c));
        return <g key={i} className={up?'ta-up':'ta-down'} opacity={i>lastDone?.55:1}><line x1={x(i)} x2={x(i)} y1={y(r.h)} y2={y(r.l)}/>
          <rect x={x(i)-Math.max(1,bw*.34)} width={Math.max(1.5,bw*.68)} y={top} height={Math.max(1,bot-top)}/></g>;})}
      {hover!=null&&<line x1={x(hover)} x2={x(hover)} y1={P.t} y2={H-P.b} className="ta-cross"/>}
      {[0,Math.floor(n/3),Math.floor(2*n/3),n-1].map(i=><text key={'d'+i} x={Math.min(x(i),W-P.r-60)} y={H-6} className="ta-axis">
        {new Date(rows[i].t*1000).toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short'})}</text>)}
    </svg>
  </div>;
}

function DrawingTable({items,empty}){
  if(!items.length)return <p className="small muted">{empty}</p>;
  return <div className="tablewrap"><table className="ir-table"><thead><tr>{['Drawing','From → to','Breakout level','Direction','Status','Confirmation','Invalidation','Target','Quality','Back-test'].map(h=><th key={h}>{h}</th>)}</tr></thead>
    <tbody>{items.map((dw,i)=><tr key={i}><td><b>{dw.name}</b><div className="small muted">{dw.timeframe} · {dw.observation||''}</div></td>
      <td className="small">{dw.start?.at} {money(dw.start?.price)} → {dw.end?.at} {money(dw.end?.price)}</td><td>{money(dw.breakout_level)}</td><td>{dirWord(dw.direction)}</td>
      <td>{dw.status}</td><td className="small">{dw.confirmation}</td><td className="small">{dw.invalidation}</td><td className="small">{tgt(dw.target)}</td>
      <td>{dw.quality?.score??'—'}</td><td className="small muted">{verdict(dw.tested)}</td></tr>)}</tbody></table></div>;
}

function LiveChart({data,busy,err,tf,setTf,layers,setLayers,live}){
  const dr=data.drawings;
  return <>
    <div className="ir-toolbar">{TFS.map(([k,l])=><button key={k} type="button" className={'direction-tab '+(k===tf?'is-active':'')} onClick={()=>setTf(k)}>{l}</button>)}
      <span className="ir-sep"/>{LAYERS.map(([k,l])=><label key={k} className="small ir-layer"><input type="checkbox" checked={!!layers[k]} onChange={ev=>setLayers({...layers,[k]:ev.target.checked})}/>
        <i style={{background:COLOR[k]||COLOR.levels}}/>{l}</label>)}</div>
    <Pending busy={busy.chart} error={err.chart} what="candles"><ResearchChart chart={data.chart} drawings={dr} levels={data.levels} layers={layers}/></Pending>
    <p className="small muted">{data.chart?.source} · {data.chart?.count} candles of {tf}{live?' · updates every minute while the last candle is forming':''}.
      The AI Chart Reader draws the same zones, lines and levels on your broker's chart.</p>
    <Pending busy={busy.drawings} error={err.drawings} what="drawings and guide">{dr&&<div className="ta-grid2">
      <div className="ta-card"><h4>Guide · {dr.tf}</h4>{dr.status!=='READ'?<p className="small">{dr.reason}</p>:<>
        <ul className="ta-list">{(dr.guide?.summary||[]).map((s,i)=><li key={i}>{s}</li>)}</ul>
        <h4>Watch on the next closes</h4><ul className="ta-list">{(dr.guide?.watch||[]).map((w,i)=><li key={i} className={w.side==='above'?'up':'down'}>{w.side==='above'?'▲':'▼'} {w.text}</li>)}</ul>
        <p className="small muted">{dr.guide?.tested}</p></>}</div>
      <div className="ta-card"><h4>Alerts on completed candles</h4>{(dr.alerts||[]).length?<ul className="ta-list">{dr.alerts.map((a,i)=><li key={i} className={a.kind==='FAILED'?'':a.dir>0?'up':'down'}>
        {a.text} <span className="small muted">({a.tested?a.tested.works?'this kind worked in the back-test':'this kind lost after costs: watch-only':'not back-tested'})</span></li>)}</ul>:<p className="small muted">No breakout, retest or failure on the latest completed candles.</p>}
        {dr.structure&&<p className="small">Structure: {dr.structure.trend>0?'up-trend':dr.structure.trend<0?'down-trend':'range'}{dr.structure.last?` · last ${dr.structure.last.kind} ${dr.structure.last.dir>0?'up':'down'} at ${money(dr.structure.last.level)} (${dr.structure.last.at})`:''}</p>}
        <p className="small muted">ATR {n2(dr.atr)} · last completed candle {dr.last_completed?.at} at {money(dr.last_completed?.price)}</p></div></div>}</Pending>
  </>;
}

function SupportResistance({data,busy,err}){
  const zones=(data.drawings?.drawings||[]).filter(d=>d.layer==='zones');
  const kl=data.tech?.decision?.key_levels;
  const rows=kl?[['Immediate resistance',kl.immediate_resistance],['Major resistance',kl.major_resistance],['Breakout level',kl.breakout_level],['Liquidity above',kl.liquidity_above],
    ['Immediate support',kl.immediate_support],['Major support',kl.major_support],['Breakdown level',kl.breakdown_level],['Liquidity below',kl.liquidity_below]]:[];
  return <>
    <h4>Zones on the {data.drawings?.tf||''} chart (swing clusters, from completed candles)</h4>
    <Pending busy={busy.drawings} error={err.drawings} what="zones"><DrawingTable items={zones} empty="No zone on this timeframe."/></Pending>
    <h4>Key levels from the Technical Analysis (daily and weekly)</h4>
    <Pending busy={busy.tech} error={err.tech} what="technical analysis">{kl&&<div className="tablewrap"><table className="ir-table"><tbody>
      {rows.map(([k,v])=><tr key={k}><th scope="row">{k}</th><td>{money(v)}</td></tr>)}
      <tr><th scope="row">Demand zone</th><td>{kl.demand_zone?money(kl.demand_zone[0])+' – '+money(kl.demand_zone[1]):'—'}</td></tr>
      <tr><th scope="row">Supply zone</th><td>{kl.supply_zone?money(kl.supply_zone[0])+' – '+money(kl.supply_zone[1]):'—'}</td></tr></tbody></table></div>}</Pending>
  </>;
}

function PeriodLevels({data,busy,err}){
  const lv=data.levels,price=data.chart?.candles?.slice(-1)[0]?.c;
  return <Pending busy={busy.levels} error={err.levels} what="period levels">{lv&&<>
    <p className="small muted">{lv.source} · session {lv.session?.open}–{lv.session?.close} · as of {when(lv.as_of)}. Holidays and the incomplete current candle are handled by the levels engine; the "E" level is the midpoint of high and low.</p>
    <div className="ta-grid2">{(lv.groups||[]).map(g=><div key={g.id} className={'ta-card'+(g.id==='previous_week'?' ir-key':'')}><h4>{g.label}{g.status==='READ'?` · ${g.first}${g.last&&g.last!==g.first?' to '+g.last:''}`:''}</h4>
      {g.status!=='READ'?<p className="small muted">DATA INSUFFICIENT: {g.reason}</p>:<table className="ir-table"><tbody>{g.levels.map(l=><tr key={l.key}><th scope="row">{l.key}</th><td>{l.name}</td>
        <td>{money(l.value)}</td><td className={Number.isFinite(price)?(price>=l.value?'positive-text':'negative-text'):''}>{Number.isFinite(price)&&l.value?pct(100*(price/l.value-1)):'—'}</td></tr>)}</tbody></table>}</div>)}</div>
    {(lv.notes||[]).length>0&&<p className="small muted">Notes: {lv.notes.join(' ')}</p>}</>}</Pending>;
}

function FibHarmonics({data,busy,err}){
  const ds=data.drawings?.drawings||[];
  const fib=ds.filter(d=>d.layer==='fibonacci'),harm=ds.filter(d=>d.layer==='harmonics');
  return <Pending busy={busy.drawings} error={err.drawings} what="Fibonacci and harmonics"><>
    <h4>Fibonacci (the last swing leg, in the trend's direction)</h4>
    {!fib.length?<p className="small muted">No leg to measure on this timeframe.</p>:fib.map((f,i)=><div key={i} className="ta-card"><p><b>{f.name}</b> · {f.start?.at} {money(f.start?.price)} → {f.end?.at} {money(f.end?.price)} · retraced {n2(f.retraced)}%</p>
      <div className="tablewrap"><table className="ir-table"><thead><tr><th>Level</th><th>Price</th><th>Kind</th></tr></thead><tbody>{(f.levels||[]).map(l=><tr key={l.label}><td>{l.label}</td><td>{money(l.price)}</td><td>{l.kind}</td></tr>)}</tbody></table></div>
      {f.ote&&<p className="small">Optimal trade entry (61.8–78.6%): {money(f.ote.low)} – {money(f.ote.high)}</p>}
      <p className="small">{f.confirmation} {f.invalidation}</p></div>)}
    <h4>Harmonic patterns (Gartley, Bat, Butterfly, Crab, AB=CD)</h4>
    <DrawingTable items={harm} empty="No harmonic pattern fits the recent swings within the ratio tolerance."/>
  </></Pending>;
}

function VolumeDivergence({data,busy,err}){
  const t=data.tech;
  return <Pending busy={busy.tech} error={err.tech} what="technical analysis">{t&&<>
    <Volume v={t.volume} kind={t.kind||'share'}/>
    <h4>Divergences (price against RSI, MACD, OBV and volume)</h4>
    {(t.divergences||[]).length?<div className="tablewrap"><table className="ir-table"><thead><tr><th>Timeframe</th><th>Indicator</th><th>Kind</th><th>State</th><th>Since</th></tr></thead>
      <tbody>{t.divergences.map((d,i)=><tr key={i}><td>{d.timeframe}</td><td>{d.indicator}</td><td className={String(d.kind).toLowerCase().includes('bull')?'up':'down'}>{d.kind}</td><td>{d.state}</td><td>{when(d.since)}</td></tr>)}</tbody></table></div>
      :<p className="small muted">No divergence on the analysed timeframes.</p>}
    {Object.entries(t.momentum_notes||{}).map(([tf,x])=><p key={tf} className="small"><b>{tf}:</b> {typeof x==='string'?x:(x?.text||x?.read||JSON.stringify(x))}</p>)}
  </>}</Pending>;
}

function Valuation({r}){
  if(!r)return <p className="small muted">Make the fundamental report first.</p>;
  const v=r.valuation||{},sc=r.scenarios||{},iv=v.intrinsic,price=r.price;
  const cases=sc.cases||{};
  const lo=Math.min(...[cases.bear?.intrinsic,price,iv].filter(Number.isFinite))*.9,hi=Math.max(...[cases.bull?.intrinsic,price,iv].filter(Number.isFinite))*1.05;
  const X=p=>8+(p-lo)/(hi-lo)*584;
  const sv=r.sector_view||{},cls=sv.classification||{};
  return <>
    <div className="tile-grid">
      <div className="tile"><div className="kicker">FAIR VALUE (MEDIAN OF METHODS)</div><div className="tile-value">{money(iv)}</div><div className="small muted">{pct(v.upside)} from {money(price)}</div></div>
      <div className="tile"><div className="kicker">BUY ZONE BELOW</div><div className="tile-value">{money(iv?iv/1.15:null)}</div><div className="small muted">a 15% margin of safety</div></div>
      <div className="tile"><div className="kicker">OVER-VALUED ABOVE</div><div className="tile-value">{money(iv?iv*1.2:null)}</div><div className="small muted">20% above fair value</div></div>
      <div className="tile"><div className="kicker">PROBABILITY-WEIGHTED</div><div className="tile-value">{money(sc.weighted)}</div><div className="small muted">bear / base / bull at {sc.weights?['bear','base','bull'].map(k=>sc.weights[k]).join(' / '):'—'}%</div></div>
    </div>
    {Number.isFinite(lo)&&Number.isFinite(hi)&&hi>lo&&<svg viewBox="0 0 600 70" className="ir-range" role="img" aria-label="Price against the bear, base and bull fair values">
      <line x1={X(lo)} x2={X(hi)} y1="34" y2="34" className="ta-grid"/>
      {cases.bear?.intrinsic&&cases.bull?.intrinsic&&<rect x={X(cases.bear.intrinsic)} width={X(cases.bull.intrinsic)-X(cases.bear.intrinsic)} y="26" height="16" className="ir-range-band"/>}
      {[['Bear',cases.bear?.intrinsic],['Base',iv],['Bull',cases.bull?.intrinsic]].filter(([,p])=>Number.isFinite(p)).map(([l,p])=><g key={l}><line x1={X(p)} x2={X(p)} y1="22" y2="46" className="ir-range-tick"/><text x={X(p)} y="16" textAnchor="middle" className="ir-label">{l} {n2(p)}</text></g>)}
      {Number.isFinite(price)&&<g><circle cx={X(price)} cy="34" r="5" className="ir-range-price"/><text x={X(price)} y="64" textAnchor="middle" className="ir-label">Price {n2(price)}</text></g>}
    </svg>}
    <h4>Methods</h4>
    <div className="tablewrap"><table className="ir-table"><thead><tr><th>Method</th><th>Fair value</th><th>Against the price</th><th>How</th></tr></thead>
      <tbody>{(v.methods||[]).map(m=><tr key={m.name}><td>{m.name}</td><td>{money(m.value)}</td><td>{Number.isFinite(m.value)&&price?pct(100*(m.value/price-1)):'—'}</td><td className="small">{m.how}</td></tr>)}</tbody></table></div>
    <div className="ta-grid2">
      <div className="ta-card"><h4>Inputs</h4><table className="ir-table"><tbody>
        <tr><th scope="row">First-stage growth</th><td>{n2(v.growth)}% a year</td></tr><tr><th scope="row">Terminal growth</th><td>{n2(v.terminal)}%</td></tr>
        <tr><th scope="row">Cost of equity (CAPM)</th><td>{n2(v.cost_of_equity)}% = {n2(v.capm?.rf)}% + beta {n2(v.capm?.beta)} × {n2(v.capm?.erp)}%</td></tr>
        <tr><th scope="row">Discount rate</th><td>{n2(v.discount)}%</td></tr><tr><th scope="row">Reverse DCF: growth the price implies</th><td>{n2(v.implied_growth)}% a year</td></tr></tbody></table></div>
      <div className="ta-card"><h4>Multiples</h4><table className="ir-table"><tbody>
        <tr><th scope="row">P/E</th><td>{n2(v.pe)} (peers' median {n2(v.peer_pe)})</td></tr><tr><th scope="row">P/B</th><td>{n2(v.pb)}</td></tr>
        <tr><th scope="row">PEG</th><td>{n2(v.peg)}</td></tr><tr><th scope="row">Dividend yield</th><td>{n2(v.dividend_yield)}%</td></tr>
        {Number.isFinite(cls.pe)&&<tr><th scope="row">NSE P/E against its sector</th><td>{n2(cls.pe)} against {n2(cls.sector_pe)}</td></tr>}
        {sv.index_data&&<tr><th scope="row">{sv.index} P/E against the NIFTY 50</th><td>{n2(sv.index_data.pe)} against {n2(sv.nifty?.pe)}</td></tr>}</tbody></table></div></div>
    <h4>Scenarios</h4>
    <div className="tablewrap"><table className="ir-table"><thead><tr><th>Case</th><th>Weight</th><th>Growth</th><th>Discount rate</th><th>Fair value</th><th>Against the price</th></tr></thead>
      <tbody>{['bear','base','bull'].filter(k=>cases[k]).map(k=><tr key={k}><td>{k[0].toUpperCase()+k.slice(1)}</td><td>{sc.weights?.[k]}%</td><td>{n2(cases[k].growth)}%</td><td>{n2(cases[k].discount)}%</td>
        <td>{money(cases[k].intrinsic)}</td><td>{pct(cases[k].upside)}</td></tr>)}</tbody></table></div>
    <p className="small muted">From the fundamental report of {r.asof} (version {r.version}); every figure has its source under Figures and Sources in the Fundamental Analysis tab. The weights are the app's assumption.</p>
  </>;
}

function History({h,sym,onOpen}){
  const [diff,setDiff]=useState(null),[err,setErr]=useState('');
  if(!h)return null;
  const vs=h.fundamental||[];
  const compare=async(a,b)=>{try{setDiff(await get(`/api/v1/fundamentals/${sym}/compare?a=${a}&b=${b}`));}catch(x){setErr(x.message);}};
  return <details className="ta-card ir-history" open>
    <summary><b>History of {sym}</b> · {vs.length} fundamental report(s), {h.combined.length} combined assessment(s), {h.technical.length} technical analysis day(s)</summary>
    {vs.length>1&&<p className="small">Compare the newest report with an earlier one: {vs.slice(1,6).map(v=><button key={v.id} type="button" className="triple-more" onClick={()=>compare(v.id,vs[0].id)}>{v.id}</button>)}</p>}
    {err&&<p className="notice warning">{err}</p>}
    {diff&&<><p className="small">From {when(diff.a.built)} to {when(diff.b.built)}: {diff.headline.length} headline change(s), {diff.figures.length} figure(s) changed.</p>
      <ul className="small">{diff.headline.map(x=><li key={x.key}>{x.label}: {String(x.before??'—')} → {String(x.after??'—')}</li>)}</ul></>}
    <div className="ta-grid2">
      <div><h4>Fundamental reports</h4><div className="tablewrap"><table className="ir-table"><thead><tr><th>Made</th><th>Price</th><th>Rating</th><th>Conviction</th><th>Fair value</th><th></th></tr></thead>
        <tbody>{vs.map(v=><tr key={v.id}><td>{when(v.built)}</td><td>{money(v.price)}</td><td>{v.rating}</td><td>{v.conviction||'—'}</td><td>{money(v.intrinsic)}</td>
          <td><button type="button" className="triple-more" onClick={()=>onOpen(v.id)}>Open</button></td></tr>)}</tbody></table></div></div>
      <div><h4>Combined assessments</h4>{h.combined.length?<div className="tablewrap"><table className="ir-table"><thead><tr><th>Day</th><th>Price</th><th>Investment</th><th>Swing signal</th></tr></thead>
        <tbody>{h.combined.map((c,i)=><tr key={i}><td>{c.day}</td><td>{money(c.price)}</td><td>{c.investment}</td><td>{c.trading?.swing||'—'}</td></tr>)}</tbody></table></div>:<p className="small muted">None yet.</p>}
        {(h.decision_changes||[]).length>0&&<p className="small">Decision changes: {h.decision_changes.map(c=>`${c.day} ${c.before} → ${c.after}`).join(' · ')}</p>}</div></div>
  </details>;
}

function Body({tab,data,busy,err,sym,tf,setTf,layers,setLayers,live,onNewReport,onOpenVersion,onAi,aiBusy}){
  const ds=data.drawings?.drawings||[];
  switch(tab){
    case 'Live Chart Analysis': return <LiveChart data={data} busy={busy} err={err} tf={tf} setTf={setTf} layers={layers} setLayers={setLayers} live={live}/>;
    case 'Trendline Analysis': return <Pending busy={busy.drawings} error={err.drawings} what="trendlines"><>
      <h4>Trendlines, channels and pitchfork on the {data.drawings?.tf||tf} chart</h4>
      <DrawingTable items={ds.filter(d=>['trendlines','channels','pitchfork'].includes(d.layer))} empty="No trendline with two clean swing touches on this timeframe."/>
      <h4>Chart patterns (triangles, wedges, flags, double tops and bottoms, head and shoulders)</h4>
      <DrawingTable items={ds.filter(d=>d.layer==='patterns')} empty="No completed chart pattern on this timeframe."/></></Pending>;
    case 'Support & Resistance': return <SupportResistance data={data} busy={busy} err={err}/>;
    case 'Previous Week OHLC': return <PeriodLevels data={data} busy={busy} err={err}/>;
    case 'Fibonacci & Harmonic Patterns': return <FibHarmonics data={data} busy={busy} err={err}/>;
    case 'SMC Analysis': return <Pending busy={busy.tech} error={err.tech} what="technical analysis">{data.tech&&<SMC smc={data.tech.smc}/>}</Pending>;
    case 'Volume & Divergence': return <VolumeDivergence data={data} busy={busy} err={err}/>;
    case 'Fundamental Analysis': return <Pending busy={busy.fund} error={err.fund} what="fundamental report">{data.fund&&<>
      <p className="small"><button type="button" className="theme-btn" disabled={busy.fund} onClick={onNewReport}>Make a new fundamental report of {sym}</button>
        <span className="muted"> Reads the company page again (one request) and keeps the earlier report as a version.</span></p>
      <Report r={data.fund} onAi={onAi} aiBusy={aiBusy} onOpen={onOpenVersion} noCombined/></>}</Pending>;
    case 'Valuation Dashboard': return <Pending busy={busy.fund} error={err.fund} what="fundamental report"><Valuation r={data.fund}/></Pending>;
    case 'Combined Investment Assessment': return <Pending busy={busy.combined} error={err.combined} what="combined assessment">{data.combined?<Combined symbol={sym} data={data.combined}/>:
      <p className="small muted">Needs the fundamental report and the technical analysis; it appears when both are loaded.</p>}</Pending>;
    default: return null;
  }
}

export default function InstitutionalResearch(){
  const [input,setInput]=useState(''),[sym,setSym]=useState(''),[tab,setTab]=useState(TABS[0]),[tf,setTf]=useState('1D');
  const [data,setData]=useState({}),[busy,setBusy]=useState({}),[err,setErr]=useState({}),[recent,setRecent]=useState([]);
  const [layers,setLayers]=useState(Object.fromEntries(LAYERS.map(([k])=>[k,LAYERS_ON.has(k)]))),[printing,setPrinting]=useState(false),[aiBusy,setAiBusy]=useState(false);
  const seq=useRef(0);
  const piece=(key,url,quiet=false)=>{const my=seq.current;if(!quiet)setBusy(b=>({...b,[key]:true}));setErr(e=>({...e,[key]:''}));
    return get(url).then(x=>{if(my===seq.current)setData(s=>({...s,[key]:x}));return x;}).catch(x=>{if(my===seq.current&&!quiet)setErr(e=>({...e,[key]:x.message}));})
      .finally(()=>{if(my===seq.current&&!quiet)setBusy(b=>({...b,[key]:false}));});};
  const chartAt=(s,t,quiet)=>Promise.all([piece('chart',`/api/v1/chart-link/candles/${encodeURIComponent(s)}?tf=${t}&count=160`,quiet),
    piece('drawings',`/api/v1/chart-link/drawings/${encodeURIComponent(s)}?tf=${t}&count=400`,quiet)]);
  const open=s=>{s=(s||input).trim().toUpperCase();if(!s)return;seq.current+=1;setSym(s);setInput(s);setData({});setErr({});
    chartAt(s,tf);piece('levels',`/api/v1/chart-link/levels/${encodeURIComponent(s)}`);
    piece('history',`/api/v1/research/${encodeURIComponent(s)}/history`);
    const tech=piece('tech',`/api/v1/technical/${encodeURIComponent(s)}`);
    const fund=piece('fund',`/api/v1/fundamentals/${encodeURIComponent(s)}`);
    Promise.all([tech,fund]).then(([t,f])=>{if(f&&t)piece('combined',`/api/v1/combined/${encodeURIComponent(s)}`).then(()=>piece('history',`/api/v1/research/${encodeURIComponent(s)}/history`,true));});};
  useEffect(()=>{get('/api/v1/research/recent').then(d=>setRecent(d.rows||[])).catch(()=>{});const s=sessionStorage.getItem('ir-symbol');if(s){sessionStorage.removeItem('ir-symbol');open(s);}},[]);
  useEffect(()=>{if(sym)chartAt(sym,tf);},[tf]);
  const live=!!data.chart?.last_forming;
  useEffect(()=>{if(!sym||!live||tab!=='Live Chart Analysis')return;const id=setInterval(()=>chartAt(sym,tf,true),60000);return()=>clearInterval(id);},[sym,tf,live,tab]);
  useEffect(()=>{if(!printing)return;const done=()=>setPrinting(false);window.addEventListener('afterprint',done);
    const id=setTimeout(()=>{document.querySelectorAll('.ir details').forEach(d=>{d.open=true;});window.print();},600);
    return()=>{clearTimeout(id);window.removeEventListener('afterprint',done);};},[printing]);
  const onNewReport=()=>piece('fund',`/api/v1/fundamentals/${encodeURIComponent(sym)}?make=1`).then(()=>piece('history',`/api/v1/research/${encodeURIComponent(sym)}/history`,true));
  const onOpenVersion=id=>piece('fund',`/api/v1/fundamentals/${encodeURIComponent(sym)}/versions/${id}`);
  const onAi=async()=>{setAiBusy(true);try{await get(`/api/v1/fundamentals/${sym}/ai`,{method:'POST'});await piece('fund',`/api/v1/fundamentals/${sym}`,true);}catch(x){setErr(e=>({...e,fund:x.message}));}finally{setAiBusy(false);}};
  const props={data,busy,err,sym,tf,setTf,layers,setLayers,live,onNewReport,onOpenVersion,onAi,aiBusy};
  const ready=k=>err[k]?'bad':busy[k]?'wait':data[k]?'ok':'';
  const status=[['chart','chart'],['drawings','drawings'],['levels','levels'],['tech','technical'],['fund','fundamental'],['combined','combined']];
  return <section className={'ir'+(printing?' ir-printing':'')} aria-label="Institutional Research">
    <form className="ir-search" onSubmit={ev=>{ev.preventDefault();open();}}>
      <div><h3>INSTITUTIONAL RESEARCH · one company, ten views</h3>
        <p className="small muted">Pick any NSE share (indices and crude oil show their technical tabs only). The app reads Dhan candles for the chart, drawings and period
          levels, runs the Technical Analysis (10 to 40 seconds the first time), opens the saved fundamental report or makes one (one company page), then combines them.
          Every number shows where it comes from; nothing is ordered.</p></div>
      <div className="ta-search-row"><input value={input} onChange={ev=>setInput(ev.target.value)} placeholder="e.g. HDFCBANK" maxLength={30} required aria-label="NSE symbol"/>
        <button type="submit" className="refresh-btn">Open</button>
        {sym&&<button type="button" className="theme-btn" onClick={()=>setPrinting(true)}>Export PDF (all ten tabs)</button>}</div>
      {recent.length>0&&<div className="ta-recent"><span className="small muted">Researched lately:</span>{recent.slice(0,12).map(r=><button type="button" key={r.symbol} className="shortlist-chip" onClick={()=>open(r.symbol)} title={'last '+r.last}>{r.symbol}</button>)}</div>}
    </form>
    {!sym&&<div className="empty">Enter a symbol to open its ten research tabs: live chart, trendlines, support and resistance, previous week OHLC, Fibonacci and harmonics, SMC,
      volume and divergence, the fundamental report, the valuation dashboard and the combined investment assessment.</div>}
    {sym&&<>
      <div className="ir-head"><h2>{data.fund?.name||data.tech?.name||sym} <span className="small muted">({sym})</span></h2>
        <div className="ir-status">{status.map(([k,l])=><span key={k} className={'ir-dot '+ready(k)} title={err[k]||''}>{l}</span>)}</div></div>
      <div className="ir-print-title"><h1>Institutional Research · {data.fund?.name||sym} ({sym})</h1><p>Made {when(new Date().toISOString())} by BharatSignal from Dhan candles, the company's
        published statements and the app's own engines. Research, not investment advice; no orders are placed.</p></div>
      <nav className="ir-tabs" aria-label="Research tabs">{TABS.map((t,i)=><button key={t} type="button" className={'direction-tab '+(t===tab?'is-active':'')} onClick={()=>setTab(t)}>{i+1}. {t}</button>)}</nav>
      {printing?TABS.map((t,i)=><section key={t} className="ir-page"><h2>{i+1}. {t}</h2><Body tab={t} {...props}/></section>):<section className="ir-page"><Body tab={tab} {...props}/></section>}
      <History h={data.history} sym={sym} onOpen={id=>{setTab('Fundamental Analysis');onOpenVersion(id);}}/>
    </>}
  </section>;
}
