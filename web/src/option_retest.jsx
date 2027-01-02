import {Tested,firstSentence} from './compact.jsx';
import React,{useEffect,useRef,useState} from 'react';
import {CandlestickSeries,createChart,createSeriesMarkers} from 'lightweight-charts';

const ROOT='/api/v1/market-insights/option-retest';
const number=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2}):'—';
const rupees=v=>Number.isFinite(v)?'₹'+number(v):'—';
const whole=v=>Number.isFinite(v)?'₹'+Math.round(v).toLocaleString('en-IN'):'—';
const signed=v=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(1)+'%':'—';
const tone=v=>!Number.isFinite(v)||Math.abs(v)<.05?'':v>0?'positive-text':'negative-text';
const zone={timeZone:'Asia/Kolkata'};
const clock=s=>s?new Date(s).toLocaleTimeString('en-IN',{...zone,hour:'2-digit',minute:'2-digit',hour12:false}):'—';
const day=s=>s?new Date(s).toLocaleDateString('en-IN',{...zone,weekday:'short',day:'numeric',month:'short'}):'—';
const called=r=>r.option?.name||r.symbol+(r.side>0?' CE':' PE');
const setups={BREAK:'Breakout and retest',TRAP:'Trap reversal after retest'};
const FEW=8;

function Table({heads,rows,label,empty}) {
  const [all,setAll]=useState(false);
  if(!rows.length) return <p className="empty">{empty}</p>;
  return <><div className="tablewrap"><table aria-label={label}><thead><tr>{heads.map(h=><th key={h}>{h}</th>)}</tr></thead>
    <tbody>{(all?rows:rows.slice(0,FEW)).map((r,i)=><tr key={i}>{r.map((c,k)=><td key={k}>{c}</td>)}</tr>)}</tbody></table></div>
    {rows.length>FEW&&<button type="button" className="triple-more" onClick={()=>setAll(!all)}>{all?'Show fewer':'Show all '+rows.length}</button>}</>;
}

function Chart({row,close}) {
  const box=useRef(null),[data,setData]=useState(null),[error,setError]=useState('');
  useEffect(()=>{let alive=true;setData(null);setError('');
    fetch(ROOT+'/chart?'+new URLSearchParams({segment:row.segment,id:row.id})).then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.error);return d;})
      .then(d=>alive&&setData(d)).catch(x=>alive&&setError(x.message||'Chart unavailable'));return()=>{alive=false;};},[row.segment,row.id]);
  useEffect(()=>{
    if(!box.current||!data?.candles?.length) return;
    const css=getComputedStyle(box.current);
    const chart=createChart(box.current,{autoSize:true,height:400,layout:{background:{color:css.getPropertyValue('--panel').trim()},textColor:css.getPropertyValue('--muted').trim()},
      grid:{vertLines:{visible:false},horzLines:{color:css.getPropertyValue('--line').trim()}},
      localization:{timeFormatter:t=>new Date(t*1000).toLocaleString('en-IN',{...zone,dateStyle:'medium',timeStyle:'short'})},
      timeScale:{timeVisible:true,tickMarkFormatter:(t,kind)=>kind<3?new Date(t*1000).toLocaleDateString('en-IN',{...zone,day:'numeric',month:'short'}):new Date(t*1000).toLocaleTimeString('en-IN',{...zone,hour:'2-digit',minute:'2-digit',hour12:false})}});
    const s=data.setup,shown=s?[s.stop,s.t1,s.t2].filter(Number.isFinite):[];
    const bars=chart.addSeries(CandlestickSeries,{upColor:'#159879',downColor:'#dd5265',borderVisible:false,wickUpColor:'#159879',wickDownColor:'#dd5265',
      autoscaleInfoProvider:base=>{const v=base();if(v?.priceRange&&shown.length){v.priceRange.minValue=Math.min(v.priceRange.minValue,...shown);v.priceRange.maxValue=Math.max(v.priceRange.maxValue,...shown);}return v;}});
    bars.setData(data.candles);
    const line=(price,title,color,style=0)=>price!=null&&bars.createPriceLine({price,title,color,lineWidth:1,lineStyle:style,axisLabelVisible:true});
    for(const v of data.levels) line(v.price,v.name.length>30?v.name.slice(0,28)+'…':v.name,'#8892a6',2);
    if(s){line(s.stop,'Stop','#c43d55');line(s.entry,'Entry','#4688bb');line(s.t1,'Target 1','#12805f');line(s.t2,'Target 2','#12805f');}
    if(data.marks.length) createSeriesMarkers(bars,data.marks.map(m=>({time:m.time,text:m.text,position:m.side>0?'belowBar':'aboveBar',
      shape:m.text.endsWith('signal')?(m.side>0?'arrowUp':'arrowDown'):'circle',color:m.side>0?'#159879':'#dd5265'})));
    const count=data.candles.length;chart.timeScale().setVisibleLogicalRange({from:Math.max(0,count-75),to:count+6});
    return()=>chart.remove();
  },[data]);
  return <section className="triple-chart" aria-label={'Retest chart for '+row.symbol}>
    <div className="section-head"><h3>{row.symbol} · 15 minutes</h3><button type="button" className="triple-more" onClick={close}>Close chart</button></div>
    <p className="small muted">Prices of {row.symbol} itself, not of the option.</p>
    {error&&<p className="notice warning">{error}</p>}{!data&&!error&&<p className="muted">Loading…</p>}
    <div ref={box} className="triple-canvas"/>
  </section>;
}

function state(r) {
  const t=r.touched||{},last=['t2','stop','t1'].find(k=>t[k]);
  if(r.state==='HALF') return 'Target 1 reached. Stop is now the buying price';
  if(last) return {t2:'Target 2 reached',t1:'Target 1 reached',stop:'Stop reached: sell'}[last]+' at '+clock(t[last].at);
  return r.state==='NEW'?'New':'Open';
}

const reasons={STOPPED:'Stopped','TARGET 2':'Both targets','BACK TO ENTRY':'Target 1, then back to the buying price',TIME:'Closed at the end of the day',MISSED:'Missed',LOST:'Not followed to the end'};

function Card({r,show}) {
  const o=r.option||{},x=o.t2?levels(o):{},live=r.now?.bid,change=o.buy&&live?100*(live/o.buy-1):NaN,up=r.side>0;
  return <article className={'retest-card '+(up?'up':'down')} aria-label={'Signal '+called(r)}>
    <header><b>BUY {called(r)}</b><span className={'retest-state '+(r.state==='NEW'?'new':'')}>{state(r)}</span></header>
    {o.t2?<dl>
      <div><dt>Buy near</dt><dd>{rupees(o.buy)}</dd></div><div><dt>SL1</dt><dd className="negative-text">{rupees(x.sl1)}</dd></div><div><dt>SL2</dt><dd className="negative-text">{rupees(x.sl2)}</dd></div>
      <div><dt>Target 1</dt><dd className="positive-text">{rupees(o.t1)}</dd></div><div><dt>Target 2</dt><dd className="positive-text">{rupees(o.t2)}</dd></div><div><dt>Target 3</dt><dd className="positive-text">{rupees(x.t3)}</dd></div>
      <div><dt>Price now</dt><dd>{rupees(live)} <small className={tone(change)}>{Number.isFinite(change)?signed(change):''}</small></dd></div></dl>
      :<p className="notice warning">{o.error||'Option price unavailable'}. Use the {r.symbol} levels below.</p>}
    <p className="small">{r.symbol} now {number(r.now?.price)} · signal at {number(r.entry)} · <b>stop {number(r.stop)}</b> · targets {number(r.t1)} and {number(r.t2)}</p>
    <p className="small muted">{r.title}, {up?'up through':'down through'} {number(r.level)} ({r.names.join(', ')}). {r.trapped_at?`False breakout at ${clock(r.broke_at)}, failed by ${clock(r.trapped_at)}`:`Breakout ${clock(r.broke_at)}`}, retest {clock(r.retest_at)}, signal {clock(r.at)}.</p>
    {o.t2&&<p className="small muted">One lot of {o.lot}: costs {whole(o.cost)}, about {whole(o.risk)} lost at the stop, {whole(o.gain1)} gained at target 1. Do not enter once {r.symbol} is {up?'above':'below'} {number(r.limit)}.</p>}
    {r.notes.length>0&&<ul className="small retest-notes">{r.notes.map(n=><li key={n}>{n}</li>)}</ul>}
    {r.fake?.warnings?.length>0&&(r.fake.avoid?<p className="notice warning fake-avoid"><b>AVOID — likely fake breakout.</b> {r.fake.warnings.join('; ')}.</p>
      :<p className="small muted">Fake-breakout warning: {r.fake.warnings.join('; ')}.{r.fake.measured===false?' On same-day index charts this check has not been shown to work, so it never marks Avoid there.':''}</p>)}
    <button type="button" className="triple-more" onClick={()=>show(r)}>Show chart</button>
  </article>;
}

// The names of the tab's buttons and of the scan are written differently: CRUDEOIL and CRUDE OIL.
const plain=s=>String(s||'').toUpperCase().replace(/[^A-Z]/g,'').replace(/^NIFTYBANK$/,'BANKNIFTY');
// The option's own stop first, never more than 15% away; the second stop is where the setup fails, never more than 25% away. Target 3 is as far again as 2 from 1.
function levels(o){
  const tick=v=>Math.max(.05,Math.round(v*20)/20),sl1=tick(Math.max(o.stop,o.buy*.85)),far=o.stop<sl1-.05?o.stop:o.buy-1.6*(o.buy-sl1);
  return {sl1,sl2:Math.min(tick(Math.max(far,o.buy*.75)),tick(sl1-.05)),t3:tick(o.t2+(o.t2-o.t1))};
}
export default function OptionRetest({tab,only=''}) {
  const [data,setData]=useState(null),[error,setError]=useState(''),[side,setSide]=useState('All'),[chart,setChart]=useState(null),[all,setAll]=useState(false);
  useEffect(()=>{
    let alive=true;setData(null);
    const load=()=>fetch(ROOT+'?tab='+tab).then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.error||'Scan unavailable');return d;})
      .then(d=>{if(alive){setData(d);setError('');}}).catch(x=>alive&&setError(x.message));
    load();const id=setInterval(load,15000);return()=>{alive=false;clearInterval(id);};
  },[tab]);
  const title=only?'Breakout and retest signals · '+only:tab==='index'?'Breakout and retest signals: index and Crude Oil options':'Breakout and retest signals: F&O stock options';
  if(!data) return <section className="section option-retest" aria-label="Breakout and retest signals"><h3>{title}</h3><p className="muted">{error||'Loading…'}</p></section>;
  const keep=rows=>rows.filter(r=>(!only||plain(r.symbol)===plain(only))&&(side==='All'||(r.side>0)===(side==='CE')));
  const open=keep(data.open),watch=keep(data.watch),traps=keep(data.traps),skips=keep(data.skips),closed=keep(data.closed),late=keep(data.late),live=data.live;
  const name=r=><button type="button" className="triple-name" onClick={()=>setChart(r)} title="Show the chart">{r.symbol}</button>;
  const way=r=><b className={r.side>0?'positive-text':'negative-text'}>{r.side>0?'CE':'PE'}</b>;
  const level=r=>number(r.level)+' · '+r.names.join(', ');
  return <section className="section option-retest" aria-label="Breakout and retest signals">
    <h3>{title}</h3>
    <p role="status">{data.status}</p>
    {error&&<p className="notice warning">{error}</p>}
    <Tested line={firstSentence(data.tested.summary)}><p>Price closes beyond support or resistance, comes back to it, holds, and turns. Only then a signal names the at-the-money CE or PE. If the breakout fails first, it is marked as a trap and the other side is watched.</p><p>{data.tested.summary}</p>{data.tested.rows.length>0&&<>
      <Table label="Retest test results" heads={['Signals','Period','Number','Made money','Average result','Likely range']} rows={data.tested.rows.map(r=>[r.name,r.period,r.trades.toLocaleString('en-IN'),r.won+'%',<span key="n" className={tone(r.value)}>{r.text}</span>,r.range])}/>
      {data.tested.notes.map((n,i)=><p key={i} className="small muted">{n}</p>)}</>}</Tested>
    <div className="triple-filters"><label className="field">Show <select value={side} onChange={x=>setSide(x.target.value)}><option value="All">CE and PE</option><option value="CE">CE only</option><option value="PE">PE only</option></select></label></div>
    {chart&&<Chart row={chart} close={()=>setChart(null)}/>}
    <h4>Signals{open.length?` (${open.length})`:''}</h4>
    {!open.length?<p className="empty">{data.today?`No open signal. New entries until ${data.last_entry}.`:'No open signal. The next check follows the next market session.'}</p>:
      <><div className="retest-cards">{(all?open:open.slice(0,FEW)).map(r=><Card key={r.key} r={r} show={setChart}/>)}</div>
        {open.length>FEW&&<button type="button" className="triple-more" onClick={()=>setAll(!all)}>{all?'Show fewer':'Show all '+open.length}</button>}</>}
    {tab==='stocks'&&open.length>1&&<p className="small muted">New signals are listed with the cheapest option to trade first. No other order did better on past data.</p>}
    <h4>Waiting for the retest{!only&&data.watch_count>watch.length?` (${watch.length} of ${data.watch_count})`:''}</h4>
    <Table label="Waiting for the retest" heads={[tab==='index'?'Index':'Share','Option side','Setup','Level','Broke at','Waiting for','Price now','Against it now']} empty="No level has been broken and is waiting."
      rows={watch.map(r=>[name(r),way(r),setups[r.kind],level(r),clock(r.broke_at),r.stage==='CONFIRM'?'A candle that turns away from the level':'Price to come back to the level',number(r.price),r.blocked.length?r.blocked.join('; '):'—'])}/>
    <h4>Traps today</h4>
    <Table label="Traps today" heads={[tab==='index'?'Index':'Share','Breakout that failed','Level','Broke at','Back inside by']} empty="No failed breakout today."
      rows={traps.map(r=>[name(r),r.side>0?'Upward: CE buyers trapped':'Downward: PE buyers trapped',level(r),clock(r.broke_at),clock(r.trapped_at)])}/>
    {skips.length>0&&<details><summary>Signals not given, because the market was against them ({skips.length})</summary>
      <Table label="Signals not given" heads={['Share','Option side','Setup','Level','Time','Reason']} rows={skips.map(r=>[name(r),way(r),setups[r.kind],level(r),clock(r.at),r.why.join('; ')])}/></details>}
    {late.length>0&&<details><summary>Found too late to enter ({late.length})</summary><p className="small muted">These signals came while the app was closed or still loading.</p>
      <Table label="Found too late" heads={[tab==='index'?'Index':'Share','Option side','Setup','Signal at','Entry level','Stop','Targets','So far']} rows={late.map(r=>[name(r),way(r),r.title,clock(r.at),number(r.entry),number(r.stop),number(r.t1)+' and '+number(r.t2),Number.isFinite(r.r)?<span key="r" className={tone(r.r*10)}>{(r.r>0?'+':'')+r.r.toFixed(2)}R</span>:'—'])}/></details>}
    {closed.length>0&&<details><summary>Finished in the last ten days ({closed.length})</summary>
      <Table label="Finished signals" heads={['Option','Setup','Signal at','Bought at','Sold at','Result','How it ended']} rows={closed.map(r=>[name({...r,symbol:called(r)}),r.title,day(r.at)+' '+clock(r.at),rupees(r.option?.buy),r.sold.length?r.sold.map(rupees).join(', '):'—',
        r.result?<span key="r" className={tone(r.result.pct)}>{signed(r.result.pct)} · {whole(r.result.rupees)} a lot</span>:r.live?'No option price':'Found too late',r.note||reasons[r.why]||r.why])}/></details>}
    <p>{live.signals?`Live record: ${live.signals} signal${live.signals===1?'':'s'} given in time. `+(live.closed?`${live.closed} finished with option prices: ${live.won} made money, average ${signed(live.average)} of the price paid, before brokerage and taxes.`:'None has finished with option prices yet.'):'Live record: no signal given in time yet.'}</p>
    <details><summary>Exact rules</summary><ul>
      <li>Levels: the previous day’s high and low, the five-day high and low, the first 30 minutes’ high and low{tab==='index'?' (Crude Oil: from 9:00)':''}, and prices where the market turned three times or more in about a month.</li>
      <li>Signals use completed 15-minute candles. Breakout: a close beyond the level. Retest: price comes back to the level without closing back through it. Signal: the next candle that closes in the breakout’s direction.</li>
      <li>Trap: the breakout closes back inside within three candles. The other side is then traded, but only after its own retest.</li>
      <li>{tab==='index'?'Checked: NIFTY, BANKNIFTY, SENSEX, FINNIFTY, MIDCPNIFTY and Crude Oil futures (MCX).':'Checked: the 120 most traded NSE shares with options, chosen again each week. Options of less traded shares cost more to buy and sell. A signal is not given when NIFTY is moving the other way on the day, or price is on the wrong side of the share’s average price of the day (VWAP).'}</li>
      <li>Stop: just past the retest’s far end, and at least {tab==='index'?'0.35%':'0.75%'} of the price away. Target 1 is 1.5 times that distance, target 2 is 2.5 times.</li>
      <li>Plan: sell half at target 1 and move the stop to the buying price, sell the rest at target 2. With one lot, sell it at target 1. Close everything by 15:10{tab==='index'?', Crude Oil by 23:10':''}.</li>
      <li>Option: the strike nearest to the price. {tab==='index'?'The nearest expiry that is not today.':'The nearest expiry at least four days away, because share options are settled in shares.'} “Buy near” is the seller’s price at that moment. The option’s stop and targets are estimates from today’s volatility; the {tab==='index'?'index':'share'} levels decide.</li>
      <li>New entries until {data.last_entry}. The app never places orders.</li></ul></details>
  </section>;
}
