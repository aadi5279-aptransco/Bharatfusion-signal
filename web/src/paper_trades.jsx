import React,{useEffect,useState} from 'react';

// Paper trades of one option lot with live profit and loss, shared by the Technical Analysis and F&O Stocks tabs.
// Nothing here places an order: the server records a paper fill at the live ask and follows it with Dhan quotes.
const ROOT='/api/v1/technical/paper';
const money=v=>Number.isFinite(v)?'₹'+v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const when=s=>s?new Date(s).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',hour:'numeric',minute:'2-digit'}):'—';
const tone=v=>v>0?'up':v<0?'down':'flat';
const rs=v=>'₹'+Math.round(v).toLocaleString('en-IN');
async function call(url,body){const r=await fetch(url,body===undefined?{cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const d=await r.json();if(!r.ok)throw Error(d.error||'Request failed');return d;}
function Chip({t,children,title}){return <span className={'ta-chip '+(t||'flat')} title={title}>{children}</span>;}

// Open trades in a table. A finished one leaves it at once: one line tells for ten minutes how it ended, and it stays behind the "Past paper trades" button.
export function PaperTrades({book,onClose,busy,bare}){
  const [past,setPast]=useState(false);
  if(!book||(!book.open?.length&&!book.closed?.length&&!book.recent))return null;
  const rs=v=>Number.isFinite(v)?(v>0?'+':v<0?'−':'')+'₹'+Math.abs(Math.round(v)).toLocaleString('en-IN'):'—';
  const Wrap=bare?'div':'section';
  const T=book.totals||{},last=book.recent,live=book.open?.length>0,done=book.closed||[];
  const table=rows=><div className="tablewrap"><table className="ta-table ta-paper-table"><thead><tr><th>Contract</th><th>Style</th><th>Bought</th><th>{rows[0]?.status==='open'?'Now':'Sold'}</th><th>Stop</th><th>Targets</th><th>{'P&L (after costs)'}</th><th>Status</th><th/></tr></thead>
      <tbody>{rows.map(t=>{const open=t.status==='open';return <tr key={t.id} className={open?'ta-paper-open':''}>
        <td><b>{t.contract}</b><br/><small className="muted">{t.lot} units · opened {when(t.opened)}</small></td>
        <td>{t.style}</td>
        <td>{money(t.entry)}</td>
        <td>{money(open?t.mark:t.exit)}{open&&t.bid&&t.ask?<small className="muted"><br/>bid {n2(t.bid)} / ask {n2(t.ask)}</small>:null}{open&&t.underlying_last?<small className="muted"><br/>{t.underlying} {n2(t.underlying_last)}</small>:null}</td>
        <td>{money(t.stop)}{t.stage>0?<small className="muted"><br/>moved after T{t.stage}</small>:null}</td>
        <td>{(t.targets||[]).map((v,i)=><span key={i} className={t.stage>i?'up':''}>{n2(v)}{i<t.targets.length-1?' · ':''}</span>)}</td>
        <td><b className={tone(t.pnl_net)}>{rs(t.pnl_net)}</b><small className="muted"><br/>{t.pnl_pct>0?'+':''}{t.pnl_pct}% · costs ₹{Math.round(t.cost)}</small></td>
        <td>{open?<Chip t="info">Open</Chip>:<span className="small">{t.exit_reason}<br/><span className="muted">{when(t.closed)}</span></span>}</td>
        <td>{open&&<button type="button" className="theme-btn" disabled={busy} onClick={()=>onClose(t.id)}>Close now</button>}</td></tr>;})}</tbody></table></div>;
  return <Wrap className={bare?'ta-paper-inner':'section ta-paper'} aria-label="Paper trades">
    {live&&<><div className="ta-paper-head"><h3>Paper trades · live profit and loss</h3><span className="small">Open <b className={tone(T.open_net)}>{rs(T.open_net)}</b></span></div>
      {book.error&&<p className="small ta-tested-warn">{book.error}</p>}
      {table(book.open)}
      <p className="small muted">{book.rules} Prices refresh every 10 seconds while a trade is open. Use it to judge the trade before placing it yourself in your broker account.</p></>}
    {last&&<p className="small ta-paper-last" role="status">Paper trade closed: <b>{last.contract}</b> · {last.exit_reason} · sold at {money(last.exit)} · <b className={tone(last.pnl_net)}>{rs(last.pnl_net)}</b> after costs. Ready for a new trade.</p>}
    {done.length>0&&<p className="ta-paper-past"><button type="button" className={'shortlist-chip'+(past?' on':'')} aria-expanded={past} onClick={()=>setPast(!past)}>Past paper trades ({T.closed||done.length})</button></p>}
    {past&&done.length>0&&<><p className="small">Closed today <b className={tone(T.today_net)}>{rs(T.today_net)}</b> · all closed <b className={tone(T.closed_net)}>{rs(T.closed_net)}</b> ({T.won||0} of {T.closed||0} won)</p>{table(done.slice(0,15))}</>}
  </Wrap>;
}


/** The paper book with polling: every 5 s while a trade is open, every 30 s while the line about the last one shows. A change in one place reaches all of them. */
export function usePaperBook(){
  const [book,setBook]=useState(null);
  const load=()=>call(ROOT).then(setBook).catch(()=>{});
  const changed=b=>{setBook(b);window.dispatchEvent(new Event('paper-changed'));};
  useEffect(()=>{load();window.addEventListener('paper-changed',load);return()=>window.removeEventListener('paper-changed',load);},[]);
  const open=!!book?.open?.length,recent=!!book?.recent;
  useEffect(()=>{if(!open&&!recent)return;const id=setInterval(load,open?5000:30000);return()=>clearInterval(id);},[open,recent]);
  return [book,changed,load];
}

/** Open paper trades stay on the tab while its paper trading form is closed, and the line about the one that just ended; else nothing is shown. */
export function OpenPaper(){
  const [book,setBook]=usePaperBook(),[busy,setBusy]=useState(false),[msg,setMsg]=useState('');
  const close=async id=>{setBusy(true);setMsg('');try{setBook(await call(ROOT+'/'+id+'/close',{}));}catch(x){setMsg(x.message);}finally{setBusy(false);}};
  if(!book?.open?.length&&!book?.recent)return null;
  return <section className="section ta-paper ta" aria-label="Open paper trades">{msg&&<p className="small ta-tested-warn" role="alert">{msg}</p>}<PaperTrades book={{...book,closed:[]}} onClose={close} busy={busy} bare/></section>;
}

export function FnoPaper(){
  const [book,setBook]=usePaperBook();
  const [list,setList]=useState(null),[symbol,setSymbol]=useState(''),[side,setSide]=useState('CE');
  const [ticket,setTicket]=useState(null),[busy,setBusy]=useState(false),[msg,setMsg]=useState('');
  useEffect(()=>{call(ROOT+'/fno-stocks').then(setList).catch(()=>{});},[]);
  const price=async(sym,sd)=>{const s=(sym||symbol).trim().toUpperCase();if(!s)return;setSymbol(s);setSide(sd);setBusy(true);setMsg('');setTicket(null);
    try{setTicket(await call(ROOT+'/stock?symbol='+encodeURIComponent(s)+'&side='+sd));}catch(x){setMsg(x.message);}finally{setBusy(false);}};
  const open=async()=>{setBusy(true);setMsg('');try{setBook(await call(ROOT+'/stock',{symbol:ticket.symbol,side:ticket.card.side}));setTicket(null);}
    catch(x){setMsg(x.message);}finally{setBusy(false);}};
  const close=async id=>{setBusy(true);try{setBook(await call(ROOT+'/'+id+'/close',{}));}catch(x){setMsg(x.message);}finally{setBusy(false);}};
  const c=ticket?.card,lv=c?.levels;
  return <section className="section ta-paper ta" aria-label="F&O stock paper trade">
    <div className="ta-paper-head"><h3>Paper trade a stock option · CE or PE, 1 lot, live profit and loss</h3>
      <span className="small muted">No order is placed. Pick a stock, choose CE or PE, check the levels, then start the paper trade.</span></div>
    <form className="ta-search-row" onSubmit={ev=>{ev.preventDefault();price(symbol,side);}}>
      <input value={symbol} onChange={ev=>setSymbol(ev.target.value)} placeholder="F&O stock, e.g. SBIN" maxLength={30} list="fno-paper-list" aria-label="F&O stock"/>
      <datalist id="fno-paper-list">{(list?.rows||[]).map(x=><option key={x.symbol} value={x.symbol}>{x.source}</option>)}</datalist>
      <button type="button" className={'refresh-btn ta-ce'} disabled={busy||!symbol.trim()} onClick={()=>price(symbol,'CE')}>Price CE (buy view)</button>
      <button type="button" className={'refresh-btn ta-pe'} disabled={busy||!symbol.trim()} onClick={()=>price(symbol,'PE')}>Price PE (sell view)</button>
      {busy&&<span className="small muted">Reading Dhan prices…</span>}
    </form>
    {list?.rows?.length>0&&<div className="ta-recent"><span className="small muted">Listed in this tab today:</span>
      {list.rows.slice(0,24).map(x=><button type="button" key={x.symbol} className="shortlist-chip" disabled={busy} title={x.source} onClick={()=>price(x.symbol,x.side)}>
        {x.symbol} <span className={x.side==='PE'?'down':'up'}>{x.side}</span></button>)}</div>}
    {msg&&<p className="small ta-tested-warn" role="alert">{msg}</p>}
    {c&&<article className={'ta-plan ta-option '+(c.side==='CE'?'up':'down')}>
      <header><h4>{c.contract||ticket.symbol}</h4><Chip t={c.side==='CE'?'up':'down'}>{c.action}</Chip><Chip t="warn" title={c.tested}>Not back-tested</Chip></header>
      {lv?<>
        <p className="small">Premium now {money(c.premium)}{c.bid&&c.ask?` (bid ${n2(c.bid)} / ask ${n2(c.ask)})`:''}{c.iv?' · IV '+n2(c.iv)+'%':''} · lot {c.lot} · {c.days} days to expiry · {ticket.symbol} {money(lv.spot)}</p>
        <div className="ta-levels">
          <div><span>Buy {c.side} near</span><b>{money(lv.entry)}</b><small>1 lot ≈ {rs(lv.entry*c.lot)}</small></div>
          <div className="stop"><span>Stop-loss (premium)</span><b>{money(lv.stop)}</b><small>{ticket.symbol} {money(c.underlying_stop)} · risk {rs(lv.risk_per_lot)}/lot</small></div>
          {lv.targets.map((t,i)=><div key={i} className="target"><span>Target {i+1} (premium)</span><b>{money(t)}</b>
            <small>{ticket.symbol} {money(c.underlying_targets?.[i])} · {lv.reward_per_lot[i]>=0?'+':'−'}{rs(Math.abs(lv.reward_per_lot[i]))}/lot</small></div>)}
        </div>
        <p className="small">{c.plan_how} Square off by 15:15. Costs of about {rs(lv.cost_per_lot)}/lot are included.</p>
        <div className="ta-paper-row"><button type="button" className="refresh-btn" disabled={busy||ticket.market!=='LIVE'} onClick={open}>Start paper trade · 1 lot ({c.lot})</button>
          <span className="small muted">{ticket.market!=='LIVE'?'The market is closed; paper trades start only while it is open.':'Fills at the live ask; follows the stop, targets and 15:15 square-off.'}</span></div>
      </>:<p className="ta-reason">{c.reason||'The premium could not be priced from the option chain.'}</p>}
      {c.note&&<p className="small muted">{c.note}</p>}
      <p className="small ta-tested-warn">{c.tested}</p>
    </article>}
    <PaperTrades book={book?{...book,open:[],recent:null}:book} onClose={close} busy={busy} bare/>
  </section>;
}
