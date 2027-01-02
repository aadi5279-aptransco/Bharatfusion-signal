import React,{useEffect,useState} from 'react';

const STYLE={positional:'Positional',multibagger:'Multibagger',balanced:'Balanced'};
const ORDER=['quality','growth','valuation','technicals','ownership'];
const SHORT={quality:'Quality',growth:'Growth',valuation:'Value',technicals:'Technicals',ownership:'Ownership'};
const tone=s=>s==null?'':s>=70?'positive-text':s<40?'negative-text':'';
const fmt=v=>v==null||v===''?'—':typeof v==='number'?v.toLocaleString('en-IN',{maximumFractionDigits:2}):String(v);
const VERDICT={'Fits':'BUY','Partly fits':'HOLD','Does not fit':'SELL','Not enough data':''};

function Bar({score}){
  return <span className="sc-bar" aria-hidden="true"><span style={{width:(score??0)+'%'}}/></span>;
}

export function Scorecard({sc,style='balanced'}){
  const [open,setOpen]=useState(null);
  if(!sc) return null;
  return <section className="section" aria-label="Scorecard and investor views">
    <h2>Scorecard and investor views</h2>
    <div className="tile-grid">{Object.entries(sc.overall).map(([k,v])=><div key={k} className="tile">
      <div className="kicker">{STYLE[k].toUpperCase()} SCORE</div>
      <div className={'tile-value '+tone(v.score)}>{v.score??'—'}<span className="small muted">/100 · {v.label}</span></div>
      <div className="small muted">{ORDER.filter(p=>sc.weights[k][p]).map(p=>SHORT[p]+' '+Math.round(100*sc.weights[k][p])+'%').join(' · ')}</div>
    </div>)}</div>
    <div className="tablewrap"><table><thead><tr><th>Pillar</th><th>Score</th><th></th><th>What drives it</th></tr></thead>
      <tbody>{ORDER.map(k=>{const p=sc.pillars[k];return <React.Fragment key={k}>
        <tr><td><button type="button" className="triple-more" aria-expanded={open===k} onClick={()=>setOpen(open===k?null:k)}>{p.name} {open===k?'▾':'▸'}</button></td>
          <td className={tone(p.score)}>{p.score??'—'} <span className="small muted">{p.label}</span></td><td><Bar score={p.score}/></td>
          <td className="small muted">{p.drivers.filter(d=>d.points!=null).map(d=>d.name+' '+fmt(d.value)).slice(0,2).join(' · ')}</td></tr>
        {open===k&&p.drivers.map(d=><tr key={d.name} className="small"><td style={{paddingLeft:24}}>{d.name}</td><td>{fmt(d.value)}</td><td><Bar score={d.points}/></td>
          <td className="muted">{d.points==null?'not measured':d.points+' of 100 points'}</td></tr>)}
      </React.Fragment>;})}</tbody></table></div>
    <h3>What well-known investors' rules say</h3>
    <div className="sc-personas">{sc.personas.map(p=><details key={p.name} className="help-term">
      <summary>{p.name} — {VERDICT[p.verdict]?<span className={'fa-rating '+VERDICT[p.verdict]}>{p.verdict}</span>:p.verdict} <span className="small muted">({p.passed} of {p.of} checks)</span></summary>
      <p className="small muted">{p.style}</p>
      <ul>{p.checks.map(c=><li key={c.check}>{c.passed==null?'○':c.passed?'✔':'✘'} {c.check} <span className="muted">({fmt(c.value)})</span></li>)}</ul>
    </details>)}</div>
    <p className="small muted">Our own scorecard: five pillars on fixed, written thresholds, and each investor's publicly documented criteria applied to the same numbers.
      Written on 16 December 2026 and not back-tested (past statements as known at the time are not available for the whole market). Not personal advice.</p>
  </section>;
}

export default function ScorecardShortlist({style,onOpen}){
  const [d,setD]=useState(null),[err,setErr]=useState('');
  useEffect(()=>{let alive=true,id;
    const load=async()=>{try{const r=await fetch('/api/v1/fundamentals/shortlist/'+style,{cache:'no-store'});const j=await r.json();if(!alive)return;
      if(!r.ok)throw Error(j.error||'Unavailable');setD(j);setErr('');if(j.reading)id=setTimeout(load,30000);}catch(x){if(alive)setErr(x.message);}};
    load();return()=>{alive=false;clearTimeout(id);};},[style]);
  const rows=d?.rows||[];
  return <section className="section" aria-label={'Scorecard shortlist '+style}>
    <h3>Scorecard shortlist · fundamentals, valuation, technicals and investor views</h3>
    <p className="small muted">{style==='positional'
      ?'The top shares of the lists that held up in testing (trend template leaders and multi-year breakouts), in their tested order (RS rating).'
      :'Imported QGLP picks first, then multi-year breakouts, trend template leaders and accumulation, in their tested order (RS rating).'}
      {' '}Each gets a score out of 100 ({style==='positional'?'technicals 35%, growth 25%, quality 15%, ownership 15%, valuation 10%':'quality 30%, growth 30%, valuation 20%, ownership 10%, technicals 10%'}) and the views of seven investors.
      Company pages are read one every 20 seconds and kept for a week. Click a share for the full report.</p>
    {err&&<p className="notice warning">{err}</p>}
    {d?.note&&<p className="notice warning">{d.note}</p>}
    {d?.reading&&<p className="small muted">Reading company pages… {d.waiting} to go (about {Math.ceil(d.waiting/3)} minute{d.waiting>3?'s':''}).</p>}
    {!rows.length&&d&&<p className="empty">No shares on the tested lists yet.</p>}
    {rows.length>0&&<div className="tablewrap"><table><thead><tr><th>Share</th><th>RS</th><th>Score</th>{ORDER.map(k=><th key={k}>{SHORT[k]}</th>)}<th>Investors whose rules fit</th><th>Rating</th><th>Fair value gap</th></tr></thead>
      <tbody>{rows.map(r=><tr key={r.symbol}>
        <td><button type="button" className="triple-more" onClick={()=>onOpen&&onOpen(r.symbol)} title="Open the full Fundamental Analysis report">{r.symbol}</button>
          <div className="small muted">{(r.lists||[]).join(', ')}</div></td>
        <td>{fmt(r.rs)}</td>
        {r.error?<td colSpan={8} className="small muted">Not read: {r.error}</td>:!r.overall?<td colSpan={8} className="small muted">waiting for the company page…</td>:<>
          <td className={tone(r.overall[style])}><b>{r.overall[style]??'—'}</b></td>
          {ORDER.map(k=><td key={k} className={tone(r.pillars[k])}>{r.pillars[k]??'—'}</td>)}
          <td className="small">{r.fits?.length?r.fits.join(', '):<span className="muted">none fully</span>}</td>
          <td><span className={'fa-rating '+r.rating}>{r.rating}</span></td>
          <td>{r.upside==null?'—':(r.upside>0?'+':'')+r.upside+'%'}</td></>}
      </tr>)}</tbody></table></div>}
    <p className="small muted">Second opinion only: the list order stays the tested one, and the scorecard is not back-tested. Each day's scores are saved so they can be checked against later prices.</p>
  </section>;
}
