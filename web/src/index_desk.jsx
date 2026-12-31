import React,{useEffect,useRef,useState} from 'react';
import {PaperTrades,usePaperBook} from './paper_trades.jsx';

// Index Options: one steady call per index and 30-second prices (server: insights/expiry/live.py). Nothing here places an order.
const n2=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const n0=v=>Number.isFinite(v)?Math.round(v).toLocaleString('en-IN'):'—';
const rs=v=>Number.isFinite(v)?'₹'+v.toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2}):'—';
const lot=v=>Number.isFinite(v)?(v>=0?'+':'−')+'₹'+n0(Math.abs(v)):'—';
const pct=v=>Number.isFinite(v)?(v>0?'+':v<0?'−':'')+Math.abs(v).toFixed(1)+'%':'—';
const time=s=>s?new Date(s).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'}):'—';
const tone=v=>v>0?'up':v<0?'down':'flat';
const NAMES={NIFTY:'NIFTY',BANKNIFTY:'BANK NIFTY',FINNIFTY:'FINNIFTY',MIDCPNIFTY:'MIDCAP NIFTY',SENSEX:'SENSEX',CRUDEOIL:'CRUDE OIL'};
const WORD={CE:'BUY CE',PE:'BUY PE',WAIT:'WAIT',CLOSED:'Closed'};
const RESULT={SL2:'Stop-loss',T3:'Target 3',TRAIL:'Out after a target',TIME:'Closed at the end of the day',OPEN:'Still open'};
const chip=w=>w==='CE'?'up':w==='PE'?'down':'flat';

function Level({name,price,sub,cls,hit}){return <div className={'dk-level '+(cls||'')+(hit?' hit':'')}><dt>{name}{hit?' ✓':''}</dt><dd>{price}</dd><small>{sub}</small></div>;}

function Call({c,paper,busy}){
  const closed=c.status==='CLOSED',r=c.risk_per_lot||[],w=c.reward_per_lot||[];
  return <article className={'dk-call '+(c.side==='CE'?'ce':'pe')} aria-label="Open call">
    <header><div><h3>BUY {c.contract}</h3><p>Given at {time(c.given)} · lot {n0(c.lot)} · this call stays as it is until it is over</p></div>
      <div className="dk-now"><span>Now</span><b className={tone(c.now_pct)}>{rs(c.last)}</b><b className={tone(c.now_pct)}>{pct(c.now_pct)}</b></div></header>
    <dl className="dk-levels">
      <Level name="Entry" price={rs(c.entry)} sub={'not above '+rs(c.no_chase)}/>
      <Level name="SL1" cls="sl" hit={c.half} price={rs(c.sl1)} sub={lot(-r[0])+' a lot'}/>
      <Level name="SL2" cls="sl" price={rs(c.sl2)} sub={lot(-r[1])+' a lot'}/>
      {(c.targets||[]).map((t,i)=><Level key={i} cls="tg" name={'Target '+(i+1)} hit={c.stage>i} price={rs(t)} sub={lot(w[i])+' a lot'}/>)}
    </dl>
    {!closed&&<p className="dk-todo"><b>What to do:</b> {c.todo}</p>}
    <p className="small muted">SL1: half out (with one lot, all out). SL2: everything out. Target 1: half out and the stop moves to the entry.</p>
    <div className="dk-row"><button type="button" className="refresh-btn" disabled={busy||c.stage>0||c.half} onClick={()=>paper(c.name)}>Paper trade 1 lot</button><span className="small muted">Practice only. No order is placed.</span></div>
    <details><summary>Why this call: the ten conditions</summary><ol className="dk-steps">{(c.steps||[]).map(x=><li key={x.n} className="done"><i aria-hidden="true">✓</i><span>{x.name}</span><small>{x.at||''}</small></li>)}</ol>
      {c.events?.length>0&&<ul className="small dk-events">{c.events.map((x,i)=><li key={i}>{x.at} {x.text}</li>)}</ul>}</details>
  </article>;
}

function Setup({opt,x}){
  return <article className={'dk-setup '+(opt==='CE'?'ce':'pe')} aria-label={opt+' setup'}>
    <header><h4>{opt==='CE'?'CE (call) setup':'PE (put) setup'}</h4><b>{x.done} of 10</b></header>
    <div className="dk-bar" aria-hidden="true"><i style={{width:x.done*10+'%'}}/></div>
    <p>Waiting for {x.waiting}.</p>
    {x.done>0?<ol className="dk-steps">{x.steps.map(s=><li key={s.n} className={s.done?'done':''}><i aria-hidden="true">{s.done?'✓':s.n}</i><span>{s.name}{s.text?<em> {s.text}</em>:null}</span><small>{s.at||''}</small></li>)}</ol>
      :x.ended?<p className="small muted">Last setup ended at {x.ended.at}: {x.ended.why}.</p>:null}
  </article>;
}

function Done({row}){
  const calls=(row.calls||[]).filter(c=>c.status==='CLOSED'),skipped=row.skipped||[],earlier=row.earlier||[];
  if(!calls.length&&!skipped.length&&!earlier.length)return null;
  return <section className="dk-done" aria-label="Today's calls"><h4>Today on {NAMES[row.name]}</h4><ul>
    {calls.map(c=><li key={c.id}><b>{time(c.given)} {c.contract}</b><span>{RESULT[c.why]||c.why} at {time(c.closed)}</span><b className={tone(c.result_pct)}>{pct(c.result_pct)}</b></li>)}
    {skipped.map(c=><li key={c.id}><b>{time(c.given)} {c.side}</b><span>All ten conditions were met, but no call: {c.reason}.</span></li>)}
    {earlier.map((c,i)=><li key={'e'+i}><b>{time(c.at)} {c.side}</b><span>Before the app was running, index at {n0(c.entry)}. {RESULT[c.result]}{c.stage?`, target ${c.stage} reached`:''}.</span></li>)}</ul></section>;
}

export default function IndexDesk({tools=[]}){
  const [d,setD]=useState(null),[picked,setPicked]=useState(''),[msg,setMsg]=useState(''),[lost,setLost]=useState(false),[busy,setBusy]=useState(false),[tool,setTool]=useState('');
  const [book,setBook,reload]=usePaperBook();
  const rows=d?.rows||[],live=rows.filter(r=>r.market==='LIVE'),called=live.find(r=>r.call);
  // Until you pick one: the index with an open call, else NIFTY, else the market that is open (Crude Oil in the evening).
  const name=picked||called?.name||(live.some(r=>r.name==='NIFTY')?'NIFTY':live[0]?.name||'NIFTY'),row=rows.find(r=>r.name===name),asked=useRef('');
  asked.current=d?name:'';
  useEffect(()=>{let on=true;const go=()=>fetch('/api/v1/expiry/live'+(asked.current?'?name='+asked.current:''),{cache:'no-store'}).then(r=>r.json()).then(x=>{if(on){setD(x);setLost(false);}}).catch(()=>on&&setLost(true));
    go();const id=setInterval(go,5000);return()=>{on=false;clearInterval(id);};},[]);
  const post=async(url,body)=>{setBusy(true);setMsg('');try{const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}),x=await r.json();if(!r.ok)throw Error(x.error);setBook(x);reload();}
    catch(ex){setMsg(ex.message||'That did not work just now.');}finally{setBusy(false);}};
  const open=tools.find(t=>t[0]===tool),ch=row?.now?.chain;
  return <section className="section dk" aria-label="Index Options">
    <div className="dk-pick" role="tablist" aria-label="Index">{rows.map(r=><button key={r.name} type="button" role="tab" aria-selected={r.name===name} className={r.name===name?'on':''} onClick={()=>setPicked(r.name)}>
      <span><b>{NAMES[r.name]}</b><span className={'ta-chip '+chip(r.word)}>{WORD[r.word]}</span></span><span className="dk-px">{n2(r.price)} <small className={tone(r.change_pct)}>{Number.isFinite(r.change_pct)?pct(r.change_pct):''}</small></span></button>)}</div>
    {lost&&<p className="notice warning small" role="alert">The app did not answer. The numbers below may be old.</p>}
    {d?.problem&&<p className="notice warning small" role="alert">{d.problem}</p>}
    {msg&&<p className="notice warning small" role="alert">{msg}</p>}
    {!d&&!lost&&<p className="muted">Reading prices…</p>}
    {row&&<>
      <p className="dk-fresh" role="status">{row.market==='LIVE'?<><i className={row.stale?'old':'ok'} aria-hidden="true"/>{Number.isFinite(row.age)?`Price ${row.age} seconds old`:'Waiting for the first price'}, read every {d.every} seconds. Calls are decided when a 5-minute candle closes{row.candle?` (last one ${time(row.candle)}${row.built?', built from the app’s own prices':''})`:''}.</>
        :row.holiday?`Closed for ${row.holiday}. Calls start again when it opens.`:'This market is closed. Calls start again when it opens.'}</p>
      {row.call?<Call c={row.call} paper={n=>post('/api/v1/technical/paper/call',{name:n})} busy={busy}/>
        :row.market==='LIVE'&&<div className="dk-wait"><h3>No call now. Wait.</h3><p>A call comes only when all ten conditions of one side are met in order. No call is given to fill the gap.</p></div>}
      {!row.call&&row.market==='LIVE'&&(row.sides?<div className="dk-sides"><Setup opt="CE" x={row.sides.CE}/><Setup opt="PE" x={row.sides.PE}/></div>:<p className="muted">{row.note||'Reading the candles. This takes up to a minute after the app starts.'}</p>)}
      {(ch||row.now?.trend)&&<dl className="dk-market">
        <div><dt>Trend (15 min, 1 hour)</dt><dd>{row.now.trend||'—'}</dd></div><div><dt>VWAP</dt><dd>{n0(row.now.vwap)}</dd></div>
        <div><dt>Support (most puts)</dt><dd>{n0(ch?.support)}</dd></div><div><dt>Resistance (most calls)</dt><dd>{n0(ch?.resistance)}</dd></div>
        <div><dt>{n0(ch?.atm)} CE / PE now</dt><dd>{rs(ch?.ce)} / {rs(ch?.pe)}</dd></div></dl>}
      <Done row={row}/>
      {row.tested&&<p className="small dk-tested"><b>Tested:</b> {row.tested}</p>}
    </>}
    {book?.open?.length>0&&<PaperTrades book={{...book,closed:[]}} bare onClose={id=>post('/api/v1/technical/paper/'+id+'/close',{})} busy={busy}/>}
    <div className="dk-tools"><span className="small muted">Other tools:</span>{tools.map(([label])=><button key={label} type="button" className={'shortlist-chip'+(tool===label?' on':'')} aria-expanded={tool===label} onClick={()=>setTool(tool===label?'':label)}>{label}</button>)}</div>
    {open&&<div className="dk-tool" key={tool}>{open[1]()}</div>}
  </section>;
}
