import React,{useEffect,useRef,useState} from 'react';
import {CandlestickSeries,LineSeries,createChart,createSeriesMarkers} from 'lightweight-charts';

const ROOT='/api/v1/market-insights/triple-ema';
const number=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2}):'—';
const money=(v,r)=>Number.isFinite(v)?(r?.index?'':'₹')+number(v):'—';
const pct=v=>Number.isFinite(v)?(100*v).toFixed(1)+'%':'—';
const signed=v=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+'R':'—';
const tone=v=>!Number.isFinite(v)||Math.abs(v)<.005?'':v>0?'positive-text':'negative-text';
const when=s=>s?new Date(s).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',hour:'numeric',minute:'2-digit'}):'—';
const day=s=>s?new Date(s).toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',weekday:'short',day:'numeric',month:'short'}):'—';
const frames={'1H':'1 hour','1D':'Daily'};
const stamp=r=>r.frame==='1D'?day(r.at):when(r.at);
const COLORS={30:'#e0a13a',50:'#4688bb',100:'#9771c2'};

const FEW=10;

function Table({heads,rows,label,empty}) {
  const [all,setAll]=useState(false);
  if(!rows.length) return <p className="empty">{empty}</p>;
  return <><div className="tablewrap"><table aria-label={label}><thead><tr>{heads.map(h=><th key={h}>{h}</th>)}</tr></thead>
    <tbody>{(all?rows:rows.slice(0,FEW)).map((r,i)=><tr key={i}>{r.map((c,k)=><td key={k}>{c}</td>)}</tr>)}</tbody></table></div>
    {rows.length>FEW&&<button type="button" className="triple-more" onClick={()=>setAll(!all)}>{all?'Show fewer':'Show all '+rows.length}</button>}</>;
}

const Side=({r})=><b className={r.side==='BUY'?'positive-text':'negative-text'}>{r.side==='BUY'?'Buy':'Sell'}</b>;

function Option({r,name}) {
  const o=r.options?.[name]; if(!o) return '—';
  if(!o.open) return <span className={tone(o.r)}>{{'STOP':'Stopped','3R':'3R reached','50 EMA':'Closed past 50 EMA','100 EMA':'Trailed out','TIME':'Time limit'}[o.why]||o.why} · {signed(o.r)}</span>;
  if(name==='B'&&o.first) return <span>Exit if a candle closes {r.side==='BUY'?'below':'above'} {money(o.mid,r)}</span>;
  return <span>{name==='A'?'Open · ':'Stop '+money(o.stop,r)+' · '}<span className={tone(o.r)}>{signed(o.r)}</span></span>;
}

function Chart({row,close}) {
  const box=useRef(null),[data,setData]=useState(null),[error,setError]=useState('');
  useEffect(()=>{let alive=true;setData(null);setError('');
    fetch(ROOT+'/chart?'+new URLSearchParams({segment:row.segment,id:row.id,frame:row.frame})).then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.error);return d;})
      .then(d=>alive&&setData(d)).catch(x=>alive&&setError(x.message||'Chart unavailable'));return()=>{alive=false;};},[row.segment,row.id,row.frame]);
  useEffect(()=>{
    if(!box.current||!data?.candles?.length) return;
    const css=getComputedStyle(box.current),daily=data.frame==='1D',zone={timeZone:'Asia/Kolkata'};
    const chart=createChart(box.current,{autoSize:true,height:400,layout:{background:{color:css.getPropertyValue('--panel').trim()},textColor:css.getPropertyValue('--muted').trim()},
      grid:{vertLines:{visible:false},horzLines:{color:css.getPropertyValue('--line').trim()}},
      localization:{timeFormatter:t=>new Date(t*1000).toLocaleString('en-IN',daily?{...zone,dateStyle:'medium'}:{...zone,dateStyle:'medium',timeStyle:'short'})},
      timeScale:{timeVisible:!daily,tickMarkFormatter:t=>new Date(t*1000).toLocaleDateString('en-IN',{...zone,day:'numeric',month:'short'})}});
    const s=data.setup,shown=s?[s.level,s.stop,...(s.status==='SIGNAL'?[s.first,s.full]:[])].filter(Number.isFinite):[];
    // The stop and targets belong in the picture even when price is far from them.
    const bars=chart.addSeries(CandlestickSeries,{upColor:'#159879',downColor:'#dd5265',borderVisible:false,wickUpColor:'#159879',wickDownColor:'#dd5265',
      autoscaleInfoProvider:base=>{const v=base();if(v?.priceRange&&shown.length){v.priceRange.minValue=Math.min(v.priceRange.minValue,...shown);v.priceRange.maxValue=Math.max(v.priceRange.maxValue,...shown);}return v;}});
    bars.setData(data.candles);
    for(const n of [30,50,100]) chart.addSeries(LineSeries,{color:COLORS[n],lineWidth:n===30?2:1,priceLineVisible:false,lastValueVisible:false,crosshairMarkerVisible:false}).setData(data.ema[n]);
    const line=(price,title,color,style=0)=>price!=null&&bars.createPriceLine({price,title,color,lineWidth:1,lineStyle:style,axisLabelVisible:true});
    if(s){line(s.level,'Level','#8892a6',2);line(s.stop,'Stop','#c43d55');if(s.status==='SIGNAL'){line(s.entry,'Entry','#4688bb');line(s.first,'1.5R','#12805f',2);line(s.full,'3R','#12805f');}}
    if(data.marks.length) createSeriesMarkers(bars,[...data.marks].sort((a,b)=>a.time-b.time).map(m=>({time:m.time,text:m.text,position:m.side==='BUY'?'belowBar':'aboveBar',
      shape:m.text==='Entry signal'?(m.side==='BUY'?'arrowUp':'arrowDown'):'circle',color:m.side==='BUY'?'#159879':'#dd5265'})));
    const count=data.candles.length;chart.timeScale().setVisibleLogicalRange({from:Math.max(0,count-150),to:count+14});
    return()=>chart.remove();
  },[data]);
  return <section className="triple-chart" aria-label={'Triple EMA chart for '+row.symbol}>
    <div className="section-head"><h3>{row.symbol} · {frames[row.frame]}</h3><button type="button" onClick={close}>Close chart</button></div>
    <p className="small muted">{[30,50,100].map(n=><span key={n} className="triple-key"><i style={{background:COLORS[n]}}/>{n} EMA</span>)}</p>
    {error&&<p className="notice warning">{error}</p>}{!data&&!error&&<p className="muted">Loading…</p>}
    <div ref={box} className="triple-canvas"/>
  </section>;
}

export default function TripleEma() {
  const [data,setData]=useState(null),[error,setError]=useState(''),[frame,setFrame]=useState('All'),[side,setSide]=useState('All'),[open,setOpen]=useState(null);
  useEffect(()=>{
    let alive=true;
    const load=()=>fetch(ROOT).then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.error||'Triple EMA scan unavailable');return d;})
      .then(d=>{if(alive){setData(d);setError('');}}).catch(x=>alive&&setError(x.message));
    load();const id=setInterval(load,20000);return()=>{alive=false;clearInterval(id);};
  },[]);
  if(!data) return <section className="section" aria-label="Triple EMA strategy"><h3>Triple EMA swing strategy</h3><p className="muted">{error||'Loading…'}</p></section>;
  const keep=rows=>rows.filter(r=>(frame==='All'||r.frame===frame)&&(side==='All'||r.side===side));
  const waiting=keep(Object.values(data.frames).flatMap(f=>f.waiting)).sort((a,b)=>b.closes-a.closes||Math.abs(a.distance)-Math.abs(b.distance)),fresh=keep(data.new),running=keep(data.running),closed=keep(data.closed);
  const name=r=><button type="button" className="triple-name" onClick={()=>setOpen(r)} title="Show the chart">{r.symbol}</button>;
  const live=data.live,ended=live.options.A.closed;
  return <section className="section triple-ema" aria-label="Triple EMA strategy">
    <h3>Triple EMA swing strategy (30 / 50 / 100)</h3>
    <p className="small muted">The three EMAs squeeze or cross, the 30 EMA moves outside the other two, price moves away and comes back to touch an EMA, and then two candles in a row close beyond the last swing. The stop goes just past the far end of the pullback.</p>
    <p role="status">{data.status}</p>
    {error&&<p className="notice warning">{error}</p>}
    {data.tested.summary&&<p className="notice warning">{data.tested.summary}</p>}
    <div className="triple-filters"><label className="field">Chart <select value={frame} onChange={x=>setFrame(x.target.value)}><option>All</option><option value="1H">1 hour</option><option value="1D">Daily</option></select></label>
      <label className="field">Direction <select value={side} onChange={x=>setSide(x.target.value)}><option>All</option><option value="BUY">Buy</option><option value="SELL">Sell</option></select></label></div>
    {open&&<Chart row={open} close={()=>setOpen(null)}/>}
    <h4>New signals, last session</h4>
    <Table label="Triple EMA new signals" heads={['Share','Chart','Direction','Signal at','Entry near','Stop','First target 1.5R','Full target 3R','Risk','Price now']} empty="No new signal on the latest candles."
      rows={fresh.map(r=>[name(r),frames[r.frame],<Side key="s" r={r}/>,stamp(r),money(r.entry,r),money(r.stop,r),money(r.first,r),money(r.full,r),r.suitable?pct(r.risk_pct):<span key="r" className="negative-text">{pct(r.risk_pct)} · outside 0.3–9%</span>,money(r.price,r)])}/>
    <p className="small muted">“Entry near” is the close of the signal candle. The real price is the next candle’s open. Sell trades held overnight need futures or options; shares cannot be sold short for delivery.</p>
    <h4>Waiting for the breakout</h4>
    <Table label="Triple EMA waiting" heads={['Share','Chart','Direction','Level to break','Closes beyond it','Distance','Price now','Stop so far','Pulled back to']} empty="No pullback is waiting for a breakout."
      rows={waiting.map(r=>[name(r),frames[r.frame],<Side key="s" r={r}/>,money(r.level,r),r.closes+' of 2',pct(Math.abs(r.distance))+(r.distance<0?' beyond':' away'),money(r.price,r),money(r.stop,r),r.retested+' EMA'])}/>
    <h4>Trades being followed</h4>
    <Table label="Triple EMA running" heads={['Share','Chart','Direction','Signal at','Entered at','Stop','1.5R reached','Option A: 3R','Option B: 50 EMA close','Option C: trail 100 EMA']} empty="No trade is open."
      rows={running.map(r=>[name(r),frames[r.frame],<Side key="s" r={r}/>,stamp(r),money(r.fill,r),money(r.stop,r),r.reached_first?'Yes':'Not yet',<Option key="a" r={r} name="A"/>,<Option key="b" r={r} name="B"/>,<Option key="c" r={r} name="C"/>])}/>
    <p className="small muted">These are followed on paper from the next candle’s open. The app places no orders. 1R is the distance from entry to stop. Options B and C begin after 1.5R is reached; until then the first stop applies.</p>
    {closed.length>0&&<details><summary>Finished in the last three weeks ({closed.length})</summary>
      <Table label="Triple EMA finished" heads={['Share','Chart','Direction','Signal at','Entered at','Option A','Option B','Option C','Seen live']} rows={closed.map(r=>[name(r),frames[r.frame],<Side key="s" r={r}/>,stamp(r),money(r.fill,r),
        ...(r.note?[r.note,'—','—']:['A','B','C'].map(k=><Option key={k} r={r} name={k}/>)),r.live?'Yes':'No, from old candles'])}/></details>}
    <p>{live.signals?`Live record: ${live.signals} signals since the scan began. `+(ended?`Option A finished ${ended}: ${live.options.A.won} won, average ${signed(live.options.A.average)} before costs.`:'None has finished yet.'):'Live record: no signal yet. Signals found in older candles are not counted.'}</p>
    {data.tested.rows.length>0&&<details><summary>How it did on past data</summary>
      <Table label="Triple EMA test results" heads={['Trades','Period','Exit','Number','Won','Average a trade','Likely range','Other shares, same moment']} rows={data.tested.rows.map(r=>[r.name,r.period,r.exit,r.trades.toLocaleString('en-IN'),r.won+'%',<span key="n" className={tone(r.net_r)}>{signed(r.net_r)}</span>,signed(r.low_r)+' to '+signed(r.high_r),r.chance_r==null?'—':signed(r.chance_r)])}/>
      {(data.tested.notes||[]).map((n,i)=><p key={i} className="small muted">{n}</p>)}</details>}
    <details><summary>Coverage and exact rules</summary>
      {Object.entries(data.frames).map(([k,f])=><p key={k} className="small">{frames[k]}: {f.checked} of {f.listed} checked up to {k==='1D'?day(f.asof):when(f.asof)}. {f.moving} have crossed and are waiting for a pullback. {f.waiting_count>f.waiting.length&&f.waiting_count+' are waiting for a breakout; the '+f.waiting.length+' nearest are listed. '}{f.too_new>0&&f.too_new+' have too little history. '}{f.missing.length>0&&'No current candle for '+f.missing.slice(0,12).join(', ')+'.'}</p>)}
      <ul><li>Squeeze: the three EMAs within 1 ATR of each other, or all three pairs crossing, in the 20 candles before the 30 EMA moves outside.</li>
        <li>First move: one whole candle clear of all three EMAs. Pullback: a later candle touches an EMA.</li>
        <li>Level: the highest high (Buy) or lowest low (Sell) since the crossover. A failed push through it moves it further out.</li>
        <li>Entry: two closes in a row beyond the level, with the EMAs in order 30, 50, 100. If the 30 EMA crosses back first, the setup is cancelled.</li>
        <li>Stop: 0.1 ATR past the far end of the pullback. One trade for each crossover.</li>
        <li>Hourly charts follow a trade for 15 sessions, daily charts for 60.</li>
        <li>Checked: NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX and every share with futures. Commodities and 15-minute charts are not covered.</li></ul></details>
  </section>;
}