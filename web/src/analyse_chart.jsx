import React,{useEffect,useRef,useState} from 'react';
import {CandlestickSeries,createChart,createSeriesMarkers} from 'lightweight-charts';
import {Tested} from './compact.jsx';
import {drawZones,zoneText,ZONE_NOTE} from './zones.js';
import {drawSMC,smcText,trapMarks} from './smc_layer.js';

const ROOT='/api/v1/market-insights/analyse/chart?';
const FRAMES=[['1m','1 minute'],['3m','3 minutes'],['5m','5 minutes'],['15m','15 minutes'],['60m','1 hour'],['1d','1 day']];
const zone={timeZone:'Asia/Kolkata'};
const number=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const move=v=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+'%':'—';
const tone=v=>v>0?'positive-text':v<0?'negative-text':'';
const UP='#159879',DOWN='#dd5265',GREY='#8b93a1';
// What can be drawn over a chart, and which of it is on. Shared by the candle and the Renko chart.
export const LAYERS=[['zones','Buy and sell zones'],['signals','BUY and SELL'],['smc','Smart Money Concepts'],['traps','Traps']];
export function LayerBoxes({on,set}){return <div className="chart-layers" role="group" aria-label="Shown on the chart">{LAYERS.map(([k,t])=><label key={k}><input type="checkbox" checked={on[k]} onChange={e=>set({...on,[k]:e.target.checked})}/> {t}</label>)}</div>;}
export const ALL_ON={zones:true,signals:true,smc:true,traps:true},PLAIN={zones:true,signals:true,smc:false,traps:false};
export function LayerNotes({d,on}){
  const t=d.layers?.traps;
  return <>{on.smc&&<p className="small"><b>Smart Money Concepts:</b> {smcText(d.layers?.smc)}</p>}
    {on.traps&&<p className="small"><b>Traps:</b> {t?.waiting?.length?t.waiting.map(w=>`${w.kind.toLowerCase()} at ${number(w.level)}: it is one if price closes back within ${w.candles_left} more candle${w.candles_left===1?'':'s'}`).join('; ')+'. ':''}{t?.rows?.length?`Last: ${t.rows.at(-1).kind.toLowerCase()} at ${number(t.rows.at(-1).level)} (${t.rows.at(-1).grade.toLowerCase()}).`:'None lately.'}</p>}</>;
}
const over=r=>r.state==='CLOSED'||r.state==='MISSED';
const avoid=r=>!!r.fake?.avoid;

export function FakeNote({r}){
  if(!r.fake?.warnings?.length) return null;
  return r.fake.avoid
    ? <p className="notice warning fake-avoid"><b>AVOID — likely fake breakout.</b> {r.fake.warnings.join('; ')}.</p>
    : <p className="small muted">Fake-breakout warning: {r.fake.warnings.join('; ')}. One warning alone does not mark it Avoid.</p>;
}

function Signals({d}){
  const c=d.calls;if(!c) return d.note?<p className="muted">{d.note}</p>:null;
  const daily=d.timeframe==='1d',when=s=>new Date(s*1000).toLocaleString('en-IN',daily?{...zone,dateStyle:'medium'}:{...zone,day:'numeric',month:'short',hour:'numeric',minute:'2-digit'});
  const open=c.rows.filter(r=>!over(r)),done=c.rows.filter(over).slice(0,12);
  const why=r=>r.title+' at '+number(r.level)+(r.names?.length?' ('+r.names.join(' + ').toLowerCase()+')':'');
  const tested=c.tested?[...(c.tested.rows||[]),...(c.tested.weak||[]).map(t=>({...t,period:'Weak signals, '+t.period}))]:[];
  return <section aria-label={'Buy and sell signals, '+d.timeframe} className="renko-calls"><h4>Buy and sell signals · {FRAMES.find(f=>f[0]===d.timeframe)?.[1]}</h4>
    {c.off&&<p role="status" className="notice warning">{c.off}</p>}
    {c.note&&<p role="status" className="notice warning">{c.note}</p>}
    {open.map(r=><article key={r.time+r.side} className={'renko-call '+r.side.toLowerCase()+(avoid(r)?' avoid':'')} aria-label={r.side+' signal'}>
      <p><b className={avoid(r)?'muted':r.side==='BUY'?'positive-text':'negative-text'}>{avoid(r)?'AVOID ':''}{r.side} {d.symbol}</b> · {r.result}{r.weak.length?' · Weak':''}</p>
      <dl>{[['Entry',r.entry],['Stop loss',r.stop],['Target 1',r.t1],['Target 2',r.t2]].map(([k,v])=><div key={k}><dt>{k}</dt><dd>{number(v)}</dd></div>)}
        <div><dt>Since entry</dt><dd className={tone(r.move_pct)}>{move(r.move_pct)}</dd></div></dl>
      <p className="small muted">{why(r)} · level {r.kind==='TRAP'?'failed':'broken'} {when(r.broke_at)}{r.retest_at?', retest held '+when(r.retest_at):''} · signal {when(r.known)} · risk {r.risk_pct}%{r.weak.length?' · weak, because '+r.weak.join('; '):''}</p>
      <FakeNote r={r}/></article>)}
    {!open.length&&<p role="status">No open signal on this timeframe right now.</p>}
    {done.length>0&&<div className="tablewrap"><table aria-label="Earlier signals on this timeframe"><thead><tr>{['Signal','Time','Setup','Entry','Stop','How it ended','Result before costs'].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{done.map(r=><tr key={r.time+r.side}><td><b className={avoid(r)?'muted':r.side==='BUY'?'positive-text':'negative-text'}>{r.side}{avoid(r)?' (avoid)':r.weak.length?' (weak)':''}</b></td><td>{when(r.known)}</td>
        <td>{why(r)}{avoid(r)&&<small className="muted"> Avoid: {r.fake.warnings.join('; ')}.</small>}</td><td>{number(r.entry)}</td><td>{number(r.stop)}</td><td>{r.result}</td><td className={tone(r.move_pct)}>{move(r.move_pct)}</td></tr>)}</tbody></table></div>}
    <p className="small muted">Every retest that holds gives a signal: price closes beyond a watched level, comes back, holds it and closes in the new direction, or a breakout fails and its own retest holds. Grey arrows marked “Avoid” have two or more fake-breakout warnings: on 1-hour charts RSI divergence, an overstretched price, a climax breakout candle or a deep retest; on 1- to 15-minute share charts price against its 20-candle average together with thin volume. They are shown, not hidden. On daily and same-day index charts the warnings are information only. Sell half at target 1 and move the stop to the entry price.</p>
    {tested.length>0&&<div className="tablewrap"><table aria-label="These signals on past data"><thead><tr>{['Tested on past data','Signals','Made money','Average per trade after costs','Likely range'].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{tested.map(t=><tr key={t.period}><td>{t.period}</td><td>{number(t.trades)}</td><td>{t.won}%</td><td className={tone(t.net)}><b>{move(t.net)}</b></td><td>{move(t.low)} to {move(t.high)}</td></tr>)}</tbody></table></div>}
    {c.tested?.text&&<p className="small muted">{c.tested.text}</p>}
    {c.fake_check&&<p className="small muted">{c.fake_check}</p>}
  </section>;
}

export default function AnalyseChart({symbol,chartEvidence=null,plan=null,overlays=false}){
  const ref=useRef(null),view=useRef({}),[tf,setTf]=useState('5m'),[state,setState]=useState({}),[on,setOn]=useState(overlays?ALL_ON:PLAIN);
  useEffect(()=>{
    let alive=true,timer,opened=false;const path=ROOT+new URLSearchParams({symbol,tf});
    setState(old=>old.data?.symbol===symbol&&old.data?.timeframe===tf?old:{loading:true});
    const load=()=>{const at=path+(opened?'':'&kept=1');opened=true;      // an index chart made in the background is there at once; a new one follows
      return fetch(at,{cache:'no-store'}).then(async r=>{const d=await r.json();if(!r.ok||d.status==='UNAVAILABLE')throw Error(d.error||'Chart unavailable');return [d,Number(r.headers.get('X-Kept-Seconds'))];})
      .then(([data,old])=>{if(alive){setState({data,at:Date.now()-1000*old});if(data.live&&data.refresh_seconds)timer=setTimeout(load,old>5?50:data.refresh_seconds*1000);}})
      .catch(x=>{if(alive){setState(old=>({...old,loading:false,error:x.message}));timer=setTimeout(load,30000);}});};
    load();return()=>{alive=false;clearTimeout(timer);};
  },[symbol,tf]);
  const d=state.data&&state.data.symbol&&state.data.timeframe===tf?state.data:null;
  useEffect(()=>{
    if(!ref.current||!d?.candles?.length) return;
    const css=getComputedStyle(ref.current),daily=d.timeframe==='1d';
    const chart=createChart(ref.current,{autoSize:true,height:420,layout:{background:{color:css.getPropertyValue('--panel').trim()||'#111d30'},textColor:css.getPropertyValue('--muted').trim()||'#9da9bd'},
      grid:{vertLines:{visible:false},horzLines:{color:css.getPropertyValue('--line').trim()||'#233349'}},
      localization:{timeFormatter:t=>new Date(t*1000).toLocaleString('en-IN',daily?{...zone,dateStyle:'medium'}:{...zone,dateStyle:'medium',timeStyle:'short'})},
      timeScale:{timeVisible:!daily,tickMarkFormatter:(t,kind)=>new Date(t*1000).toLocaleString('en-IN',daily||kind<3?{...zone,day:'numeric',month:'short'}:{...zone,hour:'2-digit',minute:'2-digit',hour12:false})}});
    const series=chart.addSeries(CandlestickSeries,{upColor:UP,downColor:DOWN,borderVisible:false,wickUpColor:UP,wickDownColor:DOWN});
    const bars=d.candles.map(c=>({...c}));
    if(d.forming&&d.forming.time>bars.at(-1).time) bars.push({...d.forming,color:'rgba(139,147,161,.55)',wickColor:GREY});
    series.setData(bars);
    if(on.zones)drawZones(series,d.zones);
    const marks=[],shown=new Set(bars.map(b=>b.time)),first=bars[0].time,at=t=>shown.has(t)?t:t<first?null:bars.findLast(b=>b.time<=t)?.time??null;
    if(on.smc)marks.push(...drawSMC(chart,series,d.layers?.smc,t=>t<first?first:at(t)).filter(m=>m.time>first));
    if(on.traps)marks.push(...trapMarks(d.layers?.traps,at));
    for(const r of on.signals?d.calls?.rows||[]:[]){
      if(!shown.has(r.time)) continue;
      const buy=r.side==='BUY';
      marks.push({time:r.time,position:buy?'belowBar':'aboveBar',shape:buy?'arrowUp':'arrowDown',color:avoid(r)?GREY:buy?'#0d7f63':'#c4304a',
        text:avoid(r)?'Avoid':r.weak.length?r.side[0]:r.side,size:avoid(r)||r.weak.length?1:2});
    }
    if(d.timeframe==='5m'&&chartEvidence){
      for(const p of chartEvidence.patterns||[]){
        const time=Math.floor(Date.parse(p.time)/1000);
        if(shown.has(time))marks.push({time,position:p.direction==='SELL'?'aboveBar':'belowBar',color:p.geometry_confirmed?'#13846b':'#a76a14',shape:'circle',text:p.pattern});
      }
    }
    if(marks.length) createSeriesMarkers(series,marks.sort((a,b)=>a.time-b.time));
    const live=(on.signals?d.calls?.rows||[]:[]).filter(r=>!over(r)),open=live.find(r=>!r.weak.length&&!avoid(r))||live[0];
    if(open) for(const [name,value,color] of [['entry',open.entry,'#4688bb'],['stop',open.stop,'#c43d55'],['target 1',open.t1,'#12805f'],['target 2',open.t2,'#12805f']])
      if(Number.isFinite(value)) series.createPriceLine({price:value,color,lineWidth:2,lineStyle:0,axisLabelVisible:true,title:(avoid(open)?'Avoid ':'')+open.side+' '+name});
    if(d.timeframe==='5m'&&plan&&!open) for(const [label,v] of Object.entries({Entry:plan.entry,SL:plan.sl,T1:plan.t1,T2:plan.t2,T3:plan.t3}))
      if(Number.isFinite(v)&&v>0) series.createPriceLine({price:v,color:label==='SL'?'#db5969':'#168b75',lineWidth:1,lineStyle:2,axisLabelVisible:true,title:'Plan '+label});
    // Keep the reader's zoom across live updates; follow the newest candle when they were already at the right edge.
    const key=d.symbol+'|'+d.timeframe,saved=view.current[key],count=bars.length;
    if(saved&&saved.range){
      const shift=saved.range.to>=saved.count-1.5?count-saved.count:0;
      chart.timeScale().setVisibleLogicalRange({from:saved.range.from+shift,to:saved.range.to+shift});
    } else chart.timeScale().setVisibleLogicalRange({from:Math.max(0,count-120),to:count+8});
    return()=>{try{view.current[key]={range:chart.timeScale().getVisibleLogicalRange(),count};}catch(err){}chart.remove();};
  },[d,chartEvidence,plan,on]);
  const updated=state.at?new Date(state.at).toLocaleTimeString('en-IN',{...zone,hour:'2-digit',minute:'2-digit',second:'2-digit'}):null;
  return <div className="analyse-chart">
    <div className="oi-tools"><label>Timeframe<select aria-label="Timeframe" value={tf} onChange={e=>setTf(e.target.value)}>{FRAMES.map(([v,t])=><option key={v} value={v}>{t}</option>)}</select></label>
      {d&&<p role="status">{d.live?<><span className="live-dot" aria-hidden="true"/>Live · updates every {d.refresh_seconds} seconds · last update {updated}</>:'Market closed · last completed candle '+new Date(d.asof).toLocaleString('en-IN',{...zone,dateStyle:'medium',timeStyle:'short'})}</p>}</div>
    <LayerBoxes on={on} set={setOn}/>
    {state.error&&<p role="alert" className="notice warning">{state.error}{d?' · showing the last update':''}</p>}
    {!d&&state.loading&&<p className="muted">Loading candles…</p>}
    <div ref={ref} className="renko-canvas" style={{display:d?undefined:'none'}} role="img" aria-label={'Price chart of '+symbol+', '+tf}/>
    {d&&<LayerNotes d={d} on={on}/>}
    {d&&<>{overlays?<details><summary>Signals, zones and how they did on past data</summary><Signals d={d}/></details>:<Signals d={d}/>}{d.zones?.length?<ul className="zone-list" aria-label="Buy and sell zones">{d.zones.map(z=><li key={z.side+z.low} className={z.side==='BUY'?'positive-text':'negative-text'}>{zoneText(z)}</li>)}</ul>
        :<p className="small muted">No open buy or sell zone near the price on this timeframe.</p>}
      <Tested line="zones held no more often than any other price (46% against 48%). Use them to place stops, not as a reason to trade."><p>Shaded bands are buy zones (green: the quiet base before a strong move up) and sell zones (red: the base before a strong move down). They stay until a candle closes through them and are dropped after three returns. {ZONE_NOTE}{d.forming?' The grey candle is still forming and is not used by any signal.':''}</p></Tested></>}
  </div>;
}
