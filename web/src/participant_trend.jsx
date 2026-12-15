import React,{useEffect,useState} from 'react';

const num=v=>Number.isFinite(v)?v.toLocaleString('en-IN'):'—';
const tone=v=>!Number.isFinite(v)||v===0?'':v>0?'positive-text':'negative-text';
const TREND={Bullish:'positive-text',Bearish:'negative-text',Neutral:'muted'};
const day=s=>s?new Date(s+'T12:00:00+05:30').toLocaleDateString('en-IN',{weekday:'short',day:'numeric',month:'short'}):'—';
const ACT=/Bought Future|Bought Calls|Sold Puts/;

export default function ParticipantTrend(){
  const [d,setD]=useState(null),[error,setError]=useState('');
  useEffect(()=>{let alive=true;
    const load=()=>fetch('/api/v1/market-insights/participant-trend').then(async r=>{const x=await r.json();if(!r.ok)throw Error(x.status||'Participant trend unavailable');return x;})
      .then(x=>{if(alive){setD(x);setError('');}}).catch(x=>alive&&setError(x.message));
    load();const id=setInterval(load,60000);return()=>{alive=false;clearInterval(id);};},[]);
  if(!d) return <div className="ptrend"><h4>FII / DII / Pro / Retail · F&O net changes</h4><p className="muted small">{error||'Loading…'}</p></div>;
  if(d.status!=='OK') return <div className="ptrend"><h4>FII / DII / Pro / Retail · F&O net changes</h4><p className="muted small">{d.status}</p></div>;
  const t=d.day_trend||{};
  return <div className="ptrend" aria-label="Participant net changes and trend">
    <h4>FII / DII / Pro / Retail · F&O net changes, {day(d.date)}</h4>
    <div className="tablewrap"><table aria-label="Participant net changes"><thead><tr><th>Participant</th><th>Instrument</th><th>Net change</th><th>Net activity</th></tr></thead>
      <tbody>{d.rows.flatMap(r=>r.cells.map((c,i)=><tr key={r.code+c.instrument}>{i===0&&<td rowSpan={3}><b>{r.participant}</b></td>}<td>{c.instrument}</td>
        <td className={tone(c.change)}>{num(c.change)}</td><td className={ACT.test(c.activity)?'positive-text':c.activity==='Nil'||c.activity==='No data'?'muted':'negative-text'}>{c.activity}</td></tr>))}</tbody></table></div>
    <p className="ptrend-verdict">Day trend: <b className={TREND[t.trend]}>{t.trend||'—'}</b> <span className="small muted">(FII and Pro score {t.score>0?'+':''}{t.score} of ±6)</span></p>
    <h4>Trend for each NIFTY expiry</h4>
    {!(d.expiries||[]).length&&<p className="small muted">Waiting for verified NIFTY expiry dates from Dhan.</p>}
    <div className="tablewrap"><table aria-label="Trend for each expiry"><thead><tr><th>Expiry</th><th>Data to</th><th>FII fut / CE / PE</th><th>Pro fut / CE / PE</th><th>Retail fut / CE / PE</th><th>Trend</th></tr></thead>
      <tbody>{(d.expiries||[]).map(x=>{const c=k=>x.changes.find(r=>r.code===k);const cell=k=>{const r=c(k);return r?<span>{[r.future,r.call,r.put].map((v,i)=><span key={i} className={tone(v)}>{i?' / ':''}{num(v)}</span>)}</span>:'—';};
        return <tr key={x.expiry}><td>{day(x.expiry)}{x.complete?'':' (running)'}</td><td>{day(x.last)}</td><td>{cell('FII')}</td><td>{cell('PRO')}</td><td>{cell('CLIENT')}</td>
          <td><b className={TREND[x.trend.trend]}>{x.trend.trend}</b> <span className="small muted">{x.trend.score>0?'+':''}{x.trend.score}</span></td></tr>;})}</tbody></table></div>
    <p className="small muted">Net = long − short contracts in NSE's participant report (index futures, index calls, index puts; all expiries together). Each expiry row adds up the changes from the report before the window to its last report. Trend: FII and Pro get +1 for each bought future, bought call or sold put and −1 for the opposite; Bullish at +2 or more, Bearish at −2 or less.</p>
    {d.tested&&<p className={'small '+(d.tested.warning?'notice warning':'')}>{d.tested.text}</p>}
  </div>;
}
