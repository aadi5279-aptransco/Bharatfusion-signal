import React,{useEffect,useState} from 'react';
import {Tested} from './compact.jsx';

const num=v=>Number.isFinite(v)?v.toLocaleString('en-IN'):'—';
const TREND={Bullish:'positive-text',Bearish:'negative-text',Neutral:'muted'};
const day=s=>s?new Date(s+'T12:00:00+05:30').toLocaleDateString('en-IN',{weekday:'short',day:'numeric',month:'short'}):'—';
// What an action means for NIFTY: +1 it gains when NIFTY rises, -1 when NIFTY falls.
const WAY={1:['positive-text','▲','Up'],'-1':['negative-text','▼','Down'],0:['muted','▬','Mixed']};
const way=(v,put)=>!Number.isFinite(v)||!v?0:(v>0?1:-1)*(put?-1:1);
function Arrow({w,word=true}){const [cls,mark,text]=WAY[w]||WAY[0];return <span className={'pt-way '+cls}><i aria-hidden="true">{mark}</i>{word?' '+text:<span className="sr-only"> {text}</span>}</span>;}
const HEAD={Future:'Futures',CE:'Calls (CE)',PE:'Puts (PE)'};

// view 'day': what each group did today and the trend of the running expiry. view 'expiries': the table of every stored expiry.
export default function ParticipantTrend({view='day'}){
  const [d,setD]=useState(null),[error,setError]=useState('');
  useEffect(()=>{let alive=true;
    const load=()=>fetch('/api/v1/market-insights/participant-trend').then(async r=>{const x=await r.json();if(!r.ok)throw Error(x.status||'Participant trend unavailable');return x;})
      .then(x=>{if(alive){setD(x);setError('');}}).catch(x=>alive&&setError(x.message));
    load();const id=setInterval(load,60000);return()=>{alive=false;clearInterval(id);};},[]);
  const title=view==='day'?'FII, DII, Pro and Retail in index futures and options':'Trend for each NIFTY expiry';
  if(!d||d.status!=='OK') return <section className="section ptrend"><h3>{title}</h3><p className="muted small">{d?.status||error||'Loading…'}</p></section>;
  const t=d.day_trend||{},now=(d.expiries||[]).find(x=>!x.complete);
  if(view==='day')return <section className="section ptrend" aria-label="Participant net changes and trend">
    <h3>{title} · {day(d.date)}</h3>
    <p className="ptrend-verdict">Day trend: <b className={TREND[t.trend]}>{t.trend||'—'}</b>{now?<> · Expiry of {day(now.expiry)} so far: <b className={TREND[now.trend.trend]}>{now.trend.trend}</b></>:null}</p>
    <div className="tablewrap"><table aria-label="Participant net changes"><thead><tr><th>Net change in contracts</th>{d.rows[0]?.cells.map(c=><th key={c.instrument}>{HEAD[c.instrument]||c.instrument}</th>)}<th>Together</th></tr></thead>
      <tbody>{d.rows.map(r=><tr key={r.code}><td><b>{r.participant}</b></td>{r.cells.map(c=>{const w=c.way??way(c.change,c.instrument==='PE');return <td key={c.instrument} className={WAY[w][0]}>{num(c.change)}<div className="small">{(c.activity||'').split(' ')[0]} {w?<Arrow w={w}/>:null}</div></td>;})}
        <td>{r.impact?<b className="pt-all"><Arrow w={r.impact.way}/></b>:'—'}</td></tr>)}</tbody></table></div>
    <p className="small muted"><span className="positive-text">▲ Up</span>: this trade gains when NIFTY rises. <span className="negative-text">▼ Down</span>: it gains when NIFTY falls. The arrows explain the day that is over; for the next day they were right only about half the time.</p>
    {d.tested&&<Tested line="right for 59% of expiries to Nov 2025, but only 47% in the year after. A picture of positions, not a forecast."><p>{d.tested.text}</p>{d.tested.impact&&<p>{d.tested.impact}</p>}
      <p>Net = long − short contracts in NSE's participant report (index futures, index calls, index puts; all expiries together). FII and Pro get +1 for each bought future, bought call or sold put and −1 for the opposite; Bullish at +2 or more, Bearish at −2 or less.</p></Tested>}
  </section>;
  return <section className="section ptrend" aria-label="Trend for each expiry">
    <h3>{title}</h3>
    {!(d.expiries||[]).length&&<p className="small muted">Waiting for verified NIFTY expiry dates from Dhan.</p>}
    <div className="tablewrap"><table aria-label="Trend for each expiry"><thead><tr><th>Expiry</th><th>Data to</th><th>FII fut / CE / PE</th><th>Pro fut / CE / PE</th><th>Retail fut / CE / PE</th><th>Trend</th></tr></thead>
      <tbody>{(d.expiries||[]).map(x=>{const c=k=>x.changes.find(r=>r.code===k);const cell=k=>{const r=c(k);return r?<span>{[r.future,r.call,r.put].map((v,i)=><span key={i}>{i?' / ':''}<span className={WAY[way(v,i===2)][0]}>{num(v)} <Arrow w={way(v,i===2)} word={false}/></span></span>)}</span>:'—';};
        return <tr key={x.expiry}><td>{day(x.expiry)}{x.complete?'':' (running)'}</td><td>{day(x.last)}</td><td>{cell('FII')}</td><td>{cell('PRO')}</td><td>{cell('CLIENT')}</td>
          <td><b className={TREND[x.trend.trend]}>{x.trend.trend}</b> <span className="small muted">{x.trend.score>0?'+':''}{x.trend.score}</span></td></tr>;})}</tbody></table></div>
    <p className="small muted">Each row adds up the changes from the report before the window to its last report.</p>
  </section>;
}
