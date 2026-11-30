import React,{useState,useRef,useEffect} from 'react';
const e=React.createElement;
export default function ResearchWorkbench({datasets=[],reports=[]}){
 const [dataset,setDataset]=useState(''),[cutoff,setCutoff]=useState(''),[busy,setBusy]=useState(false),[message,setMessage]=useState(''),[report,setReport]=useState(null),[notes,setNotes]=useState({}),[page,setPage]=useState(0);
 const alive=useRef(true);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 async function request(path,body){
  const r=await fetch('/api/v1/market-insights/research/'+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
  const d=await r.json();if(!r.ok)throw Error(d.error||'Research request failed');return d;
 }
 async function run(action){
  if(busy)return;setBusy(true);setMessage('Working with saved research data…');
  try{await action();}catch(ex){if(alive.current)setMessage(ex.message);}finally{if(alive.current)setBusy(false);}
 }
 async function open(id){const d=await request('report/'+id);if(alive.current){setReport(d);setPage(0);setNotes({});setMessage('Saved research report opened. No training or orders.');}}
 const prepare=event=>{event.preventDefault();run(async()=>{
  const d=await request('prepare',{dataset_id:dataset,holdout_start:cutoff+'T00:00:00+05:30'});
  if(!alive.current)return;if(d.status==='BUSY'){setMessage(d.message);return;}
  setReport(d);setPage(0);setNotes({});setMessage('Prepared '+d.detections.length+' weak pattern labels from '+d.research_bars+' research candles. Holdout excluded; training blocked.');
 });};
 const review=(id,verdict)=>run(async()=>{
  await request('review',{report_id:report.report_id,review_id:id,verdict,note:notes[id]||''});
  const d=await request('report/'+report.report_id);if(alive.current){setReport(d);setMessage('Review saved. This labels geometry only; it does not approve training or a trade.');}
 });
 const latest={};for(const r of report?.reviews||[])latest[r.review_id]=r;
 const shown=(report?.detections||[]).slice(page*10,page*10+10);
 return e('section',{className:'panel',style:{padding:20,marginTop:20}},
  e('h3',null,'Phase 3 research preparation and pattern review'),
  e('p',null,'Use an existing snapshot. Reserve a final period before reviewing patterns. No Dhan downloads, model fitting or orders are started. Up to 1,000 research candles per report.'),
  e('form',{onSubmit:prepare},
   e('label',null,'Snapshot ',e('select',{value:dataset,onChange:ev=>setDataset(ev.target.value),required:true,disabled:busy},
    e('option',{value:''},'Choose saved snapshot'),...datasets.map(d=>e('option',{key:d.dataset_id,value:d.dataset_id},(d.instrument?.symbol||'Snapshot')+' · '+(d.last||'')+' · '+d.dataset_id.slice(0,8))))),
   e('label',null,' Holdout starts (IST) ',e('input',{type:'date',required:true,value:cutoff,onChange:ev=>setCutoff(ev.target.value),disabled:busy})),
   e('button',{disabled:busy,type:'submit'},busy?'Working…':'Prepare research report')),
  e('p',{role:'status'},message),
  e('p',null,'All candles on or after the chosen date remain excluded. Human confirmation is a geometry label, not a prediction of winning trades.'),
  reports.length?e('details',null,e('summary',null,'Saved reports'),...reports.map(r=>e('p',{key:r.report_id},
   e('button',{disabled:busy,onClick:()=>run(()=>open(r.report_id))},'Open '+r.report_id.slice(0,8)),
   ' · '+r.instrument?.symbol+' · holdout '+r.holdout_start))):null,
  report?e('div',null,
   e('p',null,'Status: '+report.status+' · Training allowed: No · Holdout evaluated: No'),
   e('p',null,'Research candles: '+report.research_bars+' · Excluded session rows: '+report.excluded_session_rows),
   e('a',{href:'/api/v1/market-insights/research/report/'+report.report_id,download:'research-'+report.report_id.slice(0,8)+'.json'},'Download report and review history'),
   e('details',null,e('summary',null,'Evidence still required'),e('ul',null,...report.blockers.map((b,i)=>e('li',{key:i},b)))),
   e('p',null,'Pattern detections: '+report.detections.length),
   ...shown.map(d=>e('details',{key:d.review_id,style:{padding:10,borderBottom:'1px solid #bbb'}},
    e('summary',null,d.pattern+' · '+d.direction+' · '+new Date(d.available_at).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})+' · '+(latest[d.review_id]?.verdict||'UNREVIEWED')),
    e('p',null,'Rule score: '+d.score+' (not a win probability). No entry, target or stop is approved.'),
    e('ul',null,...d.context.map((c,i)=>e('li',{key:i},c))),
    e('div',{style:{maxHeight:260,overflow:'auto'}},e('table',null,
     e('thead',null,e('tr',null,...['Time (IST)','Open','High','Low','Close','Volume'].map(x=>e('th',{key:x},x)))),
     e('tbody',null,...(d.chart_bars||[]).map(b=>e('tr',{key:b.time},e('td',null,new Date(b.time).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})),...['open','high','low','close','volume'].map(k=>e('td',{key:k},b[k]))))))),
    e('label',null,'Review reason ',e('input',{value:notes[d.review_id]||'',maxLength:500,onChange:ev=>setNotes(old=>({...old,[d.review_id]:ev.target.value})),disabled:busy})),
    ...['CONFIRM','REJECT','UNSURE'].map(v=>e('button',{key:v,disabled:busy||!(notes[d.review_id]||'').trim(),onClick:()=>review(d.review_id,v)},v)),
    latest[d.review_id]?e('p',null,'Last review: '+latest[d.review_id].note):null)),
   !report.detections.length?e('p',null,'No qualifying geometry was detected in this research window. No labels were invented.'):null,
   e('button',{disabled:busy||page===0,onClick:()=>setPage(p=>p-1)},'Previous'),
   e('button',{disabled:busy||(page+1)*10>=report.detections.length,onClick:()=>setPage(p=>p+1)},'Next')):null);
}
