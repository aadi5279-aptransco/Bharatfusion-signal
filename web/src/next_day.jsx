import React,{useEffect,useState} from 'react';
import {Few,Tested} from './compact.jsx';
import {ResearchChart} from './research.jsx';

// The plan for the next session of NIFTY and SENSEX (server: insights/nextday/). Made while the market is closed; from nine o'clock it stands unchanged for the day. Nothing is ordered.
const ok=Number.isFinite;
const n0=v=>ok(v)?v.toLocaleString('en-IN',{maximumFractionDigits:0}):'—';
const n2=v=>ok(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const pct=(v,d=2)=>ok(v)?(v>0?'+':v<0?'−':'')+Math.abs(v).toFixed(d)+'%':'—';
const tone=v=>!ok(v)||v===0?'':v>0?'positive-text':'negative-text';
const when=s=>s?new Date(s).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',weekday:'short',day:'numeric',month:'short',hour:'numeric',minute:'2-digit'}):'—';
const day=s=>s?new Date(s+'T00:00:00+05:30').toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short'}):'—';
const ARROW={1:['positive-text','▲','up'],'-1':['negative-text','▼','down'],0:['muted','■','neither']};
const TFS=[['1D','Daily'],['1h','1 hour'],['15m','15 min']];
const LAYERS={zones:true,trendlines:true,channels:true,pitchfork:false,fibonacci:false,patterns:true,harmonics:false,levels:true,levels_all:true};
async function get(url){const r=await fetch(url,{cache:'no-store'});const d=await r.json();if(!r.ok)throw Error(d.error||'Not available');return d;}

// Candles with the app's trendlines, channels, patterns and zones, the plan's levels and the expected range of the next session.
function Chart({name,p}){
  const [tf,setTf]=useState('1D'),[c,setC]=useState(null),[d,setD]=useState(null),[error,setError]=useState('');
  useEffect(()=>{let alive=true;setC(null);setD(null);setError('');
    get(`/api/v1/chart-link/candles/${name}?tf=${tf}&count=120`).then(x=>alive&&setC(x)).catch(x=>alive&&setError(x.message));
    get(`/api/v1/chart-link/drawings/${name}?tf=${tf}&count=400`).then(x=>alive&&setD(x)).catch(()=>{});return()=>{alive=false;};},[name,tf,p.built]);
  const flat={},key=p.scenarios.map(x=>x.level).filter(ok);      // the daily chart is small: only the two deciding levels there
  [...p.above,...p.below].filter(x=>tf==='1D'?key.includes(x.price):x.strength>=3).forEach(x=>{flat[(x.price>p.last.close?'PW ':'PD ')+n0(x.price)]=x.price;});
  return <div className="nd-chart"><div className="dk-tools"><span className="small muted">Chart:</span>{TFS.map(([k,l])=><button key={k} type="button" className={'shortlist-chip'+(k===tf?' on':'')} onClick={()=>setTf(k)}>{l}</button>)}</div>
    {error?<p className="small muted">The candles are not available now: {error}</p>:!c?<p className="small muted">Loading the chart…</p>
      :<ResearchChart chart={c} drawings={d} levels={{flat}} layers={LAYERS} band={{low:p.range.low,high:p.range.high,label:'expected range'}} plain/>}
    <p className="small muted">Trendlines, channels, patterns and zones are drawn by the app. The shaded box at the right is the usual range of the next session; {tf==='1D'?'the two lines are the levels that decide the day.':'the lines are levels where several methods meet.'}</p></div>;
}

function Days({d}){
  const parts=[['up','Up day',d.up,'nd-up'],['side','Sideways',d.side,'nd-side'],['down','Down day',d.down,'nd-down']];
  return <div className="nd-days" role="img" aria-label={parts.map(x=>`${x[1]} ${x[2]}%`).join(', ')}>{parts.map(([k,t,v,cls])=><div key={k} className={cls} style={{flexGrow:Math.max(v,8)}}><b>{v}%</b> {t}</div>)}</div>;
}

const Level=({x})=><tr><td><b>{n0(x.price)}</b> <span className={'small '+tone(x.distance_pct)}>{pct(x.distance_pct)}</span></td><td>{x.names.join(', ')}</td>
  <td><span className="nd-bar" aria-hidden="true"><i style={{width:x.chance+'%'}}/></span> {x.chance}%</td></tr>;

function Levels({p}){
  return <div className="tablewrap"><table className="nd-levels"><thead><tr><th>Level</th><th>What is there</th><th>Chance it is touched</th></tr></thead>
    <tbody>{[...p.above].reverse().map(x=><Level key={x.price} x={x}/>)}
      <tr className="nd-close"><td><b>{n2(p.last.close)}</b></td><td>close of {p.last.day_text}</td><td/></tr>
      {p.below.map(x=><Level key={x.price} x={x}/>)}</tbody></table></div>;
}

function Scenario({x,usual}){
  const cls={up:'buy',down:'sell'}[x.key]||'';
  return <article className={'strong-card '+cls} aria-label={x.title}><header><b className={'strong-name '+({up:'positive-text',down:'negative-text'}[x.key]||'')}>{x.title}</b><div className="strong-score"><b>{x.share}%</b><div className="small muted">{usual?'of all past days':'by the model'}</div></div></header>
    <p className="small">{x.trigger}.</p>
    {x.targets.length>0&&<dl>{x.targets.map((t,k)=><div key={t.price}><dt>Target {k+1}</dt><dd>{n0(t.price)}<div className="small muted">{t.names[0]} · {t.chance}%</div></dd></div>)}</dl>}
    <p className="small muted"><b>Wrong when:</b> {x.wrong}</p></article>;
}

function Record({r}){
  if(!r?.days)return <p className="small muted">The record starts with this plan: each one is compared with what the index did and kept here.</p>;
  return <details className="small"><summary>Record of these plans: {r.days} day{r.days===1?'':'s'}, range held on {r.held}{r.called?`, direction right on ${r.right} of ${r.called} calls`:''}</summary>
    <div className="tablewrap"><table><thead><tr>{['Day','Call','Likely opening','Opened','Range told','Low to high','Close'].map(h=><th key={h}>{h}</th>)}</tr></thead><tbody>{r.rows.map(v=><tr key={v.day}><td>{day(v.day)}</td>
      <td>{v.side===1?'higher':v.side===-1?'lower':'none'}{v.did.right==null?'':v.did.right?' ✓':' ✗'}</td><td>{n0(v.open)}</td><td>{n0(v.did.open)}</td><td>{n0(v.low)}–{n0(v.high)}{v.did.held?' ✓':' ✗'}</td><td>{n0(v.did.low)}–{n0(v.did.high)}</td><td className={tone(v.did.change_pct)}>{pct(v.did.change_pct)}</td></tr>)}</tbody></table></div></details>;
}

function Plan({p,record}){
  const c=p.call,a=ARROW[c.side]||ARROW[0];
  return <>
    <p className="small muted">{p.last.day_text}: {p.title} closed at {n2(p.last.close)} (<span className={tone(p.last.change_pct)}>{pct(p.last.change_pct)}</span>) · made {when(p.built)} · {p.reading_text}{p.missing.length?` · not available: ${p.missing.join(', ')}`:''}</p>
    <div className="nd-tiles">
      <div><div className="small muted">Close of the day</div><b className={'nd-big '+(c.side?a[0]:'')}>{c.side?a[1]+' ':''}{c.word}</b><div className="small">{c.text}</div></div>
      <div><div className="small muted">Likely opening</div><b className="nd-big">{p.open?n0(p.open.price):'Not known yet'}</b><div className="small">{p.open?<><span className={tone(p.open.pct)}>{pct(p.open.pct)}</span>, usually {n0(p.open.low)} to {n0(p.open.high)}</>:'Worked out after the US session and again when Asia has opened.'}
        {p.gift?<div>GIFT Nifty {n0(p.gift.price)} ({pct(p.gift.pct)}) at {when(p.gift.asof)}</div>:null}</div></div>
      <div><div className="small muted">Usual range of the day</div><b className="nd-big">{n0(p.range.low)} – {n0(p.range.high)}</b><div className="small">A usual move is ±{p.size_pct.toFixed(2)}%.</div></div>
    </div>
    <Days d={p.days}/>{p.days.usual&&<p className="small muted">These shares are those of all past days: nothing in this reading tells them apart yet.</p>}
    {p.why.length>0&&<p className="small"><b>What moves the call most:</b> {p.why.map((w,i)=><span key={w.name}>{i?', ':''}{w.name} <span className={tone(w.push)}>{w.push>0?'▲':'▼'}</span></span>)}</p>}
    {p.events.length>0&&<p className="notice small"><b>On the calendar:</b> {p.events.map(x=>`${x.at} ${x.title}`).join(' · ')}</p>}
    <Chart name={p.name} p={p}/>
    <h4>Plan for the day</h4><ol className="nd-steps">{p.steps.map(s=><li key={s}>{s}</li>)}</ol>
    <h4>Three ways it can go</h4><div className="strong-cards">{p.scenarios.map(x=><Scenario key={x.key} x={x} usual={p.days.usual}/>)}</div>
    <h4>Levels</h4><Levels p={p}/>
    <h4>What each analysis says · {p.votes.up} up, {p.votes.down} down, {p.votes.flat} neither</h4>
    <Few rows={p.looks} first={8}>{few=><div className="tablewrap"><table className="nd-looks"><tbody>{few.map(v=>{const b=ARROW[v.side];return <tr key={v.key}><td className={b[0]}><span aria-hidden="true">{b[1]}</span><span className="sr-only">{b[2]}</span></td><th scope="row">{v.title}</th><td>{v.text}{v.more.length>0&&<details className="small muted"><summary>More</summary><ul>{v.more.map(m=><li key={m}>{m}</li>)}</ul></details>}</td></tr>;})}</tbody></table></div>}</Few>
    <p className="small muted">This is the picture, not a forecast: on past sessions such signs alone did not tell the next day.</p>
    <details className="small"><summary>World markets</summary><div className="tablewrap"><table><thead><tr>{['Market','Price','Last day','Since our close'].map(h=><th key={h}>{h}</th>)}</tr></thead><tbody>{p.world.map(w=><tr key={w.key}><td>{w.name}</td><td>{n2(w.price)} <span className="muted">{day(w.day)}</span></td><td className={tone(w.day_pct)}>{pct(w.day_pct)}</td><td className={tone(w.since)}>{ok(w.since)?pct(w.since)+(w.what==='opening'?' at its opening':''):'nothing new'}</td></tr>)}</tbody></table></div></details>
    <Record r={record}/>
  </>;
}

export default function NextDay(){
  const [d,setD]=useState(null),[error,setError]=useState(''),[name,setName]=useState('NIFTY');
  useEffect(()=>{let alive=true,id;const load=()=>get('/api/v1/market-insights/next-day').then(x=>{if(alive){setD(x);setError('');id=setTimeout(load,x.status==='WAITING'||x.building?10000:60000);}}).catch(x=>{if(alive){setError(x.message);id=setTimeout(load,30000);}});
    load();return()=>{alive=false;clearTimeout(id);};},[]);
  const p=d?.plans?.[name],t=d?.tested;
  return <section className="section strong next-day" aria-label="Next session of NIFTY and SENSEX">
    <h3>{d?d.day_text:'The next session'} · what NIFTY and SENSEX can do</h3>
    <div className="dk-tools" role="tablist" aria-label="Index">{[['NIFTY','NIFTY 50'],['SENSEX','SENSEX']].map(([k,l])=><button key={k} type="button" role="tab" aria-selected={k===name} className={'shortlist-chip'+(k===name?' on':'')} onClick={()=>setName(k)}>{l}</button>)}
      <span className="small muted" role="status">{d?.building?'Being worked out again…':d&&!d.working?'This is the plan for today. The next one is made after 15:40.':d?'Renewed every half hour until 9:00.':''}</span></div>
    {t&&<Tested line={t.line}><p>{t.text}</p><div className="tablewrap"><table><thead><tr><th>Question</th><th>2014 to Nov 2025</th><th>The 13 months after</th><th>Read as</th></tr></thead><tbody>{t.rows.map(r=><tr key={r.name}><td>{r.name}</td><td>{r.earlier}</td><td>{r.later}</td><td>{r.said}</td></tr>)}</tbody></table></div></Tested>}
    {error&&<p className="notice warning small" role="alert">{error}</p>}{!d&&!error&&<p className="muted">Loading…</p>}
    {d&&!p&&<p className="notice">{d.working?`The analysis is being made. The first time takes about a minute.${/next try/.test(d.state)?' '+d.state:''}`:'No plan was made for today: the app was closed until 9:00.'}</p>}
    {p&&<Plan key={p.name} p={p} record={d.record?.[name]}/>}
    <p className="small muted">Analysis of public prices, not investment advice. No order is placed.</p>
  </section>;
}
