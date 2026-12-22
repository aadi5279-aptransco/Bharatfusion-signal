import React from 'react';

// What the trade plan asks for now, worked out by the server from the tested rules and the latest price.
export default function Guide({g,open=false}){
  if(!g) return null;
  return <details className={'guide guide-'+(g.tone||'neutral')} open={open}>
    <summary><b>Guide:</b> {g.headline}{Number.isFinite(g.r)?<span className="small muted"> · {g.r>0?'+':''}{g.r}R</span>:null}</summary>
    <ol className="small">{(g.steps||[]).map((s,i)=><li key={i}>{s}</li>)}</ol>
  </details>;
}
