import {when} from './format.js';
import ResearchBenchmarks from './research_benchmarks.js';
import SessionEvidence from './session_evidence.js';
import React,{useState,useRef,useEffect} from 'react';
const e=React.createElement;
const pendingKey = 'bharatsignal.research.prepareJob';
function storedJob() {
 try {
  const id = sessionStorage.getItem(pendingKey);
  return id && /^[a-f0-9]{32}$/.test(id) ? id : '';
 } catch { return ''; }
}
function rememberJob(id) {
 try {
  if (id) sessionStorage.setItem(pendingKey, id);
  else sessionStorage.removeItem(pendingKey);
 } catch { /* Polling still works when browser storage is disabled. */ }
}
export async function request(path, body, asyncPrepare = false) {
 const controller = new AbortController();
 const sourceRequest=body && (path.endsWith('/outcomes') || path.endsWith('/benchmarks') || path==='validation/capture');
 const savedResult=path.startsWith('report/') || /^validation\/[a-f0-9]{64}\/[a-f0-9]{64}$/.test(path);
 const waitMs = sourceRequest ? 180000 : savedResult ? 60000 : 15000;
 const timer = setTimeout(() => controller.abort(), waitMs);
 const options = {signal: controller.signal, cache: 'no-store'};
 if (body) {
  options.method = 'POST';
  options.headers = {'Content-Type': 'application/json'};
  if (asyncPrepare) options.headers.Prefer = 'respond-async';
  options.body = JSON.stringify(body);
 }
 try {
  const response = await fetch('/api/v1/market-insights/research/' + path, options);
  if (!response.headers.get('content-type')?.includes('application/json')) {
   throw Error('The server returned a page. Restart the updated application and refresh Model Health.');
  }
  const data = await response.json();
  if (!response.ok) {
   const error = Error(data.error || 'Research request failed.');
   error.status = response.status;
   throw error;
  }
  return data;
 } catch (error) {
  if (error.name === 'AbortError') throw Error('The local server took too long to respond.');
  throw error;
 } finally { clearTimeout(timer); }
}
export default function ResearchWorkbench({datasets=[],reports=[]}){
 const [dataset,setDataset]=useState(''),[cutoff,setCutoff]=useState(''),[busy,setBusy]=useState(false),[message,setMessage]=useState(''),[report,setReport]=useState(null),[notes,setNotes]=useState({}),[page,setPage]=useState(0);
 const [jobId,setJobId]=useState(storedJob),[job,setJob]=useState(null);
 const [paused,setPaused]=useState(false),[pollAttempt,setPollAttempt]=useState(0);
 const working = busy || Boolean(jobId);
 const alive=useRef(true);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 useEffect(() => {
  if (!jobId) return;
  let cancelled = false, timer, failures = 0;
  const finish = () => {
   rememberJob('');
   setJobId('');
   setJob(null);
   setPaused(false);
  };
  async function poll() {
   try {
    const state = await request('jobs/' + jobId);
    if (cancelled) return;
    setJob(state);
    setDataset(state.dataset_id);
    setCutoff(state.holdout_start.slice(0,10));
    if (state.status === 'FAILED') {
     setMessage(state.error || 'Research preparation failed. Please retry.');
     finish();
    } else if (state.status === 'READY') {
     const saved = await request('report/' + state.report_id);
     if (cancelled) return;
     setReport(saved);
     setNotes({});
     setPage(0);
     setMessage('Report ready. ' + saved.research_bars + ' research candles and ' + saved.detections.length + ' pattern detections.');
     finish();
    } else {
     setMessage(state.status === 'QUEUED' ? 'Queued for the research worker.' : state.stage + '…');
     failures = 0;
     timer = setTimeout(poll, 1000);
    }
   } catch (error) {
    if (cancelled) return;
    if (error.status === 404 || error.status === 403) {
     setMessage(error.message);
     finish();
    } else if (++failures < 3) {
     setMessage('Reconnecting to the research report…');
     timer = setTimeout(poll, 1500);
    } else {
     setPaused(true);
     setMessage(error.message + ' Use Check report status to reconnect.');
    }
   }
  }
  setPaused(false);
  poll();
  return () => { cancelled = true; clearTimeout(timer); };
 }, [jobId, pollAttempt]);
 async function run(action){
  if(working)return;setBusy(true);setMessage('Contacting the local server…');
  try{await action();}catch(ex){if(alive.current)setMessage(ex.message);}finally{if(alive.current)setBusy(false);}
 }
 async function open(id){const d=await request('report/'+id);if(alive.current){setReport(d);setPage(0);setNotes({});setMessage('Saved research report opened. No training or orders.');}}
 const prepare=event=>{event.preventDefault();run(async()=>{
  const d=await request('prepare',{dataset_id:dataset,holdout_start:cutoff+'T00:00:00+05:30'},true);
  if(d.job_id){
   rememberJob(d.job_id);
   if(alive.current){setReport(null);setJob(d);setJobId(d.job_id);setMessage(d.stage);}
  }else if(alive.current && d.status==='PREPARED_RESEARCH_ONLY'){
   setReport(d);setPage(0);setNotes({});setMessage('Report ready.');
  }else if(alive.current){
   setMessage(d.status==='BUSY'?'This server still uses the old market-scan lock. Restart the updated application.':'Unexpected research response. Refresh Model Health.');
  }
 });};
 const review=(id,verdict)=>run(async()=>{
  await request('review',{report_id:report.report_id,review_id:id,verdict,note:notes[id]||''});
  const d=await request('report/'+report.report_id);if(alive.current){setReport(d);setMessage('Review saved. This labels geometry only; it does not approve training or a trade.');}
 });
 const latest={};for(const r of report?.reviews||[])latest[r.review_id]=r;
 const shown=(report?.detections||[]).slice(page*10,page*10+10);
 const savedReports = report && !reports.some(r => r.report_id === report.report_id) ? [report, ...reports] : reports;
 return e('section',{className:'panel',style:{padding:20,marginTop:20}},
  e('h3',null,'Phase 3 research preparation and pattern review'),
  e('p',null,'Use an existing snapshot. Reserve a final period before reviewing patterns. No Dhan downloads, model fitting or orders are started. Up to 1,000 research candles per report.'),
  e('form',{onSubmit:prepare},
   e('label',null,'Snapshot ',e('select',{value:dataset,onChange:ev=>setDataset(ev.target.value),required:true,disabled:working},
    e('option',{value:''},'Choose saved snapshot'),...datasets.map(d=>e('option',{key:d.dataset_id,value:d.dataset_id},(d.instrument?.symbol||'Snapshot')+' · '+when(d.last,'')+' · '+d.dataset_id.slice(0,8))))),
   e('label',null,' Holdout starts (IST) ',e('input',{type:'date',required:true,value:cutoff,onChange:ev=>setCutoff(ev.target.value),disabled:working})),
   e('button',{disabled:working,type:'submit'},'Prepare research report')),
  e('p',{role:'status'},message),
  job && job.total_bars>0?e('div',null,
   e('progress',{value:job.completed_bars,max:job.total_bars,'aria-label':'Research candles processed'}),
   ' '+job.completed_bars+' of '+job.total_bars+' candles processed'):null,
  paused?e('button',{type:'button',onClick:()=>setPollAttempt(n=>n+1)},'Check report status'):null,
  e('p',null,'All candles on or after the chosen date remain excluded. Human confirmation is a geometry label, not a prediction of winning trades.'),
  savedReports.length?e('details',null,e('summary',null,'Saved reports'),...savedReports.map(r=>e('p',{key:r.report_id},
   e('button',{disabled:working,onClick:()=>run(()=>open(r.report_id))},'Open '+r.report_id.slice(0,8)),
   ' · '+r.instrument?.symbol+' · holdout '+when(r.holdout_start)))):null,
  report?e('div',null,
   e('p',null,'Status: '+report.status+' · Training allowed: No · Holdout evaluated: No'),
   e('p',null,'Research candles: '+report.research_bars+' · Excluded session rows: '+report.excluded_session_rows),
   e('a',{href:'/api/v1/market-insights/research/report/'+report.report_id,download:'research-'+report.report_id.slice(0,8)+'.json'},'Download report and review history'),
   e(SessionEvidence,{key:report.report_id,report,request}),
   e(ResearchBenchmarks,{key:'bench-'+report.report_id,reportId:report.report_id,request}),
   e('details',null,e('summary',null,'Evidence still required'),e('ul',null,...report.blockers.map((b,i)=>e('li',{key:i},b)))),
   e('p',null,'Pattern detections: '+report.detections.length+' across '+new Set(report.detections.map(d=>d.available_at)).size+
     ' candle closes · '+new Set((report.reviews||[]).map(r=>r.review_id)).size+' detections reviewed'),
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
