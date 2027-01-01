import React,{useEffect,useRef,useState} from 'react';
import {CandlestickSeries,createChart,createSeriesMarkers} from 'lightweight-charts';
import {Tested} from './compact.jsx';
import {drawZones,zoneText,ZONE_NOTE} from './zones.js';
import {ALL_ON,FakeNote,LayerBoxes,LayerNotes,PLAIN} from './analyse_chart.jsx';
import {drawSMC,trapMarks} from './smc_layer.js';

const ROOT='/api/v1/market-insights/analyse/renko?';
const zone={timeZone:'Asia/Kolkata'};
const number=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const when=s=>new Date(s*1000).toLocaleString('en-IN',{...zone,dateStyle:'medium',timeStyle:'short'});
const clock=s=>new Date(s*1000).toLocaleString('en-IN',{...zone,day:'numeric',month:'short',hour:'numeric',minute:'2-digit'});
const move=v=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+'%':'—';
const tone=v=>v>0?'positive-text':v<0?'negative-text':'';
const UP='#159879',DOWN='#dd5265';

function Signals({d,onBox}) {
  const c=d.calls;if(!c) return <p className="muted">BUY and SELL could not be worked out for this chart.</p>;
  const open=c.rows.filter(r=>r.state!=='CLOSED'),best=c.better&&Math.round(d.usual*c.better*1e4)/1e4,few=Math.min(...c.tested.map(t=>t.trades))<150;
  const why=r=>r.title+' at '+number(r.level)+' ('+r.line.toLowerCase()+')'+(r.box!==d.box?', box '+number(r.box):'');
  return <section aria-label="Renko buy and sell signals" className="renko-calls"><h4>Buy and sell signals</h4>
    {c.untested&&<p role="status" className="notice warning">{c.untested}</p>}
    {c.fake_check&&<p className="small muted">{c.fake_check}</p>}
    {c.off&&<p role="status" className="notice warning">{c.off}{best&&<> {number(best)}-point boxes did better. <button onClick={()=>onBox(String(best))}>Use {number(best)} points</button></>}</p>}
    {open.map(r=><article key={r.time} className={'renko-call '+r.side.toLowerCase()} aria-label={r.side+' signal'}>
        <p><b className={r.fake?.avoid?'muted':r.side==='BUY'?'positive-text':'negative-text'}>{r.fake?.avoid?'AVOID ':''}{r.side} {d.symbol}</b> · {r.result}{r.weak.length?' · Weak':''}</p>
        <dl>{[['Entry',number(r.entry)],['Stop loss',number(r.stop)],['Target 1',number(r.t1)],['Target 2',number(r.t2)]].map(([k,v])=><div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
          <div><dt>Since entry</dt><dd className={tone(r.move_pct)}>{move(r.move_pct)}</dd></div></dl>
        <p className="small muted">{why(r)} · {clock(r.known)} · risk {r.risk_pct}%{r.weak.length?' · weak, because '+r.weak.join('; '):''}</p><FakeNote r={r}/></article>)}
      {!open.length&&<p role="status">No open signal right now.</p>}
      {c.rows.some(r=>r.state==='CLOSED')&&<div className="tablewrap"><table aria-label="Renko signals of the last three days"><thead><tr>{['Signal','Time','Setup','Entry','Stop','Target 1','Target 2','How it ended','Result before costs'].map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody>{c.rows.filter(r=>r.state==='CLOSED').map(r=><tr key={r.time}><td><b className={r.side==='BUY'?'positive-text':'negative-text'}>{r.side}{r.weak.length?' (weak)':''}</b></td><td>{clock(r.known)}</td><td>{why(r)}{r.weak.length>0&&<small className="muted"> Weak: {r.weak.join('; ')}.</small>}</td><td>{number(r.entry)}</td><td>{number(r.stop)}</td><td>{number(r.t1)}</td><td>{number(r.t2)}</td><td>{r.result}</td><td className={tone(r.move_pct)}>{move(r.move_pct)}</td></tr>)}</tbody></table></div>}
      <p className="small muted">Every retest that holds gives a signal: the bricks break a support or resistance line by a full box, pull back to it and turn again. It is weak, with a small arrow marked B or S, when it goes against the day's move, comes in the first minutes or late in the day, or while another signal is open. Enter at the next minute, sell half at target 1 and move the stop to the entry price. {d.symbol==='CRUDE OIL'?'Everything is closed by 11:10 PM.':'Everything is closed by 3:10 PM.'} The last three trading days are listed.</p>
    <div className="tablewrap"><table aria-label="Renko signals on past data"><thead><tr>{['Tested on past data','Signals','Made money','Average per trade after costs','Likely range'].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{[...c.tested,...c.weak.map(t=>({...t,period:'Weak signals, '+t.period}))].map(t=><tr key={t.period}><td>{t.period}</td><td>{number(t.trades)}</td><td>{t.won}%</td><td className={tone(t.net)}><b>{move(t.net)}</b></td><td>{move(t.low)} to {move(t.high)}</td></tr>)}</tbody></table></div>
    <p className="small muted">{few?'These are few trades, so the numbers are rough. ':''}After costs the average trade has not dependably made money at any box size. Use the signals to study the chart, not as proof that a trade will work.</p>
  </section>;
}

export default function Renko({symbol,expiry,overlays=false}) {
  const ref=useRef(null),view=useRef({}),[state,setState]=useState({}),[box,setBox]=useState(''),[on,setOn]=useState(overlays?ALL_ON:PLAIN);
  const crude=symbol==='CRUDE OIL',month=crude?expiry||'':'';
  useEffect(()=>setBox(''),[symbol,month]);
  useEffect(()=>{
    let alive=true,timer,opened=false;const path=ROOT+new URLSearchParams({symbol,...(month&&{expiry:month}),...(box&&{box})});
    setState(old=>old.data?.symbol===symbol?{...old,loading:true}:{loading:true});
    const load=()=>{const at=path+(opened?'':'&kept=1');opened=true;      // the chart of the background is there at once; a new one follows
      return fetch(at,{cache:'no-store'}).then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.error||'Renko chart unavailable');return [d,Number(r.headers.get('X-Kept-Seconds'))];})
      .then(([data,old])=>{if(alive){setState({data});if(data.live)timer=setTimeout(load,old>20?50:(data.refresh_seconds||60)*1000);}})
      .catch(x=>{if(alive){setState(old=>({data:old.data?.symbol===symbol?old.data:undefined,error:x.message}));timer=setTimeout(load,60000);}});};
    load();return()=>{alive=false;clearTimeout(timer);};
  },[symbol,month,box]);
  const d=state.data,arrows=!!d?.calls&&on.signals;
  useEffect(()=>{
    if(!ref.current||!d?.bricks?.length) return;
    const css=getComputedStyle(ref.current),real=new Map(d.bricks.map(b=>[b.time,b.minute]));
    const chart=createChart(ref.current,{autoSize:true,height:420,layout:{background:{color:css.getPropertyValue('--panel').trim()},textColor:css.getPropertyValue('--muted').trim()},
      grid:{vertLines:{visible:false},horzLines:{color:css.getPropertyValue('--line').trim()}},localization:{timeFormatter:t=>when(real.get(t)??t)},
      timeScale:{timeVisible:true,tickMarkFormatter:(t,kind)=>new Date((real.get(t)??t)*1000).toLocaleString('en-IN',kind<3?{...zone,day:'numeric',month:'short'}:{...zone,hour:'2-digit',minute:'2-digit',hour12:false})}});
    const price={type:'price',precision:d.box%1?2:0,minMove:d.box%1?.05:1};
    const series=chart.addSeries(CandlestickSeries,{upColor:UP,downColor:DOWN,borderVisible:false,wickVisible:false,lastValueVisible:false,priceLineVisible:false,priceFormat:price});
    series.setData(d.bricks.map(({time,open,high,low,close})=>({time,open,high,low,close})));
    for(const v of overlays?d.levels.filter(v=>v.grade==='Strong').slice(0,4):d.levels) series.createPriceLine({price:v.price,color:v.side==='resistance'?'#c43d55':'#12805f',lineWidth:v.grade==='Strong'?2:1,lineStyle:v.grade==='Strong'?0:2,axisLabelVisible:true,
      title:(v.side==='resistance'?'Resistance ':'Support ')+v.touches+'×'});
    for(const v of d.previous) series.createPriceLine({price:v.price,color:'#8892a6',lineWidth:1,lineStyle:2,axisLabelVisible:true,title:v.name});
    if(on.zones)drawZones(series,d.zones,{fromStart:false});
    // A moment of the five-minute candles sits on the last brick made by the end of that candle.
    const at=t=>d.bricks.findLast(b=>b.minute<=t+240)?.time??null,extra=new Map();
    for(const m of [...(on.smc?drawSMC(chart,series,d.layers?.smc,at,{few:true}):[]),...(on.traps?trapMarks(d.layers?.traps,at).slice(-3):[])])extra.set(m.time+m.text,m);
    if(!arrows&&extra.size)createSeriesMarkers(series,[...extra.values()].sort((a,b)=>a.time-b.time));
    if(arrows){
      const marks=new Map();                                    // One arrow on the brick that gave the signal.
      for(const r of d.calls.rows){const b=[...d.bricks].reverse().find(v=>v.minute<=r.time);
        const off=r.fake?.avoid;
        if(b&&!((r.weak.length||off)&&marks.has(b.time))) marks.set(b.time,{time:b.time,position:r.side==='BUY'?'belowBar':'aboveBar',shape:r.side==='BUY'?'arrowUp':'arrowDown',color:off?'#8b93a1':r.side==='BUY'?'#0d7f63':'#c4304a',text:off?'Avoid':r.weak.length?r.side[0]:r.side,size:r.weak.length||off?1:2});}
      createSeriesMarkers(series,[...marks.values(),...extra.values()].sort((a,b)=>a.time-b.time));
      const open=d.calls.rows.find(r=>r.state!=='CLOSED'&&!r.weak.length&&!r.fake?.avoid)||d.calls.rows.find(r=>r.state!=='CLOSED');
      if(open) for(const [name,value,color] of [['entry',open.entry,'#4688bb'],['stop',open.stop,'#c43d55'],['target 1',open.t1,'#12805f'],['target 2',open.t2,'#12805f']])
        series.createPriceLine({price:value,color,lineWidth:2,lineStyle:0,axisLabelVisible:true,title:open.side+' '+name});
    }
    const count=d.bricks.length,fit=Math.min(110,Math.max(35,Math.round(ref.current.clientWidth/8))),key=d.symbol+'|'+d.box,saved=view.current[key];
    if(saved&&saved.range){const shift=saved.range.to>=saved.count-1.5?count-saved.count:0;chart.timeScale().setVisibleLogicalRange({from:saved.range.from+shift,to:saved.range.to+shift});}
    else chart.timeScale().setVisibleLogicalRange({from:Math.max(0,count-fit),to:count+fit/5});
    return()=>{try{view.current[key]={range:chart.timeScale().getVisibleLogicalRange(),count};}catch(err){}chart.remove();};
  },[d,arrows,on]);
  const Words=()=><>{d.zones?.length>0&&<ul className="zone-list" aria-label="Renko buy and sell zones">{d.zones.map(z=><li key={z.side+z.low} className={z.side==='BUY'?'positive-text':'negative-text'}>{zoneText(z)} (5-minute candles)</li>)}</ul>}
      {d.zones?.length>0&&<Tested line="zones held no more often than any other price (46% against 48%). Use them to place stops, not as a reason to trade."><p>{ZONE_NOTE}</p></Tested>}
      <Signals d={d} onBox={v=>setBox(Number(v)===d.usual?'':v)}/><h4>Support and resistance</h4><div className="tablewrap"><table aria-label="Renko support and resistance"><thead><tr>{['Level','Price','Distance','Times bricks turned here','Strength'].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{d.levels.map(v=><tr key={v.side+v.price}><td>{v.side==='resistance'?'Resistance':'Support'}</td><td><b>{number(v.price)}</b></td><td>{(v.distance_pct>0?'+':'')+v.distance_pct+'%'}</td><td>{v.touches} ({v.tops} from above, {v.bottoms} from below)</td><td>{v.grade}</td></tr>)}</tbody></table></div>
      <p className="small muted">Built from finished one-minute candles of the last {d.sessions} trading days. Each brick is {number(d.box)} points, and turning round needs two bricks. The size is chosen so that a usual day has about 30 bricks. A level is a price where the bricks turned more than once, or the nearest single turn where there is no such price. Any level can break.</p></>;
  return <div className="renko">
    <div className="oi-tools"><label>Box size<select value={box||String(d?.usual??'')} disabled={!d} onChange={e=>setBox(Number(e.target.value)===d.usual?'':e.target.value)}>
      {(d?.choices||[]).map(v=><option key={v} value={String(v)}>{number(v)+' points'+(v===d.usual?' (chosen for '+d.symbol+')':'')+(d.fixed?.includes(v)?' (fixed size)':'')}</option>)}</select></label>
      {d&&<p role="status">{d.symbol} {number(d.last)} · bricks going <b className={d.trend==='Up'?'positive-text':'negative-text'}>{d.trend.toLowerCase()}</b>, {d.run} in a row · turns at {number(d.reverses_at)} · {d.live?'up to ':'market closed, last candle '}{new Date(d.asof).toLocaleString('en-IN',{...zone,dateStyle:'medium',timeStyle:'short'})}</p>}</div>
    <LayerBoxes on={on} set={setOn}/>
    {state.error&&<p role="alert" className="notice warning">{state.error}</p>}{!d&&state.loading&&<p className="muted">Loading one-minute candles…</p>}
    <div ref={ref} className="renko-canvas" style={{display:d?undefined:'none'}} role="img" aria-label={'One-minute Renko chart of '+symbol}/>
    {d&&<LayerNotes d={d} on={on}/>}
    {d&&(overlays?<details><summary>Signals, zones and how they did on past data</summary>{Words()}</details>:Words())}
  </div>;
}
