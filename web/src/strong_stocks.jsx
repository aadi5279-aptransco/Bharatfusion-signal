import React,{useEffect,useState} from 'react';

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
const WORD={STRONG:['strong-yes','Strong business'],MIXED:['strong-mid','Mixed'],WEAK:['strong-no','Weak'],UNKNOWN:['muted','Not read yet']};

export const open=(tab,symbol)=>window.dispatchEvent(new CustomEvent('open-tab',{detail:{tab,symbol}}));

function Verdict({f}){
  const [cls,word]=WORD[f.verdict]||WORD.UNKNOWN;
  return <><b className={cls}>{word}</b>{f.of?<span className="small muted"> {f.met} of {f.of} checks</span>:null}</>;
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
    <span className="small muted">Shares = money at risk ÷ (entry − stop), never more than 7% of the capital in one share. Kept in this browser only.</span></div>;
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
  return <div className="strong-cards">{rows.map(x=>{const f=x.facts,n=ok(x.entry)?shares(x.entry,x.stop):null;
    return <Card key={x.symbol} x={x} score={x.score} note={`trend ${x.technical} · business ${x.fundamental}`} why={x.why.slice(0,3).join(' · ')} items={[
      ['Close',money(x.close),signed(x.change),tone(x.change)],['Buy between',ok(x.entry)?`${money(x.entry)} – ${money(x.entry_high)}`:'—'],
      ['Stop',money(x.stop),ok(x.risk_pct)?x.risk_pct+'% below':''],...[1,2,3].map(k=>['Target '+k,money(x['target'+k]),k+'× the risk','positive-text']),n==null?null:['Shares',num(n,0),'for your risk'],
      ['Business',<Verdict key="v" f={f}/>],[f.financial?'Return on equity':'ROCE, 3 years',pct(f.financial?f.roe5:f.roce3)],['Profit growth',signed(f.profit3,0),'a year, 3 years']]}>
      <p className="small">{x.why.join(' · ')}</p>{lists(x)}</Card>;})}</div>;
}

function Growth({rows}){
  return <div className="strong-cards">{rows.map(x=>{const f=x.facts;
    return <Card key={x.symbol} x={x} score={x.score} note={`business ${x.fundamental} · trend ${x.technical}`} why={x.why.slice(0,3).join(' · ')} items={[
      [f.financial?'Return on equity':'ROCE, 3 years',pct(f.financial?f.roe5:f.roce3)],['Sales growth',signed(f.sales3,0),'a year, 3 years'],['Profit growth',signed(f.profit3,0),'a year, 3 years'],
      ['Sales, 5 years',signed(f.sales5,0),'a year'],['Profit, 5 years',signed(f.profit5,0),'a year'],
      f.financial?null:['Debt ÷ equity',num(f.de)],f.financial?null:['Cash ÷ profit',num(f.cash),'5 years'],['P/E · PEG',`${num(f.pe,1)} · ${num(f.peg)}`],['Market cap',crore(f.mcap)],['Close',money(x.close),signed(x.change),tone(x.change)]]}>
      <p className="small">{x.why.join(' · ')}</p>{lists(x)}</Card>;})}</div>;
}

function Momentum({rows,side,live}){
  if(!rows.length)return <p className="strong-none">{live?`No share meets every ${side==='BUY'?'buy':'sell'} check right now.`:`No ${side==='BUY'?'buy':'sell'} pick yet.`}</p>;
  return <div className="strong-cards">{rows.map(x=><Card key={x.symbol} x={x} side={side} why={`${ok(x.rvol)?x.rvol.toFixed(1)+' times its usual volume':''} · ${side==='BUY'?'above':'below'} VWAP ${money(x.vwap)} · RS rating ${num(x.rs,0)}${x.lists?.length?' · also on '+x.lists.join(', '):''}`} items={[
      live?['Price',money(x.price)]:['Listed at',money(x.entry),when(x.at)],['Day',signed(x.change),null,tone(x.change)],['Against the market',signed(x.vs_market),null,tone(x.vs_market)],
      ['Stop',money(x.stop),ok(x.risk_pct)?x.risk_pct+'% away':'','negative-text'],...[1,2,3].map(k=>['Target '+k,money(x['target'+k]),k+'× the risk','positive-text']),live?null:['Now',money(x.last),{OPEN:'open',STOPPED:'stopped',CLOSED:'closed at 15:15'}[x.state]],live?null:['Result',signed(x.net),'after costs',tone(x.net)],
      ['Business',<Verdict key="v" f={x.facts||{verdict:'UNKNOWN'}}/>]]}><p className="small">{x.circuit_text}</p><p className="small muted">The tested exit is the stop or 15:15; the targets are for taking part of the profit.</p></Card>)}</div>;
}

function Record({r,hold}){
  if(!r?.n)return <p className="small muted">Live record: it starts with the first list. Each pick is followed for up to {hold} sessions.</p>;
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
    <p className="small muted">{t.rule}</p>
    <p className={'small'+(t.watch?' notice warning':'')}>{t.result}</p>
    {error&&<p className="notice warning">{error}</p>}
    {data.note&&<p className="notice">{data.note}</p>}
    {tab==='intraday'?<>
      <p role="status" className="small">{data.status==='LIVE'?`Live · ${when(data.checked)}`:'Waiting for the next quote round (from 09:30 on trading days, every 2 minutes)'} · the list is taken at {data.checks?.join(', ')} and followed to 15:15</p>
      {data.picks?.length?<><h4>{data.day===data.today?"Today's picks":'Picks of '+data.day}</h4>{['BUY','SELL'].map(s=><Momentum key={s} side={s} rows={data.picks.filter(x=>x.side===s)}/>)}</>:null}
      {data.status==='LIVE'?<><h4>Moving with force right now</h4>{['BUY','SELL'].map(s=><Momentum key={s} side={s} live rows={data.now[s]}/>)}</>:null}
    </>:<>
      {data.asof&&<p role="status" className="small">Prices to {data.asof} · {data.met} shares meet every check, the best {data.rows.length} are shown · fundamentals read for {data.checked} shares{data.waiting?`, ${data.waiting} to go${data.reading?' (reading now)':''}`:''}{data.reading_note?' · '+data.reading_note:''}</p>}
      {data.market&&!data.market.up&&<p className="notice warning small">The average share is below its 50-day average ({data.market.breadth50}% of shares are above theirs). Lists did worse at such times in testing: smaller size, or wait.</p>}
      {tab!=='multibagger'&&data.rows.length?<Size size={size} put={put}/>:null}
      {data.rows.length?tab==='multibagger'?<Growth rows={data.rows}/>:<Trades rows={data.rows} shares={shares}/>:data.asof?<p className="empty">No share meets both the business and the trend checks today.</p>:null}
      {data.other?.length?<p className="small muted">Also meet these checks, shown once on their own tab: {data.other.map(o=>`${o.symbol} (${TAB[o.tab]})`).join(', ')}</p>:null}
      <Record r={data.record} hold={data.hold}/>
    </>}
    <p className="small muted">Research from published statements and past prices, not personal advice. No order is ever placed by the app.</p>
  </section>;
}

// The tab's other lists, folded below the short one. They are loaded when the fold is opened, and it stays as you leave it.
export function MoreLists({tab,children}){
  const key='more-lists-'+tab;
  const [show,setShow]=useState(()=>{try{return localStorage.getItem(key)==='1';}catch{return false;}});
  const flip=()=>{const next=!show;setShow(next);try{localStorage.setItem(key,next?'1':'0');}catch{/* private window */}};
  return <div className="more-lists"><button type="button" className="more-lists-button" aria-expanded={show} onClick={flip}><span aria-hidden="true">{show?'▾':'▸'}</span> {show?'Hide':'Show'} all other lists of {tab}<span className="small muted"> every earlier strategy with its own test result</span></button>
    {show?children:null}</div>;
}
