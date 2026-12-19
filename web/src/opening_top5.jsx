import React,{useEffect,useState} from 'react';
import Guide from './trade_guide.jsx';

const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const money=v=>Number.isFinite(v)?'₹'+n2(v):'—';
const signed=(v,unit='%')=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+unit:'—';
const tone=v=>!Number.isFinite(v)||v===0?'':v>0?'positive-text':'negative-text';
const when=s=>s?new Date(s).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',hour:'numeric',minute:'2-digit'}):'—';
const STATE={WAITING:'Waiting for the break (until 11:15)','NO BREAK':'No break by 11:15: no trade','IN TRADE':'In trade',TARGET:'Target 1 hit',
  STOP:'Stop hit',CLOSED:'Closed at 15:15',GAPPED:'Opened too far past the level: no trade'};

function Pick({x,rank}){
  const buy=x.side==='BUY';
  const result=Number.isFinite(x.net)?<span className={tone(x.net)}>{signed(x.net)} after costs</span>:null;
  return <article className={'top5-card '+(buy?'top5-buy':'top5-sell')} aria-label={`${rank}. ${x.symbol} ${x.side}`}>
    <div className="top5-head"><span className="top5-rank">#{rank}</span><b className="top5-symbol">{x.symbol}</b>
      <b className={buy?'positive-text':'negative-text'}>{buy?'BUY above':'SELL below'} {money(x.entry)}</b>
      <span className="small muted">volume {n2(x.rvol)}× usual · {signed(x.change)} at 09:40</span></div>
    {x.skip?<p className="small sm-weak">{x.skip}</p>:
    <dl className="top5-levels">
      <div><dt>Entry (break of the 09:15–09:40 range)</dt><dd>{money(x.entry)}</dd></div>
      <div><dt>Stop loss (other side of the range)</dt><dd>{money(x.stop)} <span className="small muted">({n2(x.risk_pct)}%)</span></dd></div>
      <div><dt>Target 1 · 1R (tested exit)</dt><dd className="positive-text">{money(x.target1)}</dd></div>
      <div><dt>Target 2 · 2R (reference only)</dt><dd>{money(x.target2)}</dd></div>
    </dl>}
    <p className="small"><b>Footprints:</b> {(x.why||[]).join(', ')} · steady volume {Math.round(100*(x.persist||0))}% of 5-minute bars · VWAP {money(x.vwap)} · heavy-volume price {money(x.node)}</p>
    <p className="small" role="status"><b>Now:</b> {STATE[x.state]||x.state||'—'}{x.at?' · '+x.at:''}{Number.isFinite(x.price)&&x.state!=='WAITING'?' at '+money(x.price):''}{result?<> · {result}</>:null}{Number.isFinite(x.last)?' · last '+money(x.last):''}</p>
    <Guide g={x.guide} open/>
  </article>;
}

export default function OpeningTop5(){
  const [data,setData]=useState(null),[error,setError]=useState('');
  useEffect(()=>{let alive=true;
    const load=()=>fetch('/api/v1/market-insights/opening-top5',{cache:'no-store'}).then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.note||'Unavailable');return d;})
      .then(d=>{if(alive){setData(d);setError('');}}).catch(x=>alive&&setError(x.message));
    load();const id=setInterval(load,60000);return()=>{alive=false;clearInterval(id);};},[]);
  const picks=data?.picks||[];
  return <section className="section top5" aria-label="Top 5 by 09:40">
    <h3>Top 5 by 09:40 · where institutions and big money came in</h3>
    <p className="small muted">At 09:40 the app checks the 300 most traded NSE shares and reads the first 25 minutes of the busiest: volume against usual for the time
      of day, steady volume bar after bar (how VWAP and TWAP algorithms split a large order), the price holding above or below VWAP, buyers or sellers closing each
      minute, heavy volume absorbed near the low or high, and strength against the average share. A pick needs volume at least 3 times usual and three of four signs
      agreeing. The five with the most volume whose opening range puts the stop 0.3–3% away are listed with their levels (wider ones are shown as watch only). <b>Enter only if the price breaks the 09:15–09:40 range in the listed direction by 11:15;</b> exit
      at the stop, at Target 1, or at 15:15.</p>
    {error&&<p className="notice warning">{error}</p>}
    {data?.note&&<p className="notice small">{data.note}</p>}
    {data?.day&&<p role="status" className="small">List of {data.day} · built {when(data.built)}{data.late?' (the app started after 09:45: the first 25 minutes were read from the candles; a share that was busy at 09:40 but quiet later may be missing)':''} · {data.read} busy shares read of {data.universe} · average share {signed(data.market)} at 09:40{data.followed?' · followed '+when(data.followed):''}</p>}
    {data?.day&&!picks.length&&<p className="empty">{data.wide?.length?'No share met every rule at 09:40: the busy shares with a clear footprint had an opening range too wide for a 0.3–3% stop.':'No share had 3 times its usual volume with a clear footprint at 09:40.'} No picks today. The test had picks on about half of the days.</p>}
    <div className="top5-grid">{picks.map((x,i)=><Pick key={x.symbol} x={x} rank={i+1}/>)}</div>
    {data?.wide?.length>0&&<p className="small muted">Clear footprint but the stop would be too far (watch only, not tested): {data.wide.map(w=>`${w.symbol} ${w.side} (${n2(w.rvol)}×, stop ${n2(w.risk_pct)}% away)`).join(' · ')}</p>}
    {data?.watch?.length>0&&<p className="small muted">Also busy at 09:40 but without a clear lean: {data.watch.map(w=>`${w.symbol} (${n2(w.rvol)}×, ${signed(w.change)})`).join(' · ')}</p>}
    {data?.tested&&<p className="notice warning small">{data.tested}</p>}
    <p className="small muted">Research from measured history, not personal advice. Volume shows that big money is active; it does not guarantee the direction. Size each trade so that the stop is a loss you accept.</p>
  </section>;
}
