import React,{useEffect,useState} from 'react';

const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const money=v=>Number.isFinite(v)?'₹'+n2(v):'—';
const signed=(v,unit='%')=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+unit:'—';
const tone=v=>!Number.isFinite(v)||v===0?'':v>0?'positive-text':'negative-text';
const STATE={OPEN:'In trade',STOP:'Stop hit',TARGET:'Reached the 20-day average','WEEK OVER':'Week over'};
const cell=x=>x?`${x.won}% won · ${signed(x.mean)} a trade (${x.n} trades)`:'—';
const side=s=><b className={s==='BUY'?'positive-text':'negative-text'}>{s}</b>;

// The user's 25% rule held for a week (28 Dec 2026). It lost on the later test year (stretch_swing_study.py), so it is
// watch-only: the app keeps a record of what each listed share did. Shorts in shares outside F&O are not listed as trades.
export default function StretchSwing(){
  const [data,setData]=useState(null),[error,setError]=useState('');
  useEffect(()=>{let alive=true;
    const load=()=>fetch('/api/v1/market-insights/stretch-swing',{cache:'no-store'}).then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.note||'Unavailable');return d;})
      .then(d=>{if(alive){setData(d);setError('');}}).catch(x=>alive&&setError(x.message));
    load();const id=setInterval(load,60000);return()=>{alive=false;clearInterval(id);};},[]);
  const m=data?.measured,open=data?.open||[],closed=data?.closed||[],preview=data?.preview||[];
  return <section className="section stretch-swing" aria-label="Stretched 25% from the 20-day average, held for a week">
    <h3>Stretched 25% from the 20-day average · held for a week <span className="sm-weak">watch only</span></h3>
    <p className="small muted">The same rule as the 09:30 list in Intraday, held for up to {data?.sessions||5} sessions: <b>25% or more below the 20-day average: BUY; 25% or more above it: SELL</b>.
      In at the 09:30 price, stop {data?.stop||8}% away, profit at the 20-day average, otherwise out at the close of the fifth session. A SELL cannot be held overnight in an ordinary share, so
      only F&amp;O shares (futures or a PE) are listed as SELL.</p>
    {error&&<p className="notice warning">{error}</p>}
    {data?.note&&<p className="notice small">{data.note}</p>}
    {data?.tested&&<p className="notice warning small">{data.tested}</p>}
    {m&&<div className="tablewrap"><table aria-label="One-week back-test"><thead><tr><th>Back-test after costs</th><th>Jan 2024 – Nov 2025</th><th>Dec 2025 – Dec 2026 (read once)</th></tr></thead>
      <tbody>{['BUY','SELL'].map(s=><tr key={s}><td>{side(s)}{s==='SELL'?' (F&O shares)':''}</td><td className={tone(m[s]?.EARLIER?.mean)}>{cell(m[s]?.EARLIER)}</td><td className={tone(m[s]?.LATER?.mean)}>{cell(m[s]?.LATER)}</td></tr>)}</tbody></table></div>}
    {data&&!data.fno_known&&<p className="notice warning small">The F&amp;O list could not be read from Dhan just now, so no SELL is shown.</p>}
    {data?.live&&<p className="small" role="status">Live record: {data.live.n?`${data.live.n} closed, ${data.live.won} won, ${signed(data.live.mean)} a trade after costs`:'no trade has closed yet'}. New shares are added at 09:30 on each trading day.</p>}
    {open.length>0&&<><h4>Being followed</h4><div className="tablewrap"><table aria-label="One-week trades being followed"><thead><tr><th>Share</th><th>Signal</th><th>Listed</th><th>Entry</th><th>Stop</th><th>20-day average (target)</th><th>Last</th><th>Session</th><th>Result after costs</th></tr></thead>
      <tbody>{open.map(t=><tr key={t.symbol+t.day}><td><b>{t.symbol}</b><div className="small muted">{signed(t.stretch)} from average</div></td><td>{side(t.side)}</td><td>{t.day}</td><td>{money(t.entry)}</td><td>{money(t.stop)}</td><td>{money(t.target)}</td><td>{money(t.last)}</td><td>{t.seen} of {data.sessions}</td><td className={tone(t.net)}>{signed(t.net)}</td></tr>)}</tbody></table></div></>}
    {data&&!open.length&&<p className="empty">No share is being followed right now.</p>}
    {closed.length>0&&<><h4>Closed</h4><div className="tablewrap"><table aria-label="Closed one-week trades"><thead><tr><th>Share</th><th>Signal</th><th>Listed</th><th>Out</th><th>Entry</th><th>Exit</th><th>Why</th><th>Result after costs</th></tr></thead>
      <tbody>{closed.map(t=><tr key={t.symbol+t.day}><td><b>{t.symbol}</b></td><td>{side(t.side)}</td><td>{t.day}</td><td>{t.exit_day}</td><td>{money(t.entry)}</td><td>{money(t.exit)}</td><td>{STATE[t.state]||t.state}</td><td className={tone(t.net)}>{signed(t.net)}</td></tr>)}</tbody></table></div></>}
    {data?.preview_asof&&<><h4>Already 25% away at the last close ({data.preview_asof})</h4>
      {preview.length?<div className="tablewrap"><table aria-label="Shares 25% from their average at the last close"><thead><tr><th>Share</th><th>Would be</th><th>Close</th><th>20-day average</th><th>From the average</th></tr></thead>
        <tbody>{preview.map(r=><tr key={r.symbol}><td><b>{r.symbol}</b></td><td>{side(r.side)}</td><td>{money(r.close)}</td><td>{money(r.ma20)}</td><td className={tone(r.stretch)}>{signed(r.stretch)}</td></tr>)}</tbody></table></div>
        :<p className="empty">None that can be held for a week.</p>}
      {data.preview_not_allowed>0&&<p className="small muted">{data.preview_not_allowed} more {data.preview_not_allowed===1?'share is':'shares are'} 25% above the average but not in F&amp;O: a SELL there cannot be held overnight. See Intraday for the same-day list.</p>}</>}
    <p className="small muted">Research from measured history, not personal advice. No order is ever placed by the app.</p>
  </section>;
}
