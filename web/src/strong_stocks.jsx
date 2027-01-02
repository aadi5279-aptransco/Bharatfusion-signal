import React,{useEffect,useState} from 'react';
import {Few,Tested} from './compact.jsx';

const ROOT='/api/v1/market-insights/strong/';
const TITLES={intraday:'Strongest momentum now · buy and sell',swing:'Strong stocks for swing trades',positional:'Strong stocks for positional trades',multibagger:'Best 3 to 5-year growth companies'};
const TAB={swing:'Swing Trades',positional:'Positional',multibagger:'Multibagger'};
const ok=Number.isFinite;
const num=(v,d=2)=>ok(v)?v.toLocaleString('en-IN',{maximumFractionDigits:d}):'—';
const money=v=>ok(v)?'₹'+num(v):'—';
const pct=(v,d=1)=>ok(v)?`${num(v,d)}%`:'—';
const signed=(v,d=2)=>ok(v)?(v>0?'+':'')+v.toFixed(d)+'%':'—';
const tone=v=>!ok(v)||v===0?'':v>0?'positive-text':'negative-text';
const when=s=>s?new Date(s).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'numeric',minute:'2-digit'}):'—';
const crore=v=>ok(v)?'₹'+num(v,0)+' cr':'—';
// The test result in one line; the full record is behind Details.
const SHORT={intraday:'lost a little after costs in the last year. Watch only.',swing:'did no better than the average share. Watch only.',positional:'about the same as the average share. Watch only.',multibagger:'past figures could not tell the next 3 to 5 years. A list to research, not a forecast.'};
const WORD={STRONG:['strong-yes','Strong business'],MIXED:['strong-mid','Mixed'],WEAK:['strong-no','Weak'],UNKNOWN:['muted','Not read yet']};

export const open=(tab,symbol)=>window.dispatchEvent(new CustomEvent('open-tab',{detail:{tab,symbol}}));

function Verdict({f}){
  const [cls,word]=WORD[f.verdict]||WORD.UNKNOWN;
  return <><b className={cls}>{word}</b>{f.of?<div className="small muted">{f.met} of {f.of} checks</div>:null}</>;
}

// Capital and risk stay in this browser; they only turn the stop distance into a number of shares.
function useSize(){
  const [size,setSize]=useState(()=>{try{return JSON.parse(localStorage.getItem('strong-size'))||{};}catch{return {};}});
  const put=(k,v)=>{const next={...size,[k]:v};setSize(next);try{localStorage.setItem('strong-size',JSON.stringify(next));}catch{/* private window */}};
  const capital=Number(size.capital)||0,risk=Number(size.risk)||1;
  const shares=(entry,stop)=>{const gap=Math.abs(entry-stop);if(!capital||!ok(gap)||gap<=0)return null;
    return Math.max(0,Math.floor(Math.min(capital*risk/100/gap,capital*.07/entry)));};
  return [size,put,shares];
}

function Size({size,put}){
  return <div className="strong-size"><label>Your capital ₹ <input type="number" min="0" step="10000" value={size.capital||''} placeholder="500000" onChange={v=>put('capital',v.target.value)}/></label>
    <label>Risk a trade % <input type="number" min="0.1" max="5" step="0.1" value={size.risk||''} placeholder="1" onChange={v=>put('risk',v.target.value)}/></label>
    <span className="small muted">Gives the number of shares on each card, at most 7% of the capital in one share.</span></div>;
}

function Checks({f}){
  if(!f.checks?.length)return <p className="small muted">The company page has not been read yet. It is read in the background, one every 20 seconds.</p>;
  return <><ul className="strong-checks">{f.checks.map(c=><li key={c.check} className={c.ok===true?'yes':c.ok===false?'no':'open'}>
      <span aria-hidden="true">{c.ok===true?'✓':c.ok===false?'✗':'?'}</span> {c.check}{c.text?<span className="muted"> · {c.text}</span>:ok(c.value)?<span className="muted"> · {num(c.value)}</span>:c.ok===null?<span className="muted"> · not published</span>:null}</li>)}</ul>
    <p className="small muted">Year to {f.year||'—'}, latest quarter {f.quarter||'—'} · P/E {num(f.pe,1)} · market cap {crore(f.mcap)} · promoters {pct(f.promoters)} · page read {f.read||'—'}</p></>;
}

function Links({symbol}){
  return <p className="small"><button type="button" className="link-button" onClick={()=>open('Fundamental Analysis',symbol)}>Full fundamental report</button> · <button type="button" className="link-button" onClick={()=>open('Technical Analysis',symbol)}>Technical analysis</button></p>;
}

// One card a share: name and score, the figures that decide, why it is here, and the checks behind a button.
function Card({x,side,score,note,items,why,children}){
  const [show,setShow]=useState(false);
  return <article className={'strong-card'+(side?' '+side.toLowerCase():'')} aria-label={x.symbol}>
    <header><div><b className="strong-name">{x.symbol}</b>{side&&<b className={side==='BUY'?'positive-text':'negative-text'}> {side}</b>}
        <div className="small muted">{[x.facts?.sector||x.facts?.name,x.fno?'F&O':null].filter(Boolean).join(' · ')}</div></div>
      {ok(score)&&<div className="strong-score"><b>{score}</b><div className="small muted">{note}</div></div>}</header>
    <dl>{items.filter(Boolean).map(([k,v,sub,cls])=><div key={k}><dt>{k}</dt><dd className={cls||''}>{v}{sub?<div className="small muted">{sub}</div>:null}</dd></div>)}</dl>
    <p className="small">{why}</p>
    <button type="button" className="strong-more" aria-expanded={show} aria-label={(show?'Hide':'Show')+' the checks of '+x.symbol} onClick={()=>setShow(!show)}>{show?'Hide checks':'Show checks'}</button>
    {show&&<div className="strong-detail">{children}<Checks f={x.facts||{}}/><Links symbol={x.symbol}/></div>}
  </article>;
}

const lists=x=>x.lists?.length?<p className="small muted">Also on: {x.lists.join(', ')}</p>:null;

function Trades({rows,shares}){
  return <Few rows={rows} first={4}>{few=><div className="strong-cards">{few.map(x=>{const f=x.facts,n=ok(x.entry)?shares(x.entry,x.stop):null;
    return <Card key={x.symbol} x={x} score={x.score} note={`trend ${x.technical} · business ${x.fundamental}`} why={x.why.slice(0,3).join(' · ')} items={[
      ['Buy between',ok(x.entry)?`${money(x.entry)} – ${money(x.entry_high)}`:'—'],['Stop',money(x.stop),ok(x.risk_pct)?x.risk_pct+'% below':'','negative-text'],...[1,2,3].map(k=>['Target '+k,money(x['target'+k]),k+'× the risk','positive-text']),n==null?null:['Shares',num(n,0),'for your risk'],['Close',money(x.close),signed(x.change),tone(x.change)],
      ['Business',<Verdict key="v" f={f}/>]]}>
      <p className="small">{x.why.join(' · ')}</p>{lists(x)}</Card>;})}</div>}</Few>;
}

function Growth({rows}){
  return <Few rows={rows} first={6}>{few=><div className="strong-cards">{few.map(x=>{const f=x.facts;
    return <Card key={x.symbol} x={x} score={x.score} note={`business ${x.fundamental} · trend ${x.technical}`} why={x.why.slice(0,3).join(' · ')} items={[
      [f.financial?'Return on equity':'ROCE, 3 years',pct(f.financial?f.roe5:f.roce3)],['Sales growth',signed(f.sales3,0),'a year, 3 years'],['Profit growth',signed(f.profit3,0),'a year, 3 years'],
      f.financial?null:['Debt ÷ equity',num(f.de)],['P/E · PEG',`${num(f.pe,1)} · ${num(f.peg)}`],['Close',money(x.close),signed(x.change),tone(x.change)]]}>
      <p className="small">{x.why.join(' · ')}</p><p className="small muted">Over 5 years: sales {signed(f.sales5,0)} and profit {signed(f.profit5,0)} a year{f.financial?'':`, cash ÷ profit ${num(f.cash)}`}</p>{lists(x)}</Card>;})}</div>}</Few>;
}

function Momentum({rows,side,live}){
  if(!rows.length)return <p className="strong-none">{live?`No share meets every ${side==='BUY'?'buy':'sell'} check right now.`:`No ${side==='BUY'?'buy':'sell'} pick yet.`}</p>;
  return <div className="strong-cards">{rows.map(x=><Card key={x.symbol} x={x} side={side} why={`${signed(x.change)} today, ${signed(x.vs_market)} against the market · ${ok(x.rvol)?x.rvol.toFixed(1)+' times its usual volume':''} · ${side==='BUY'?'above':'below'} VWAP ${money(x.vwap)} · RS rating ${num(x.rs,0)}${x.lists?.length?' · also on '+x.lists.join(', '):''}`} items={[
      live?['Price',money(x.price)]:['Listed at',money(x.entry),when(x.at)],
      ['Stop',money(x.stop),ok(x.risk_pct)?x.risk_pct+'% away':'','negative-text'],...[1,2,3].map(k=>['Target '+k,money(x['target'+k]),k+'× the risk','positive-text']),live?null:['Now',money(x.last),{OPEN:'open',STOPPED:'stopped',CLOSED:'closed at 15:15'}[x.state]],live?null:['Result',signed(x.net),'after costs',tone(x.net)],
      ['Business',<Verdict key="v" f={x.facts||{verdict:'UNKNOWN'}}/>]]}><p className="small">{x.circuit_text}</p><p className="small muted">The tested exit is the stop or 15:15; the targets are for taking part of the profit.</p></Card>)}</div>;
}

function Record({r}){
  if(!r?.n)return null;
  return <details className="strong-record"><summary>Live record since {r.since}: {r.n} picks, {signed(r.mean)} on average against {signed(r.market)} for the average share · {r.beat}% did better</summary>
    <div className="tablewrap"><table><thead><tr><th>Share</th><th>Listed</th><th>Sessions</th><th>Change</th><th>Average share</th></tr></thead><tbody>{r.rows.map(x=><tr key={x.symbol+x.day}><td><b>{x.symbol}</b></td><td>{x.day}</td><td>{x.sessions}</td><td className={tone(x.change)}>{signed(x.change)}</td><td>{signed(x.market)}</td></tr>)}</tbody></table></div></details>;
}

export default function StrongStocks({tab}){
  const [data,setData]=useState(null),[error,setError]=useState('');
  const [size,put,shares]=useSize();
  useEffect(()=>{let alive=true;
    const load=()=>fetch(ROOT+tab).then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.error||'The list could not be read');return d;})
      .then(d=>{if(alive){setData(d);setError('');}}).catch(x=>alive&&setError(x.message));
    load();const id=setInterval(load,tab==='intraday'?30000:120000);return()=>{alive=false;clearInterval(id);};},[tab]);
  if(!data)return <section className="section strong" aria-label={TITLES[tab]}><h3>{TITLES[tab]}</h3><p className="muted">{error||'Loading…'}</p></section>;
  const t=data.tested||{};
  return <section className="section strong" aria-label={TITLES[tab]}>
    <h3>{TITLES[tab]} <span className={'badge '+(t.watch?'warning':'positive')}>{t.watch?'watch only':'passed its test'}</span></h3>
    <Tested line={t.watch?SHORT[tab]:'made money after costs in both test periods.'}><p>{t.rule}</p><p>{t.result}</p></Tested>
    {error&&<p className="notice warning">{error}</p>}
    {data.note&&<p className="notice">{data.note}</p>}
    {tab==='intraday'?<>
      <p role="status" className="small muted">{data.status==='LIVE'?`Live · ${when(data.checked)}`:'Starts at 09:30 on trading days'} · picks at {data.checks?.join(', ')}, followed to 15:15</p>
      {data.picks?.length?<><h4>{data.day===data.today?"Today's picks":'Picks of '+data.day}</h4>{['BUY','SELL'].map(s=><Momentum key={s} side={s} rows={data.picks.filter(x=>x.side===s)}/>)}</>:null}
      {data.status==='LIVE'?<><h4>Moving with force right now</h4>{['BUY','SELL'].map(s=><Momentum key={s} side={s} live rows={data.now[s]}/>)}</>:null}
    </>:<>
      {data.asof&&<p role="status" className="small muted">Prices to {data.asof} · best {data.rows.length} of {data.met} that meet every check{data.waiting?` · ${data.waiting} companies still to be read`:''}{data.reading_note?' · '+data.reading_note:''}</p>}
      {data.market&&!data.market.up&&<p className="notice warning small">Weak market: only {data.market.breadth50}% of shares are above their 50-day average. These lists did worse at such times: smaller size, or wait.</p>}
      {tab!=='multibagger'&&data.rows.length?<Size size={size} put={put}/>:null}
      {data.rows.length?tab==='multibagger'?<Growth rows={data.rows}/>:<Trades rows={data.rows} shares={shares}/>:data.asof?<p className="empty">No share meets both the business and the trend checks today.</p>:null}
      {data.other?.length?<p className="small muted">Also meet these checks, shown once on their own tab: {data.other.map(o=>`${o.symbol} (${TAB[o.tab]})`).join(', ')}</p>:null}
      <Record r={data.record}/>
    </>}
  </section>;
}
