import React,{useEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {TABS,TERMS} from './help_content.js';

function Term({name,open}){
  const t=TERMS[name];
  if(!t) return null;
  return <details className="help-term" open={open}>
    <summary>{name}</summary>
    <p><span className="label">What it is: </span>{t.what}</p>
    {t.read&&<p><span className="label">How to read it: </span>{t.read}</p>}
    {t.trade&&<p><span className="label">How traders use it: </span>{t.trade}</p>}
    {t.app&&<p><span className="label">What this app measured: </span>{t.app}</p>}
  </details>;
}

export default function HelpButton({tab}){
  const [open,setOpen]=useState(false),[q,setQ]=useState('');
  const panel=useRef(null),button=useRef(null);
  useEffect(()=>{
    if(!open) return;
    panel.current?.focus();
    const key=ev=>{if(ev.key==='Escape') setOpen(false);};
    window.addEventListener('keydown',key);
    const before=document.body.style.overflow;
    document.body.style.overflow='hidden';             // the page behind does not scroll while Help is open
    return()=>{window.removeEventListener('keydown',key);document.body.style.overflow=before;};
  },[open]);
  useEffect(()=>{setQ('');},[tab]);
  const close=()=>{setOpen(false);button.current?.focus();};
  const info=TABS[tab]||{intro:'',steps:[],terms:[]};
  const query=q.trim().toLowerCase();
  const found=query?Object.keys(TERMS).filter(k=>(k+' '+TERMS[k].what).toLowerCase().includes(query)):[];
  const others=Object.keys(TERMS).filter(k=>!info.terms.includes(k)).sort((a,b)=>a.localeCompare(b));
  return <>
    <button ref={button} type="button" className="help-btn" onClick={()=>setOpen(true)} aria-haspopup="dialog" title={'How to use '+tab+' and what its terms mean'}>? Help</button>
    {/* Drawn on document.body, not inside the top bar: the top bar's blur (backdrop-filter) makes it the frame of any
        fixed panel inside it, which squeezed Help into the bar's height behind the page (fixed 20 Dec 2026). */}
    {open&&createPortal(<div className="help-overlay" onClick={ev=>{if(ev.target===ev.currentTarget) close();}}>
      <div className="help-panel" role="dialog" aria-modal="true" aria-label={'Help: '+tab} tabIndex={-1} ref={panel}>
        <button type="button" className="theme-btn help-close" onClick={close}>Close ✕</button>
        <h2>{tab}: how to use it</h2>
        <p className="muted">{info.intro}</p>
        {info.steps.length>0&&<ol>{info.steps.map((s,i)=><li key={i}>{s}</li>)}</ol>}
        <h3>Search any term</h3>
        <input className="help-search" value={q} onChange={ev=>setQ(ev.target.value)} placeholder="e.g. order block, FVG, trap, PCR, DCF" aria-label="Search the glossary"/>
        {query&&(found.length?found.map(k=><Term key={k} name={k} open/>):<p className="small muted">No term matches "{q}".</p>)}
        {!query&&<>
          <h3>Terms on this tab</h3>
          {info.terms.map(k=><Term key={k} name={k}/>)}
          <h3>All other terms</h3>
          {others.map(k=><Term key={k} name={k}/>)}
        </>}
        <p className="small muted">"What this app measured" quotes the app's own tests: rules chosen on Jan 2024 – Nov 2025 (EARLIER) and checked once on Dec 2025 – Dec 2026 (LATER), after costs. Education and research, not personal advice.</p>
      </div>
    </div>,document.body)}
  </>;
}
