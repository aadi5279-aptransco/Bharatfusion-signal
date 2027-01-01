import React,{useEffect,useRef,useState} from 'react';
import {PaperTrades,usePaperBook} from './paper_trades.jsx';

// Index Options: enter an index and a strike; the server reads the strike live as in the user's sheet
// "Change in OI and price action at ATM" and weighs it with Technical Analysis of the index and the strike's charts.
// Nothing here places an order.
const API='/api/v1/technical/strike-oi';

const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const money=v=>Number.isFinite(v)?'₹'+n2(v):'—';
const sg=(v,d=2)=>Number.isFinite(v)?(v>0?'+':v<0?'−':'')+Math.abs(v).toLocaleString('en-IN',{maximumFractionDigits:d}):'—';
const oi=v=>Number.isFinite(v)?(v>0?'+':v<0?'−':'')+Math.abs(Math.round(v)).toLocaleString('en-IN'):'—';
const rs=v=>Number.isFinite(v)?(v>=0?'':'−')+'₹'+Math.abs(Math.round(v)).toLocaleString('en-IN'):'—';
const tone=v=>v>0?'up':v<0?'down':'flat';
const NAMES={sheet:'Sheet reading since yesterday',recent:'Sheet reading, last 30 minutes',index:'Technical Analysis of the index',charts:"The strike's CE and PE charts"};
async function call(url,body){const r=await fetch(url,body===undefined?{cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const d=await r.json();if(!r.ok)throw Error(d.error||'Request failed');return d;}
const Reading=({v})=>v?<span className={'ta-chip '+(v==='CE'?'up':v==='PE'?'down':'warn')}>{v==='Both'?'Both written':v}</span>:<span className="muted">—</span>;

export default function StrikeOI({name:index='NIFTY'}){
  const [strike,setStrike]=useState(''),[expiry,setExpiry]=useState('');
  const [d,setD]=useState(null),[busy,setBusy]=useState(false),[msg,setMsg]=useState('');
  const [book,setBook]=usePaperBook();
  const live=useRef(null);
  const load=async(ix=index,st=strike,ex=expiry,quiet=false)=>{
    if(!quiet){setBusy(true);setMsg('');}
    try{const q=new URLSearchParams({index:ix});if(st)q.set('strike',st);if(ex)q.set('expiry',ex);if(!quiet&&!st&&!ex)q.set('kept','1');
      const r=await call(API+'?'+q);setD(r);live.current={ix,st:String(r.strike),ex:r.expiry};if(!quiet){setStrike(String(r.strike));setExpiry(r.expiry);if(r.kept>30&&r.market==='LIVE')load(ix,'','',true);}}      // the background reading is there at once; a new one follows
    catch(x){if(!quiet)setMsg(x.message);}finally{if(!quiet)setBusy(false);}};
  // The index comes from the buttons at the top of the tab; its ATM strike is read at once.
  useEffect(()=>{load(index,'','');},[index]);
  // While the market is open the reading refreshes every 30 seconds; the Technical Analysis of the index joins when ready.
  useEffect(()=>{if(d?.market!=='LIVE')return;const id=setInterval(()=>{const l=live.current;if(l)load(l.ix,l.st,l.ex,true);},30000);return()=>clearInterval(id);},[d?.market,d?.strike,d?.expiry,d?.index]);
  const paper=async()=>{setBusy(true);setMsg('');try{setBook(await call('/api/v1/technical/paper/strike',{index:d.index,strike:d.strike,expiry:d.expiry}));}
    catch(x){setMsg(x.message);}finally{setBusy(false);}};
  const close=async id=>{setBusy(true);try{setBook(await call('/api/v1/technical/paper/'+id+'/close',{}));}catch(x){setMsg(x.message);}finally{setBusy(false);}};
  const c=d?.card,lv=c?.levels,k=d?String(d.strike):'';      // Written as in the sheet: 25500CE, not 25,500.
  const rows=(d?.table||[]).slice(1).reverse();
  return <section className="section ta so" aria-label="Strike OI and price action">
    <div className="ta-paper-head"><h3>Strike reading · change in OI and price action, CE or PE</h3>
      <span className="small muted">{index}, the ATM strike unless you enter another. Read live every 30 seconds. No order is placed.</span></div>
    <form className="ta-search-row" onSubmit={ev=>{ev.preventDefault();load(index,strike.trim(),expiry);}}>
      <input value={strike} onChange={ev=>setStrike(ev.target.value.replace(/[^0-9.]/g,''))} placeholder="Strike, e.g. 25500 (blank = ATM)" inputMode="decimal" maxLength={8} aria-label="Strike"/>
      {d?.expiries?.length>0&&d.index===index&&<select value={expiry} aria-label="Expiry" onChange={ev=>{setExpiry(ev.target.value);load(index,strike,ev.target.value);}}>
        {d.expiries.map(x=><option key={x} value={x}>{new Date(x+'T00:00:00').toLocaleDateString('en-IN',{day:'numeric',month:'short'})} expiry{x===d.built.slice(0,10)?' (today: expiry day)':''}</option>)}</select>}
      <button type="submit" className="refresh-btn" disabled={busy}>Analyse strike</button>
      {busy&&<span className="small muted">Reading the chain and the strike's candles…</span>}
    </form>
    {msg&&<p className="small ta-tested-warn" role="alert">{msg}</p>}
    {d&&<>
      <div className={'so-verdict '+(d.side==='CE'?'up':d.side==='PE'?'down':'flat')}>
        <div><span className="small muted">{d.index} {money(d.spot)} · ATM {n2(d.atm)} · {d.expiry} expiry · {d.market==='LIVE'?'live':'market closed'} · read {new Date(d.built).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit',second:'2-digit'})}</span>
          <h4>{d.verdict}</h4><span className="ta-chip warn" title={d.tested}>One of four tools: enter only when the plan above says CONFIRMED</span></div>
        <div className="so-score" title="−100 = every part points to the PE, +100 = every part points to the CE">
          <b>{sg(d.score,0)}</b><span className="small muted">score · side at ±{d.lean}</span>
          <div className="so-bar"><i style={{left:'50%',width:Math.abs(d.score)/2+'%',transform:d.score<0?'translateX(-100%)':'none'}} className={tone(d.score)}/></div></div>
      </div>
      {d.gate&&<p className="small ta-tested-warn">{d.gate}</p>}
      <div className="tablewrap"><table className="ta-table so-parts"><thead><tr><th>Evidence</th><th>Weight</th><th>Points to</th><th>Why</th></tr></thead>
        <tbody>{Object.keys(NAMES).map(key=>{const v=d.parts?.[key];return <tr key={key}><td>{NAMES[key]}</td><td>{d.weights?.[key]}</td>
          <td className={tone(v)}>{v===undefined?'—':v>0?'CE '+sg(v):v<0?'PE '+sg(v):'neither'}</td><td className="small">{d.why?.[key]||'—'}</td></tr>;})}</tbody></table></div>
      <h4 className="so-h">As in your sheet · {d.index} {k}</h4>
      <div className="tablewrap"><table className="ta-table so-sheet"><thead><tr><th>{d.index} {k}</th><th>{k}CE actual price</th><th>Put OI change</th><th>{k}PE actual price</th><th>Call OI change</th><th>Reading</th><th>CE / PE build-up</th></tr></thead>
        <tbody>
          <tr className="so-day"><td>Since yesterday<br/><span className="small muted">{d.index} {money(d.spot)}</span></td>
            <td>{money(d.day.ce_price)} <span className={tone(d.day.ce_change)}>{sg(d.day.ce_change)} ({sg(d.day.ce_change_pct,1)}%)</span></td>
            <td className={tone(d.day.put_oi_change)}>{oi(d.day.put_oi_change)}</td>
            <td>{money(d.day.pe_price)} <span className={tone(d.day.pe_change)}>{sg(d.day.pe_change)} ({sg(d.day.pe_change_pct,1)}%)</span></td>
            <td className={tone(d.day.call_oi_change)}>{oi(d.day.call_oi_change)}</td>
            <td><Reading v={d.day.reading}/></td><td className="small">{d.day.ce_buildup} / {d.day.pe_buildup}</td></tr>
          {rows.map(r=><tr key={r.time}><td>{r.time}<br/><span className="small muted">{n2(r.index)}</span></td>
            <td>{money(r.ce)} <span className={tone(r.ce_change)}>{sg(r.ce_change)}</span></td><td className={tone(r.put_oi_change)}>{oi(r.put_oi_change)}</td>
            <td>{money(r.pe)} <span className={tone(r.pe_change)}>{sg(r.pe_change)}</span></td><td className={tone(r.call_oi_change)}>{oi(r.call_oi_change)}</td>
            <td><Reading v={r.reading}/></td><td className="small">{r.ce_buildup} / {r.pe_buildup}</td></tr>)}
        </tbody></table></div>
      <p className="small muted">Each row is one completed five-minute candle of the {k} CE and PE: price change and OI change against the row before. Put writing (put OI up) with the CE rising reads CE; call writing with the PE rising reads PE.</p>
      {c&&<article className={'ta-plan ta-option '+(c.side==='CE'?'up':'down')}>
        <header><h4>{c.contract}</h4><span className={'ta-chip '+(c.side==='CE'?'up':'down')}>{c.action}</span><span className="ta-chip warn" title={c.tested}>alone it lost in the test</span></header>
        <p className="small">Premium now {money(c.premium)}{c.bid&&c.ask?` (bid ${n2(c.bid)} / ask ${n2(c.ask)})`:''}{c.iv?' · IV '+n2(c.iv)+'%':''} · lot {c.lot||'not loaded yet'}</p>
        {lv?<><div className="ta-levels">
          <div><span>Buy {c.side} near</span><b>{money(lv.entry)}</b><small>{c.lot?'1 lot ≈ '+rs(lv.entry*c.lot):'per unit'}</small></div>
          <div className="stop"><span>SL1</span><b>{money(lv.sl1)}</b><small>risk {rs(lv.risk_per_lot)}/lot</small></div><div className="stop"><span>SL2</span><b>{money(lv.sl2)}</b><small>risk {rs(lv.risk2_per_lot)}/lot</small></div>
          {lv.targets.map((t,i)=><div key={i} className="target"><span>Target {i+1} (premium)</span><b>{money(t)}</b><small>{lv.reward_per_lot[i]>=0?'+':''}{rs(lv.reward_per_lot[i])}/lot</small></div>)}
        </div>
        <p className="small">The {lv.model}. Out at SL1 with one lot; with more, half at SL1 and the rest at SL2. After T1 move the stop to the entry, after T2 to T1. Square off by {c.square_off}. Costs of about {rs(lv.cost_per_lot)}/lot are included.</p>
        <div className="ta-paper-row"><button type="button" className="refresh-btn" disabled={busy||d.market!=='LIVE'||!c.lot} onClick={paper}>Paper trade 1 lot ({c.lot||'—'})</button>
          <span className="small muted">{d.market!=='LIVE'?'Paper trades start only while the market is open.':'Records a paper BUY at the live ask and shows live profit and loss below. Use it to decide whether to take the trade in your broker account.'}</span></div></>
        :<p className="ta-reason">The stop could not be worked out from the option's chart yet.</p>}
      </article>}
      {d.record?.length>0&&<><h4 className="so-h">Today's readings of this strike and how the premium moved since</h4>
        <div className="tablewrap"><table className="ta-table"><thead><tr><th>Time</th><th>Reading</th><th>Score</th><th>{d.index}</th><th>Premium then</th><th>Now</th><th>Move</th></tr></thead>
          <tbody>{d.record.slice().reverse().map((x,i)=><tr key={i}><td>{x.at}</td><td><Reading v={x.side}/></td><td>{sg(x.score,0)}</td><td>{n2(x.spot)}</td>
            <td>{money(x.premium)}</td><td>{money(x.now)}</td><td className={tone(x.move_pct)}>{Number.isFinite(x.move_pct)?sg(x.move_pct,1)+'%':'—'}</td></tr>)}</tbody></table></div></>}
      <p className="small muted">{d.method}</p>
      <p className="small ta-tested-warn">{d.tested} The score is a set of written rules, not a trained AI model.</p>
    </>}
    <PaperTrades book={book&&{...book,closed:[],recent:null}} onClose={close} busy={busy} bare/>
  </section>;
}
