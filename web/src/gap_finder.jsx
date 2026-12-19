import React,{useEffect,useState} from 'react';

const pct=v=>{if(!Number.isFinite(v))return '—';const n=Math.round(1000*v)/10;return (n>0?'+':'')+(n||0).toFixed(1)+'%';};
const rupees=v=>Number.isFinite(v)?'₹'+v.toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2}):'—';
const times=v=>Number.isFinite(v)?Math.exp(v).toFixed(1)+'×':'—';
const place=v=>Number.isFinite(v)?Math.round(100*v)+'%':'—';
const day=s=>s?new Date(s+'T12:00:00+05:30').toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',weekday:'short',day:'numeric',month:'short'}):'—';
const clock=s=>new Date(s).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'numeric',minute:'2-digit'});
const tone=v=>!Number.isFinite(v)||Math.abs(v)<.0005?'':v>0?'positive-text':'negative-text';

function Table({heads,rows,label}) {
  return <div className="tablewrap"><table aria-label={label}><thead><tr>{heads.map(h=><th key={h}>{h}</th>)}</tr></thead>
    <tbody>{rows.map((r,i)=><tr key={i}>{r.map((c,k)=><td key={k}>{c}</td>)}</tr>)}</tbody></table></div>;
}

const stateHeads=['Day change','In day’s range','Volume','Last hour'];
const state=x=>x?[pct(x.chg),place(x.range_pos),times(x.rvol),pct(x.last_hour)]:['—','—','—','—'];

function Listing({list}) {
  return <>
    <p className="small muted">Ranked at {clock(list.asof)} on {day(list.day)} from {list.checked.toLocaleString('en-IN')} liquid shares, for the open on {day(list.next_day)}.
      {list.changed>0&&' '+list.changed+' left out because their price base changed today.'}
      {list.limited&&' The app was not running all afternoon, so only the best 60 candidates were compared in full.'}</p>
    <p className="small muted">“In day’s range” is 100% at the day’s high and 0% at its low. “Volume” compares trading so far with a full average day.</p>
    <Table label="Gap-up list" heads={['#','Share','Price',...stateHeads,'Why it is here']} rows={list.rows.map(r=>[r.rank,<b key="s">{r.symbol}</b>,rupees(r.price),...state(r),<div key="w">{r.why.join(' · ')}
      {r.layers?.length>0&&<ul className="tab-layers">{r.layers.map((v,i)=><li key={i} className={v.tone}>{(v.tone==='against'?'Caution: ':'Supports: ')+v.text}</li>)}</ul>}</div>])}/>
  </>;
}

const tally=(r,name)=>r?.shares?<p>{name}: {r.lists} {r.lists===1?'list':'lists'}, {r.shares} shares. {r.opened_up} opened higher, {r.opened_2} by 2% or more. Average opening move {pct(r.average)}, against {pct(r.others)} for all liquid shares, before costs.</p>:null;

export default function GapFinder() {
  const [data,setData]=useState(null),[error,setError]=useState(''),[chosen,setChosen]=useState('');
  useEffect(()=>{
    let alive=true;
    const load=()=>fetch('/api/v1/market-insights/gap-finder').then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.error||'Gap-up finder unavailable');return d;})
      .then(d=>{if(alive){setData(d);setError('');}}).catch(x=>alive&&setError(x.message));
    load();const id=setInterval(load,15000);return()=>{alive=false;clearInterval(id);};
  },[]);
  if(!data) return <section className="section" aria-label="Gap-up finder"><h3>Gap-up finder</h3><p className="muted">{error||'Loading…'}</p></section>;
  const shown=data.days.find(d=>d.day===chosen)||data.days[0], past=data.previous;
  return <section className="section gap-finder" aria-label="Gap-up finder">
    <h3>Gap-up finder · list by 3 PM</h3>
    <p className="small muted">{data.rule}</p>
    <p role="status">{data.status}</p>
    {error&&<p className="notice warning">{error}</p>}
    <p className="notice warning">{data.tested.summary}</p>
    {data.current?<Listing list={data.current}/>:<p className="empty">The next list appears here at about 2:50 PM on a market day. Keep the app running from noon.</p>}
    {data.tested.rows?.length>0&&<details><summary>How it did on days it had never seen</summary>
      <Table label="Gap finder test results" heads={['Method','Days','Opened 2% or more higher','Opened 2% or more lower','Average after costs','Likely range']} rows={data.tested.rows.map(r=>[r.name,r.days,r.gap_2_pct+'%',r.gap_down_2_pct+'%',r.net_pct+'%',r.low_pct==null?'—':r.low_pct+'% to '+r.high_pct+'%'])}/></details>}
    {tally(data.live,'Live record')}{tally(data.replay,'Replayed on the past month, not live')}
    {past&&<details><summary>How the list of {day(past.day)} opened{past.replayed?' (replayed, not live)':''}</summary>
      <Table label="Previous gap-up list" heads={['#','Share','Opening move','Highest','Close']} rows={past.rows.map(r=>[r.rank,r.symbol,<span key="o" className={tone(r.opened)}>{pct(r.opened)}</span>,pct(r.reached),pct(r.closed)])}/></details>}
    <h3>Ten biggest gainers each day, last month</h3>
    {shown?<>
      <label className="field">Session <select value={shown.day} onChange={x=>setChosen(x.target.value)}>{data.days.map(d=><option key={d.day} value={d.day}>{day(d.day)}</option>)}</select></label>
      <p className="small muted">The four columns after the opening gap show 2:50 PM on {day(shown.before)}, the afternoon before. NSE shares with at least ₹5 crore of daily trading. A dash means the app has no afternoon record: usually the share was listed less than about six months ago, which is too new to rank.</p>
      <Table label="Daily top gainers" heads={['#','Share','Gain','Opening gap',...stateHeads,'On the list?']} rows={shown.gainers.map(g=>[g.place,<b key="s">{g.symbol}</b>,<span key="g" className={tone(g.gain)}>{pct(g.gain)}</span>,<span key="o" className={tone(g.gap)}>{pct(g.gap)}</span>,...state(g.before),g.listed?'Yes, #'+g.listed+(shown.replayed?' (replay)':''):shown.had_list?'No'+(shown.replayed?' (replay)':''):'No list that day'])}/>
    </>:<p className="empty">The daily record appears after the first evening update.</p>}
    {data.findings.length>0&&<details open><summary>What these shares had in common, {data.findings_period}</summary><ul>{data.findings.map((f,i)=><li key={i}>{f}</li>)}</ul></details>}
  </section>;
}