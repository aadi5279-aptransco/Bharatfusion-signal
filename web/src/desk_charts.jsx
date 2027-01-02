import React,{useState} from 'react';
import AnalyseChart from './analyse_chart.jsx';
import Renko from './renko.jsx';

// The two charts of the index on the screen. Each opens and closes with its own button and stays as you leave it; a closed chart asks Dhan for nothing.
const KEY='desk-charts';
const read=()=>{try{return JSON.parse(localStorage.getItem(KEY))||{};}catch{return {};}};

export default function DeskCharts({symbol,plan}){
  const [open,setOpen]=useState(read);
  const flip=k=>setOpen(was=>{const next={...was,[k]:!was[k]};try{localStorage.setItem(KEY,JSON.stringify(next));}catch{/* private window */}return next;});
  const button=(k,label)=><button type="button" className={'shortlist-chip'+(open[k]?' on':'')} aria-expanded={!!open[k]} onClick={()=>flip(k)}>{open[k]?'Close':'Open'} {label}</button>;
  return <section className="dk-charts" aria-label="Charts">
    <div className="dk-tools"><span className="small muted">Charts:</span>{button('candle','candle chart')}{button('renko','Renko chart')}</div>
    {open.candle&&<div className="dk-chart"><h4>Candles · {symbol}</h4><AnalyseChart key={'c'+symbol} symbol={symbol} plan={plan} overlays/></div>}
    {open.renko&&<div className="dk-chart"><h4>Renko · {symbol}</h4><Renko key={'r'+symbol} symbol={symbol} overlays/></div>}
  </section>;
}
