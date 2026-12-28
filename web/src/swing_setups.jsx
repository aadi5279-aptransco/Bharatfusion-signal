import React,{useEffect,useState} from 'react';
import Guide from './trade_guide.jsx';

const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const money=v=>Number.isFinite(v)?'₹'+n2(v):'—';
const signed=(v,unit='%')=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+unit:'—';
const tone=v=>!Number.isFinite(v)||v===0?'':v>0?'positive-text':'negative-text';
const when=s=>s?new Date(s).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',hour:'numeric',minute:'2-digit'}):'—';
const GROUPS=[['open','In trade',r=>r.state==='IN TRADE'],['wait','Waiting for the trigger',r=>r.state==='WAITING'],
  ['done','Closed this week',r=>['TARGET','STOP','TIME'].includes(r.state)],['none','No trade',r=>['CANCELLED','GAPPED','EXPIRED','SKIP'].includes(r.state)]];
const STATE={'IN TRADE':'In trade',WAITING:'Waiting',TARGET:'Target hit',STOP:'Stop hit',TIME:'Closed after 20 sessions',CANCELLED:'Stop side first: cancelled',
  GAPPED:'Opened 3%+ above: skipped',EXPIRED:'Not crossed in 5 sessions',SKIP:'Stop outside 1–12%: watch only'};
const FEW=12;
const res=x=>x?`${signed(x.mean)} (${n2(x.low)} to ${n2(x.high)}, ${x.n} trades, ${x.won}% won)`:'—';

export default function SwingSetups(){
  const [data,setData]=useState(null),[error,setError]=useState(''),[group,setGroup]=useState('wait'),[setup,setSetup]=useState(''),[all,setAll]=useState(false);
  useEffect(()=>{let alive=true;
    const load=()=>fetch('/api/v1/market-insights/swing-setups',{cache:'no-store'}).then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.note||'Unavailable');return d;})
      .then(d=>{if(alive){setData(d);setError('');}}).catch(x=>alive&&setError(x.message));
    load();const id=setInterval(load,60000);return()=>{alive=false;clearInterval(id);};},[]);
  const rows=(data?.rows||[]).filter(r=>!setup||r.setup===setup);
  const test=(GROUPS.find(g=>g[0]===group)||GROUPS[0])[2];
  const shown=rows.filter(test);
  return <section className="section swing-setups" aria-label="Swing setups with a trade guide">
    <h3>Swing setups · coil, reclaim, RS acceleration, money flow, convergence <span className="sm-weak">watch only</span></h3>
    <p className="small muted">Our own versions of the scans described on swingedge.info's public pages, added on top of the lists above and below (nothing
      was replaced). Each setup has a trigger, a stop and an exit, and the app follows it every session and, while the market is open, every minute:
      <b> the guide on each row says what the plan asks for now</b>.</p>
    {error&&<p className="notice warning">{error}</p>}
    {data?.note&&<p className="notice small">{data.note}</p>}
    {data?.tested&&<p className="notice warning small">{data.tested}</p>}
    {data?.setups?.length>0&&<details className="small"><summary>The five setups and what each made in testing</summary>
      <div className="tablewrap"><table aria-label="Swing setup test results"><thead><tr><th>Setup</th><th>Rule</th><th>Exit</th><th>Jul 2024 – Nov 2025</th><th>Dec 2025 – Dec 2026 (read once)</th></tr></thead>
        <tbody>{data.setups.map(s=><tr key={s.key}><td><b>{s.title}</b></td><td>{s.rule}</td><td>{s.exit}</td><td className={tone(s.earlier?.mean)}>{res(s.earlier)}</td><td className={tone(s.later?.mean)}>{res(s.later)}</td></tr>)}</tbody></table></div></details>}
    {data?.asof&&<p className="small" role="status">Setups to {data.asof} · built {when(data.built)}{data.live?' · live prices applied':''}{data.splits_checked?` · splits and bonuses checked with NSE on ${data.splits_checked}`:' · splits and bonuses not checked with NSE yet'}</p>}
    <div className="chip-row" role="tablist" aria-label="Trade state">
      {GROUPS.map(([k,label,f])=><button key={k} type="button" role="tab" aria-selected={group===k} className={'chip'+(group===k?' selected':'')} onClick={()=>{setGroup(k);setAll(false);}}>{label} ({rows.filter(f).length})</button>)}
      <select aria-label="Setup" value={setup} onChange={e=>setSetup(e.target.value)}><option value="">All setups</option>{(data?.setups||[]).map(s=><option key={s.key} value={s.key}>{s.title}</option>)}</select>
    </div>
    {data&&!shown.length&&<p className="empty">None right now.</p>}
    {shown.length>0&&<div className="tablewrap"><table aria-label="Swing setups"><thead><tr><th>Share</th><th>Setup</th><th>Listed</th><th>Entry</th><th>Stop</th><th>Target</th><th>Now</th><th>State</th><th>Risk notes</th><th>Guide</th></tr></thead>
      <tbody>{(all?shown:shown.slice(0,FEW)).map(r=><tr key={r.symbol+r.setup+r.listed}>
        <td><b>{r.symbol}</b><div className="small muted">RS {r.rs??'—'}</div></td><td>{r.title}</td><td>{r.listed}</td>
        <td>{money(r.entry??r.trigger)}<div className="small muted">{r.entry?'bought '+(r.entry_day||'today'):'buy above'}</div></td>
        <td>{money(r.stop)}<div className="small muted">{n2(r.risk_pct)}% risk</div></td><td>{r.target?money(r.target):'20 sessions'}</td>
        <td>{money(r.price??r.last??r.close)}{Number.isFinite(r.net)?<div className={'small '+tone(r.net)}>{signed(r.net)} after costs</div>:null}</td>
        <td>{STATE[r.state]||r.state}{r.provisional?<div className="small muted">today, live</div>:null}{r.state==='IN TRADE'&&Number.isFinite(r.left)?<div className="small muted">{r.left} session(s) left</div>:null}</td>
        <td className="small">{(r.risk_notes||[]).length?r.risk_notes.join('; '):'—'}</td>
        <td className="guide-cell"><Guide g={r.guide}/></td></tr>)}</tbody></table></div>}
    {shown.length>FEW&&<button type="button" className="triple-more" onClick={()=>setAll(!all)}>{all?'Show fewer':'Show all '+shown.length}</button>}
    <p className="small muted">Research from measured history, not personal advice. No order is ever placed by the app. Size each trade so that the stop is a loss you accept.</p>
  </section>;
}
