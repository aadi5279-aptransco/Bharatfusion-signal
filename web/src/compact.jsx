import React,{useEffect,useRef,useState} from 'react';

// The user's rule (31 Dec 2026): each tab shows only what is needed. One main list is on the screen; every other list of
// the tab is a button under it, and nothing behind a button is loaded before it is opened.
export function Tools({tools,label='More on this tab:'}){
  const [name,setName]=useState(''),[arg,setArg]=useState(''),box=useRef(null);
  const list=tools.filter(Boolean),open=list.find(t=>t[0]===name);
  // A card on the tab can open a tool for its own share: window event "open-tool" with the tool's title and the share.
  useEffect(()=>{const go=ev=>{if(!list.some(t=>t[0]===ev.detail?.title))return;setName(ev.detail.title);setArg(ev.detail.arg||'');setTimeout(()=>box.current?.scrollIntoView({behavior:'smooth',block:'start'}),50);};
    window.addEventListener('open-tool',go);return()=>window.removeEventListener('open-tool',go);});
  if(!list.length)return null;
  return <div className="tools" ref={box}><div className="dk-tools"><span className="small muted">{label}</span>{list.map(([title,,count])=><button key={title} type="button" className={'shortlist-chip'+(name===title?' on':'')} aria-expanded={name===title}
      onClick={()=>{setArg('');setName(name===title?'':title);}}>{title}{count?<b className="tools-count">{count}</b>:null}</button>)}</div>
    {open&&<div className="tools-open" key={name+arg}>{open[1](arg)}</div>}</div>;
}

// How a list did in its test, on one line; the full record and the rule open with a click. The result is never left out.
export function Tested({line,children}){
  return <details className="tested small"><summary><b>Tested:</b> {typeof line==='string'?line.replace(/^Tested /,''):line} <span className="tested-more">Details</span></summary><div>{children}</div></details>;
}

// The first few rows, and a button for the rest.
export function Few({rows,first=5,children}){
  const [all,setAll]=useState(false);
  return <>{children(all?rows:rows.slice(0,first))}{rows.length>first&&<button type="button" className="triple-more" onClick={()=>setAll(!all)}>{all?'Show fewer':'Show all '+rows.length}</button>}</>;
}

export {firstSentence,lastSentence} from './format.js';
