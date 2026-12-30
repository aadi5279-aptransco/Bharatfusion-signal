import React,{useEffect,useState} from 'react';
import Guide from './trade_guide.jsx';

const ROOT='/api/v1/market-insights/smart-money/';
const TITLES={intraday:'Smart money · intraday',fno:'Smart money · F&O stocks',swing:'Smart money · swing setups',positional:'Smart money · positional',multibagger:'Smart money · multibagger candidates'};
const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const money=v=>Number.isFinite(v)?'₹'+n2(v):'—';
const signed=(v,unit='%')=>Number.isFinite(v)?(v>0?'+':'')+v.toFixed(2)+unit:'—';
const tone=v=>!Number.isFinite(v)||v===0?'':v>0?'positive-text':'negative-text';
const when=s=>s?new Date(s).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',hour:'numeric',minute:'2-digit'}):'—';
const STAGES={1:'1 Basing',2:'2 Advancing',3:'3 Topping',4:'4 Declining'};
const FEW=10;

function Table({heads,rows,label,empty}){
  const [all,setAll]=useState(false);
  if(!rows.length) return <p className="empty">{empty}</p>;
  return <><div className="tablewrap"><table aria-label={label}><thead><tr>{heads.map(h=><th key={h}>{h}</th>)}</tr></thead>
    <tbody>{(all?rows:rows.slice(0,FEW)).map((r,i)=><tr key={i}>{r.map((c,k)=><td key={k}>{c}</td>)}</tr>)}</tbody></table></div>
    {rows.length>FEW&&<button type="button" className="triple-more" onClick={()=>setAll(!all)}>{all?'Show fewer':'Show all '+rows.length}</button>}</>;
}

const Weak=({why})=>why&&why.length?<span className="sm-weak" title={why.join(' ')}>Weak · {why[0]}</span>:<span className="positive-text">All checks met</span>;
const Side=({side})=><b className={side==='BUY'?'positive-text':'negative-text'}>{side==='BUY'?'Buy':'Sell'}</b>;

function setup(r){
  const s=r.setup; if(!s) return '—';
  if(s.pivot) return <>{`${s.state||''} · pivot ${money(s.pivot)} · stop ${money(s.stop)}`}<Guide g={r.guide}/></>;
  if(s.top) return `Box ${money(s.bottom)} – ${money(s.top)}`;
  return '—';
}

function ListCard({list,tab,seen}){
  const [open,setOpen]=useState(false);
  const heads=['Share','Close','Day','RS (21-day change)','Stage','Trend template','From 52-week high','Up / down volume','Delivery','AI score'];
  const based=['vcp','darvas','ema10','prebreak','prebase'].includes(list.key);
  if(based) heads.push(list.key.startsWith('pre')?'Resistance and stop':'Setup');
  if(tab==='multibagger') heads.push('QGLP fundamentals');
  heads.push('Checks');
  // A share is one row on the tab: here only when no list above has shown it. The others are named below the table.
  const above=list.rows.filter(r=>seen?.has(r.symbol)&&seen.get(r.symbol)!==list.key).map(r=>r.symbol);
  const rows=list.rows.filter(r=>!above.includes(r.symbol)).map(r=>{
    const row=[<b key="s">{r.symbol}</b>,money(r.close),<span key="c" className={tone(r.change)}>{signed(r.change)}</span>,
      `${r.rs??'—'} (${signed(r.rs_change,'')})`,STAGES[r.stage]||'—',r.template!=null?`${r.template} / 8`:'—',signed(r.off_high),
      n2(r.updown),r.delivery!=null?r.delivery+'%':'—',r.ai!=null?r.ai:'—'];
    if(based) row.push(setup(r));
    if(tab==='multibagger') row.push(r.qglp?`${r.qglp.status}${r.qglp.rank?' · rank '+r.qglp.rank:''}`:'Not in the import');
    row.push(<Weak key="w" why={r.weak}/>);
    return row;});
  return <article className={'sm-list'+(list.lost?' sm-lost':'')}>
    <button type="button" className="sm-head" aria-expanded={open} onClick={()=>setOpen(!open)}>
      <span className="sm-title">{list.title}</span><span className="sm-count">{list.count} {list.count===1?'share':'shares'}</span><span aria-hidden="true">{open?'▾':'▸'}</span></button>
    <p className="small muted">{list.rule}</p>
    <p className={list.lost?'notice warning small':'small'}>{list.tested}</p>
    {open&&<><Table label={list.title} heads={heads} rows={rows} empty={above.length?'Every share of this list is already shown above.':'No share meets this today.'}/>
      {above.length>0&&<p className="small muted">Also on this list, shown once above: {above.join(', ')}</p>}</>}
  </article>;
}

const LEAN={UP:['positive-text','Leans up'],DOWN:['negative-text','Leans down']};
const times=v=>Number.isFinite(v)?v.toFixed(1)+'×':'—';

function Footprints({fp,tab}){
  const rows=fp.rows||[];
  return <div className="sm-live footprints" role="region" aria-label="Institutional footprints">
    <h4>Institutional footprints · huge volume today {tab==='fno'?'(F&O stocks)':''}</h4>
    <p className="small muted">Every 2 minutes during the session one quote request checks the 300 most traded NSE shares. A share is listed when it has traded at least
      twice its usual volume for this time of day. Every 5 minutes the one-minute candles of the 20 busiest are read for the traces large orders leave: steady volume bar
      after bar (how VWAP and TWAP algorithms split a big order), the price holding one side of VWAP, buyers or sellers closing each minute, and heavy volume that hardly
      moved the price (a large order absorbing the other side). The heavy-volume price is where most of the large volume traded.</p>
    <p className="notice warning small">{fp.tested}</p>
    <p role="status" className="small">Footprint check: {fp.status}{fp.checked?' · '+when(fp.checked):''}{Number.isFinite(fp.market)?' · average of '+(fp.universe||'the')+' shares '+signed(fp.market):''}</p>
    <Table label="Shares with institutional footprints" heads={['Share','Volume vs usual','Footprint','Lean','Day','Against average','Price','VWAP','Heavy-volume price','Order book buy/sell','Delivery yesterday']}
      empty={fp.status==='LIVE'?'No share is trading twice its usual volume yet.':'Waiting for the first check of the session (from 09:20 on trading days).'}
      rows={rows.map(x=>{const [cls,word]=LEAN[x.lean]||['muted','No clear lean'];
        return [<b key="s">{x.symbol}</b>,<b key="v">{times(x.rvol)}</b>,x.kind,
          <span key="l" className={cls} title={(x.why||[]).join('; ')}>{word}{x.why?.length?' · '+x.why.join(', '):''}</span>,
          <span key="c" className={tone(x.change)}>{signed(x.change)}</span>,signed(x.rel,' pt'),money(x.price),money(x.vwap??x.quote_vwap),money(x.node),
          Number.isFinite(x.book)?times(x.book):'—',
          Number.isFinite(x.delivery)?`${x.delivery}%${Number.isFinite(x.delivery20)?' (20-day '+x.delivery20+'%)':''}`:'—'];})}/>
    <p className="small muted">Order book and delivery are shown for context only and were not part of the test. A lean needs three of the four traces to agree, twice the usual volume and steady volume.</p>
  </div>;
}

function Live({live,tab}){
  const sig=live.signals||[];
  return <div className="sm-live">
    <h4>Today's BUY / SELL signals {tab==='fno'?'(F&O stocks)':''}</h4>
    <p className="small muted">Checked once every five minutes from one quote request for the watched shares. Signals are taken at the first check from 11:15 to 11:45: BUY when a share with RS 70 or more trades above VWAP, 0.5 point ahead of the average watched share, on twice its usual volume for the time; SELL is the mirror for RS 30 or less in Stage 4. Stop at the day's low (high for SELL); exit at 15:15.</p>
    <p className="notice warning small">{live.tested}</p>
    <p role="status" className="small">Live check: {live.status}{live.checked?' · '+when(live.checked):''}{Number.isFinite(live.market)?' · average watched share '+signed(live.market):''}</p>
    <Table label="Intraday smart money signals" heads={['Share','Signal','At','Price','Stop','Now','Result','State','Checks']} empty="No signal yet today. They can appear between 11:15 and 11:45 during market hours."
      rows={sig.map(s=>[<b key="s">{s.symbol}</b>,<Side key="d" side={s.side}/>,when(s.at),money(s.price),money(s.stop),money(s.now??s.price),<span key="r" className={tone(s.result)}>{signed(s.result)}</span>,
        {OPEN:'Open',STOPPED:'Stopped',CLOSED:'Closed at 15:15'}[s.state]||s.state,<Weak key="w" why={s.weak}/>])}/>
    <h4>Watched now</h4>
    <Table label="Watched shares" heads={['Share','Side','RS','Day','Against average','Price','VWAP','Volume pace','Meets the rule?']} empty="Waiting for the first check of the session."
      rows={(live.rows||[]).map(x=>[<b key="s">{x.symbol}</b>,<Side key="d" side={x.side}/>,x.rs??'—',<span key="c" className={tone(x.change)}>{signed(x.change)}</span>,signed(x.lead,' pt'),money(x.price),money(x.vwap),
        Number.isFinite(x.pace)?x.pace.toFixed(1)+'×':'—',x.meets?<b key="m" className="positive-text">Yes</b>:<span key="m" className="muted">{(x.missing||[]).join('; ')}</span>])}/>
  </div>;
}

export default function SmartMoneyPanel({tab}){
  const [data,setData]=useState(null),[error,setError]=useState('');
  useEffect(()=>{let alive=true;
    const load=()=>fetch(ROOT+tab).then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.error||'Smart money engine unavailable');return d;})
      .then(d=>{if(alive){setData(d);setError('');}}).catch(x=>alive&&setError(x.message));
    load();const id=setInterval(load,tab==='intraday'||tab==='fno'?60000:300000);return()=>{alive=false;clearInterval(id);};},[tab]);
  const title=TITLES[tab]||'Smart money';
  if(!data) return <section className="section" aria-label={title}><h3>{title}</h3><p className="muted">{error||'Loading…'}</p></section>;
  const eng=data.engine||{},m=data.market||{};
  const seen=new Map();(data.lists||[]).forEach(l=>l.rows.forEach(r=>{if(!seen.has(r.symbol))seen.set(r.symbol,l.key);}));
  return <section className="section smart-money" aria-label={title}>
    <h3>{title}</h3>
    <p className="small muted">Relative strength (RS rating 1–99), Weinstein stages, the trend template, base patterns and institutional accumulation for every liquid NSE share, worked out each evening from the NSE bhavcopy by a separate low-priority process, so the app does not slow down. Methods follow getmarketstrength.com, Mark Minervini, William O'Neil, Nicolas Darvas and Stan Weinstein; every list shows what it did on past prices. Research, not advice.</p>
    {error&&<p className="notice warning">{error}</p>}
    <div className="tile-grid">
      <div className="tile"><div className="kicker">LISTS AS OF</div><div className="tile-value">{data.asof||'—'}</div><div className="small muted">{eng.building?'Updating now…':'Built '+when(data.built)}</div></div>
      <div className="tile"><div className="kicker">MARKET</div><div className={'tile-value '+(m.up?'positive-text':'negative-text')}>{m.up===undefined?'—':m.up?'Above 50-day average':'Below 50-day average'}</div><div className="small muted">Shares above their 50-day average {m.breadth50??'—'}% · 200-day {m.breadth200??'—'}%</div></div>
      <div className="tile"><div className="kicker">AI RANKING MODEL</div><div className="tile-value">{data.model?.trained_to?'Under test':'Not trained yet'}</div><div className="small muted">{data.model?.trained_to?`Retrained to ${data.model.trained_to} · not approved`:'Trains at the first build'}</div></div>
    </div>
    {data.status!=='OK'&&<p className="notice warning">{data.status}{data.message?' — '+data.message:''}</p>}
    {data.fno_note&&<p className="notice warning small">{data.fno_note}</p>}
    {tab==='multibagger'&&<p className="small muted">How multibagger research sites pick shares: small size, high and rising ROCE/ROE, earnings growth, low debt and pledge, promoter holding, fair price (Motilal Oswal's SQGLP); then price leadership, a Stage 2 trend and breakouts from multi-year bases. The price lists below cover the second half; the QGLP column shows the fundamentals check from your Screener import. {data.qglp}</p>}
    {data.footprints&&<Footprints fp={data.footprints} tab={tab}/>}
    {data.live&&<Live live={data.live} tab={tab}/>}
    {(data.lists||[]).map(l=><ListCard key={l.key} list={l} tab={tab} seen={seen}/>)}
    <p className="small muted">Weak marks a row that failed a check; it is never hidden. Results are on today's NSE list, so companies that were delisted are missing and every number is a little flattering.</p>
  </section>;
}
