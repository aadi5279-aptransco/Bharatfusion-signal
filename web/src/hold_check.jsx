import React,{useEffect,useState} from 'react';
import {Few,Tested} from './compact.jsx';

// Who holds the share and why, and whether its figures support holding it (server: insights/fundamentals/owners.py; the user's post of 2 January 2027).
const ok=Number.isFinite;
const num=(v,d=2)=>ok(v)?v.toLocaleString('en-IN',{maximumFractionDigits:d}):'—';
const cr=v=>ok(v)?'₹'+num(v,v<100?1:0)+' cr':'—';
const WORD={HOLD:['strong-yes','The figures support holding'],'CHECK FIRST':['strong-mid','Check first'],'NOT SUPPORTED':['strong-no','The figures do not support holding'],UNKNOWN:['muted','Not enough figures']};
const day=s=>s?new Date(s+'T00:00:00+05:30').toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'long',year:'numeric'}):'—';
const MOVE={NEW:'new this month',MORE:'bought more',LESS:'sold some',SAME:'unchanged'};
const mark=v=>v===true?['yes','✓']:v===false?['no','✗']:['open','?'];

function Owners({m}){
  return <>
    {m.indices.length?<><h5>Index funds: {cr(m.crore)} on {day(m.asof)}</h5><div className="tablewrap"><table><thead><tr><th>Index</th><th>Weight of the share</th><th>Money in it</th><th>Chosen by</th></tr></thead>
      <tbody>{m.indices.map(x=><tr key={x.key}><td>{x.name}</td><td>{num(x.weight)}%</td><td>{cr(x.crore)}</td><td>{x.momentum?'past price strength':'size or sector'}</td></tr>)}</tbody></table></div></>:<p className="small">No index read for {day(m.asof)} contains it.</p>}
    <h5>Fund managers: {m.chosen_n} of {m.read} share funds read</h5>
    {m.chosen.length?<Few rows={m.chosen} first={5}>{few=><div className="tablewrap"><table><thead><tr><th>Fund</th><th>Part of the fund</th><th>Value</th><th>Against the month before</th></tr></thead>
      <tbody>{few.map(x=><tr key={x.house+x.name}><td>{x.name}</td><td>{num(x.pct)}%</td><td>{cr(x.crore)}</td><td>{MOVE[x.move]||'not known'}</td></tr>)}</tbody></table></div>}</Few>:<p className="small">None of them holds it.</p>}
    {m.left.length?<p className="small">Sold out since the month before: {m.left.map(x=>x.name).join(', ')}.</p>:null}
    <p className="small muted">Funds read: {m.houses.join(', ')}. The index part covers all fund houses: weight in the index times the money in every fund on it (AMFI, {m.sizes_of}; weights known for {num(m.covered,0)}% of that money). It is an estimate.</p></>;
}

export default function HoldCheck({symbol,version}){
  const [d,setD]=useState(null),[error,setError]=useState('');
  useEffect(()=>{let alive=true,id;setD(null);setError('');
    const load=()=>fetch('/api/v1/fundamentals/'+encodeURIComponent(symbol)+'/hold-check',{cache:'no-store'}).then(async r=>{const x=await r.json();if(!r.ok)throw Error(x.error||'The hold check could not be read');return x;})
      .then(x=>{if(alive){setD(x);if(x.status==='READING')id=setTimeout(load,15000);}}).catch(x=>alive&&setError(x.message));
    load();return()=>{alive=false;clearTimeout(id);};},[symbol,version]);
  if(error||!d)return <section className="section hold-check" aria-label="Hold check"><h3>Hold check</h3><p className="small muted" role="status">{error||'Reading who holds the share…'}</p></section>;
  if(d.status==='UNAVAILABLE')return <section className="section hold-check" aria-label="Hold check"><h3>Hold check</h3><p className="small muted">{d.reason}</p></section>;
  const [cls,word]=WORD[d.decision]||WORD.UNKNOWN;
  return <section className="section hold-check" aria-label="Hold check">
    <h3>Hold check · who holds it, and why</h3>
    <p className="hold-word"><b className={cls}>{word}</b> <span>{d.why}</span></p>
    <div className="hold-grid">{d.questions.map(q=><div key={q.key}><h5><span className={q.ok===true?'strong-yes':q.ok===false?'strong-no':'muted'}>{mark(q.ok)[1]}</span> {q.text}</h5>
      <ul className="strong-checks">{q.checks.map(c=><li key={c.check} className={mark(c.ok)[0]}><span aria-hidden="true">{mark(c.ok)[1]}</span> {c.check}{ok(c.value)?<span className="muted"> · {num(c.value)}{c.unit}</span>:<span className="muted"> · not known</span>}</li>)}</ul></div>)}</div>
    <h4>{d.kind}</h4>
    <ul className="hold-story">{d.story.map(t=><li key={t}>{t}</li>)}</ul>
    {d.signs.length?<ul className="strong-checks hold-signs">{d.signs.map(s=><li key={s.key} className={s.on?'no':'yes'}><span aria-hidden="true">{s.on?'⚠':'✓'}</span> {s.text}{s.on&&!s.counted?<span className="muted"> Shown only: it did not hold up in the test.</span>:null}</li>)}</ul>:null}
    {d.change.length?<p className="small"><b>What would change the answer:</b> {d.change.join(' · ')}</p>:null}
    {d.status==='READING'&&<p className="notice small" role="status">The month-end portfolios of the funds are being read for the first time this month (two to four minutes). This part fills in by itself.</p>}{d.note&&<p className="small muted">{d.note}</p>}
    {d.month&&<details className="small"><summary>Which indices and which funds</summary><Owners m={d.month}/></details>}
    {d.tested&&<Tested line={d.tested.line}><div className="tablewrap"><table><thead><tr><th>Shares</th><th>Filings to Mar 2025</th><th>Later filings</th><th>Read as</th></tr></thead><tbody>{d.tested.rows.map(r=><tr key={r.name}><td>{r.name}</td><td>{r.earlier}</td><td>{r.later}</td><td>{r.said}</td></tr>)}</tbody></table></div><p>{d.tested.note}</p></Tested>}
    <p className="small muted">From the company's shareholding filing for {day(d.quarter)}, published on {day(d.published)}. A check of published figures, not personal advice.</p>
  </section>;
}
