import React,{useEffect,useState} from 'react';
import {Scorecard} from './scorecard.jsx';

const ROOT='/api/v1/fundamentals';
const pct=v=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(1)+'%':'—';
const money=v=>Number.isFinite(v)?'₹'+v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const when=s=>s?new Date(s).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',year:'numeric',hour:'numeric',minute:'2-digit'}):'—';
const WORD={BUY:'Buy',SELL:'Sell',HOLD:'Hold'};

async function get(url,options){const r=await fetch(url,{cache:'no-store',...options});const d=await r.json();if(!r.ok)throw Error(d.error||'Request failed');return d;}

const TYPE={actual:'actual (published or traded)',calculated:'calculated from actual figures',estimated:'estimated by the valuation model',
  assumption:'assumption set by the app',rule:'rule of the app'};

// Small numbered links to the figures a sentence uses; hover shows where each comes from, a click goes to its row in
// "Figures and Sources".
function Refs({keys,figs}){
  if(!keys?.length||!figs) return null;
  const shown=keys.map(k=>figs.index[k]).filter(Boolean);
  if(!shown.length) return null;
  return <sup className="fa-refs">{shown.map((f,i)=><React.Fragment key={f.key}>{i>0&&','}<a href={'#fig-'+f.n}
    title={`${f.label}: ${f.value??'—'} ${f.unit||''}\n${f.period}\n${TYPE[f.type]||f.type} · ${f.source}${f.retrieved?' · retrieved '+f.retrieved:''}`}>{f.n}</a></React.Fragment>)}</sup>;
}

function Block({b,figs,appendix}){
  if(b.h) return <h3>{b.h}</h3>;
  if(b.p&&b.quote) return <blockquote className="fa-quote">{b.p} <span className="small muted">— company page, quoted as written</span><Refs keys={b.refs} figs={figs}/></blockquote>;
  if(b.p) return <p>{b.p}<Refs keys={b.refs} figs={figs}/></p>;
  if(b.ul) return <ul>{b.ul.map((x,i)=><li key={i}>{x}<Refs keys={(b.refs_each||[])[i]} figs={figs}/></li>)}</ul>;
  if(b.table) return <div className="tablewrap"><table><thead><tr>{b.table.head.map(h=><th key={h}>{h}</th>)}</tr></thead>
    <tbody>{b.table.rows.map((r,i)=><tr key={i} id={appendix?'fig-'+r[0]:undefined}>{r.map((c,k)=><td key={k}>{c}{k===0&&b.row_refs&&<Refs keys={b.row_refs[i]} figs={figs}/>}</td>)}</tr>)}</tbody></table>
    {(b.sources||[]).length>0&&<p className="small muted fa-sources">{b.sources.map((s,i)=><span key={i}>{i>0&&' · '}<b>{s.columns.join(', ')}</b>: {s.source}; {s.period}; {s.type}{s.retrieved?'; retrieved '+s.retrieved:''}</span>)}</p>}
    </div>;
  return null;
}

function figureIndex(r){
  const index={};
  (r.figures||[]).forEach((f,i)=>{index[f.key]={...f,n:i+1};});
  return {index};
}

function Versions({r,onOpen}){
  const [list,setList]=useState(null),[diff,setDiff]=useState(null),[err,setErr]=useState('');
  useEffect(()=>{get(ROOT+'/'+r.symbol+'/versions').then(setList).catch(x=>setErr(x.message));},[r.symbol,r.version]);
  const vs=list?.versions||[];
  if(err) return <p className="small muted">{err}</p>;
  if(vs.length<2) return <p className="small muted">This is the only saved version of {r.symbol}'s report. Every new report is kept; once there are two, they can be compared here.</p>;
  const compare=async id=>{try{setDiff(await get(`${ROOT}/${r.symbol}/compare?a=${id}&b=${r.version||vs[0].id}`));}catch(x){setErr(x.message);}};
  const fmt=(v,u)=>v===null||v===undefined?'—':typeof v==='number'?v.toLocaleString('en-IN',{maximumFractionDigits:2})+(u&&u!=='₹'?' '+u:''):String(v);
  return <section className="section" aria-label="Report versions">
    <h3>Versions of this report ({vs.length})</h3>
    <div className="tablewrap"><table><thead><tr>{['Made','Price','Rating','Conviction','Quality','Fair value','Gap','Figures',''].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{vs.map(v=><tr key={v.id}><td>{when(v.built)}{v.id===r.version?' (shown)':''}</td><td>{money(v.price)}</td><td><span className={'fa-rating '+v.rating}>{WORD[v.rating]}</span></td><td>{v.conviction||'—'}</td>
        <td>{v.quality??'—'}</td><td>{money(v.intrinsic)}</td><td>{pct(v.upside)}</td><td>{v.figures}</td>
        <td>{v.id!==r.version&&<><button type="button" className="triple-more" onClick={()=>onOpen(v.id)}>Open</button> <button type="button" className="triple-more" onClick={()=>compare(v.id)}>What changed since</button></>}</td></tr>)}</tbody></table></div>
    {diff&&<>
      <p className="small">From {when(diff.a.built)} to {when(diff.b.built)}: {diff.headline.length} headline change(s), {diff.figures.length} figure(s) changed.</p>
      {diff.headline.length>0&&<ul>{diff.headline.map(h=><li key={h.key}>{h.label}: {fmt(h.before)} → {fmt(h.after)}</li>)}</ul>}
      {diff.figures.length>0&&<div className="tablewrap"><table><thead><tr>{['Figure','Before','After','Change','Type','Period now'].map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody>{diff.figures.map(f=><tr key={f.key}><td>{f.label}</td><td>{fmt(f.before,f.unit)}</td><td>{fmt(f.after,f.unit)}</td><td>{f.change===null?'—':(f.change>0?'+':'')+f.change}</td><td>{f.type}</td><td>{f.period_after}</td></tr>)}</tbody></table></div>}
      <p className="small muted">{diff.note}</p></>}
  </section>;
}

function Markdown({text}){
  // Headings, bullets and paragraphs only; the text is shown as text, never as HTML.
  const lines=(text||'').split('\n');
  return <div className="fa-report">{lines.map((l,i)=>{
    const t=l.trim();
    if(!t) return null;
    if(t.startsWith('### ')) return <h3 key={i}>{t.slice(4)}</h3>;
    if(t.startsWith('## ')) return <h2 key={i}>{t.slice(3)}</h2>;
    if(t.startsWith('# ')) return <h2 key={i}>{t.slice(2)}</h2>;
    if(/^[-*•] /.test(t)) return <p key={i} style={{margin:'3px 0 3px 18px'}}>• {t.slice(2).replace(/\*\*/g,'')}</p>;
    if(/^ {2,}[-*o] /.test(l)) return <p key={i} style={{margin:'2px 0 2px 36px'}}>◦ {t.slice(2).replace(/\*\*/g,'')}</p>;
    return <p key={i}>{t.replace(/\*\*/g,'')}</p>;})}</div>;
}

// The combined technical + fundamental assessment (insights/combined.py): the investment decision and the trading
// signals are two separate outputs.
export function Combined({symbol,data}){
  const [own,setD]=useState(null),[busy,setBusy]=useState(false),[err,setErr]=useState('');
  const d=own||data||null;
  useEffect(()=>{setD(null);setErr('');},[symbol]);
  const load=async()=>{setBusy(true);setErr('');try{setD(await get('/api/v1/combined/'+encodeURIComponent(symbol)));}catch(x){setErr(x.message);}finally{setBusy(false);}};
  const inv=d?.investment;
  return <section className="section fa-combined" aria-label="Combined technical and fundamental assessment">
    <h3>Combined assessment · technical + fundamental</h3>
    {!d&&<p className="small muted">Adds the Technical Analysis of {symbol} (10 to 40 seconds the first time) to this report: an investment decision for a
      long-term holding, and the trading signals kept apart from it.</p>}
    {!d&&<button type="button" className="theme-btn" disabled={busy} onClick={load}>{busy?'Combining…':'Combine with the technical analysis'}</button>}
    {err&&<p className="notice warning" role="alert">{err}</p>}
    {d&&<>
      <div className="fa-combined-grid">
        <div className="tablewrap"><table><tbody>{d.summary.map(x=><tr key={x.label}><th scope="row">{x.label}</th><td>{x.value}</td></tr>)}</tbody></table></div>
        <div className={'fa-decision '+(inv.decision||'').replace(/\s.*/,'')}>
          <div className="kicker">INVESTMENT DECISION · {inv.horizon}</div>
          <div className="tile-value">{inv.decision}{inv.conviction&&<span className="fa-conviction"> {inv.conviction} conviction</span>}</div>
          <p className="small"><b>Rule:</b> {inv.rule}</p>
          <ul className="small">{(inv.why||[]).map((w,i)=><li key={i}>{w}</li>)}</ul>
          {inv.entry_zone&&<p className="small">Entry zone {money(inv.entry_zone[0])}–{money(inv.entry_zone[1])} ({inv.entry_source}) · stop {money(inv.stop_loss)}</p>}
        </div>
      </div>
      <h4>Trading signals · separate from the investment decision</h4>
      <div className="tablewrap"><table><thead><tr>{['Style','Signal','Entry','Stop','Targets','Note','Back-test'].map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody>{d.trading.map(t=><tr key={t.style}><td>{t.horizon}</td><td><b>{t.signal}</b>{t.why?<div className="small muted">{t.why}</div>:null}</td>
          <td>{money(t.entry)}</td><td>{money(t.stop)}</td><td>{(t.targets||[]).map(money).join(' · ')||'—'}</td><td className="small">{t.note||'—'}</td>
          <td className="small muted">{t.tested||'—'}</td></tr>)}</tbody></table></div>
      {d.technical?.available===false&&<p className="small muted">Technical side: {d.technical.reason}</p>}
      {d.technical?.stale&&<p className="notice warning">{d.technical.stale}</p>}
      <details className="small"><summary>How the two are combined (written rules)</summary><ul>{d.rules.map((x,i)=><li key={i}>{x}</li>)}</ul></details>
      <p className="small muted">{d.tested} {d.note} Made {when(d.built)} · <button type="button" className="triple-more" disabled={busy} onClick={load}>{busy?'Combining…':'Make again'}</button></p>
    </>}
  </section>;
}

export function Report({r,onAi,aiBusy,onOpen,noCombined}){
  const ai=r.ai, st=r.ai_state||{};
  const figs=figureIndex(r);
  return <article className="fa-report" aria-label={'Fundamental Analysis of '+r.name}>
    <h2>Fundamental Analysis of {r.name} <span className="small muted">(NSE: {r.symbol})</span></h2>
    <p className="small muted">Report of {r.asof} · price {money(r.price)} · statements: <a href={r.source} target="_blank" rel="noreferrer">public company page</a> · prices: Dhan daily candles · made {when(r.built)}</p>
    <div className="tile-grid">
      <div className="tile"><div className="kicker">COMPANY</div><div className="tile-value"><span className={'fa-rating '+r.rating}>{WORD[r.rating]}</span>
        {r.conviction&&<span className={'fa-conviction '+r.conviction.level} title={r.conviction.note}> {r.conviction.level} conviction · {r.conviction.score}/100</span>}</div><div className="small muted">{r.rating_why}</div></div>
      <div className="tile"><div className="kicker">INDUSTRY TREND</div><div className="tile-value"><span className={'fa-rating '+r.industry_rating}>{WORD[r.industry_rating]}</span></div><div className="small muted">{(r.industry_why||[]).join('; ')}</div></div>
      <div className="tile"><div className="kicker">FAIR VALUE</div><div className="tile-value">{money(r.valuation?.intrinsic)}</div><div className="small muted">{pct(r.valuation?.upside)} from the price · quality {r.quality??'—'}/100
        {r.scenarios?.cases&&<><br/>bear {money(r.scenarios.cases.bear?.intrinsic)} · bull {money(r.scenarios.cases.bull?.intrinsic)} · weighted {money(r.scenarios.weighted)}</>}</div></div>
      <div className="tile"><div className="kicker">NEXT YEAR (MODEL)</div><div className="tile-value">{pct(r.expected_return)}</div><div className="small muted">growth + dividend + a third of the gap to fair value</div></div>
    </div>
    {!noCombined&&<Combined symbol={r.symbol}/>}
    <Scorecard sc={r.scorecard}/>
    {(r.figures||[]).length>0&&<p className="small muted">Every figure has a small number: hover it for its source, period and type, or click it for its row in "Figures and Sources" at the end.</p>}
    {(r.sections||[]).map(s=><section key={s.title} className="section"><h2>{s.title}</h2>{s.blocks.map((b,i)=><Block key={i} b={b} figs={figs} appendix={s.title==='Figures and Sources'}/>)}</section>)}
    <Versions r={r} onOpen={onOpen}/>
    {(r.notes||[]).length>0&&<p className="small muted">Notes: {r.notes.join(' ')}</p>}
    <section className="section" aria-label="AI analyst write-up">
      <h2>AI analyst write-up (economy, sector, management, analyst ratings)</h2>
      <p className="small muted">Optional. Claude searches the web for current economic data, policy, sector and company news and analyst ratings, writes the full report in
        this format and keeps every figure and rating above. It uses your own Anthropic Console account (sign in once with <code>ant auth login</code>, or put
        ANTHROPIC_API_KEY in .env) and is billed there: usually well under one US dollar a report; the actual cost is shown after each run.</p>
      <button type="button" className="refresh-btn" onClick={onAi} disabled={aiBusy||st.state==='RUNNING'}>{st.state==='RUNNING'?'Writing… (1–3 minutes)':ai?'Write it again':'Write the AI analyst report'}</button>
      {st.state==='FAILED'&&<p className="notice warning" role="alert">{st.error}</p>}
      {ai&&<>
        <p className="small muted">Written {when(ai.written)} for the report of {ai.day} · {ai.usage?.searches??0} web searches · cost about US${ai.cost_usd}{ai.truncated?' · cut short at the length limit':''}</p>
        <Markdown text={ai.text}/>
        {ai.sources?.length>0&&<><h3>Sources</h3><ol>{ai.sources.map(s=><li key={s.url}><a href={s.url} target="_blank" rel="noreferrer">{s.title}</a></li>)}</ol></>}
      </>}
    </section>
    <p className="small muted">Research from published figures and stated rules, not personal advice. The ratings are rules written on 16 December 2026 and not back-tested
      (past statements as they were known at the time are not available); every report is saved with its date, price and rating so it can be checked later.</p>
  </article>;
}

export default function FundamentalAnalysis(){
  const [symbol,setSymbol]=useState(''),[r,setR]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[saved,setSaved]=useState(null);
  const [a,setA]=useState({growth:'',terminal:'',discount:''}),[aiBusy,setAiBusy]=useState(false);
  const list=()=>get(ROOT).then(setSaved).catch(()=>{});
  useEffect(()=>{list();const s=sessionStorage.getItem('fa-symbol');if(s){sessionStorage.removeItem('fa-symbol');setSymbol(s);make(s,false,false);}},[]);
  useEffect(()=>{if(r?.ai_state?.state!=='RUNNING')return;const id=setInterval(()=>get(ROOT+'/'+r.symbol).then(setR).catch(()=>{}),5000);return()=>clearInterval(id);},[r?.ai_state?.state,r?.symbol]);
  const make=async(sym,refresh=false,make=true)=>{
    const s=(sym||symbol).trim().toUpperCase();if(!s)return;setBusy(true);setError('');
    const q=new URLSearchParams();if(make)q.set('make','1');if(refresh)q.set('refresh','1');
    for(const [k,v] of Object.entries(a))if(v!=='')q.set(k,v);
    try{setR(await get(ROOT+'/'+encodeURIComponent(s)+'?'+q));list();}catch(x){setError(x.message);}finally{setBusy(false);}};
  const onAi=async()=>{setAiBusy(true);try{await get(ROOT+'/'+r.symbol+'/ai',{method:'POST'});setR(await get(ROOT+'/'+r.symbol));}catch(x){setError(x.message);}finally{setAiBusy(false);}};
  return <section className="section" aria-label="Fundamental Analysis">
    <h3>Fundamental Analysis · buy-side report for any NSE company</h3>
    <p className="small muted">Enter an NSE symbol. The app reads the company's published statements (10+ years of profit and loss, balance sheet, cash flow, ratios,
      quarterly results, shareholding and listed peers) and Dhan prices, then works out returns against the industry and the NIFTY 50, a quality score
      (ROCE, ROE, growth, debt, cash conversion, Piotroski), fair value by a two-stage free-cash-flow DCF at a CAPM cost of capital (justified price-to-book for banks),
      PEG and peer P/E, a reverse DCF, the risks, and a Buy / Hold / Sell rating with the reasons.</p>
    <form className="fa-form" onSubmit={ev=>{ev.preventDefault();make();}}>
      <label>NSE symbol<input value={symbol} onChange={ev=>setSymbol(ev.target.value)} placeholder="e.g. TCS" maxLength={20} required aria-label="NSE symbol"/></label>
      <label>Growth, 5 years % (auto)<input type="number" step="0.5" min="-20" max="40" value={a.growth} onChange={ev=>setA({...a,growth:ev.target.value})} placeholder="auto"/></label>
      <label>Terminal growth % (5)<input type="number" step="0.5" min="0" max="8" value={a.terminal} onChange={ev=>setA({...a,terminal:ev.target.value})} placeholder="5"/></label>
      <label>Discount rate % (auto)<input type="number" step="0.5" min="6" max="25" value={a.discount} onChange={ev=>setA({...a,discount:ev.target.value})} placeholder="auto"/></label>
      <button type="submit" className="refresh-btn" disabled={busy}>{busy?'Analysing… (about 10 seconds)':'Analyse'}</button>
      {r&&<button type="button" className="theme-btn" disabled={busy} onClick={()=>make(r.symbol,true)}>Refresh statements</button>}
      {r&&<button type="button" className="theme-btn" onClick={()=>window.print()}>Print / save as PDF</button>}
      {r&&<button type="button" className="theme-btn" onClick={()=>window.dispatchEvent(new CustomEvent('open-tab',{detail:{tab:'Technical Analysis',symbol:r.symbol}}))}>Technical analysis of {r.symbol} →</button>}
      {r&&<button type="button" className="theme-btn" onClick={()=>window.dispatchEvent(new CustomEvent('open-tab',{detail:{tab:'Institutional Research',symbol:r.symbol}}))}>Institutional research of {r.symbol} →</button>}
    </form>
    {error&&<p className="notice warning" role="alert">{error}</p>}
    {r&&<Report r={r} onAi={onAi} aiBusy={aiBusy} onOpen={async id=>{try{setR(await get(`${ROOT}/${r.symbol}/versions/${id}`));}catch(x){setError(x.message);}}}/>}
    {saved?.rows?.length>0&&<section className="section" aria-label="Saved reports">
      <h3>Saved reports · rating against what the price did</h3>
      <div className="tablewrap"><table><thead><tr>{['Company','Report date','Price then','Rating','Conviction','Industry','Quality','Fair value','Model return','Price since'].map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody>{saved.rows.map((x,i)=><tr key={i}><td><button type="button" className="triple-more" onClick={()=>{setSymbol(x.symbol);make(x.symbol,false,false);}}>{x.name||x.symbol}</button></td>
          <td>{x.day}</td><td>{money(x.price)}</td><td><span className={'fa-rating '+x.rating}>{WORD[x.rating]}</span></td><td>{x.conviction||'—'}</td><td>{WORD[x.industry]}</td><td>{x.quality??'—'}</td>
          <td>{money(x.intrinsic)}</td><td>{pct(x.expected)}</td><td className={x.since>0?'positive-text':x.since<0?'negative-text':''}>{pct(x.since)}{x.close?' (₹'+x.close.toLocaleString('en-IN')+')':''}</td></tr>)}</tbody></table></div>
      <p className="small muted">"Price since" uses the evening price table{saved.asof?' of '+saved.asof:''}.</p>
    </section>}
  </section>;
}
