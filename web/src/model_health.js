import ResearchWorkbench,{request as researchRequest} from './research_workbench.js';
import MultiValidation from './multi_validation.js';
import React,{useEffect,useState,useRef} from 'react';
import {Few,Tools} from './compact.jsx';
const e=React.createElement;
const whole=n=>Number.isFinite(n)?n.toLocaleString('en-IN'):'—';
const risk=n=>Number.isFinite(n)?(n>0?'+':n<0?'−':'')+Math.abs(n).toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2})+' R':'—';
const day=s=>new Date(s+'T00:00:00+05:30').toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',year:'numeric'});

function PatternTests({tests}){
 const [chart,setChart]=useState('daily');
 if(!tests)return e(React.Fragment,null,e('h3',null,'Chart patterns on past data'),e('p',null,'No test record is installed, so no pattern can create entry levels.'));
 const charts=[...new Set(tests.rows.map(r=>r.timeframe))],rows=tests.rows.filter(r=>r.timeframe===chart).sort((a,b)=>(b.trades>=30)-(a.trades>=30)||(b.expectancy_r??-9)-(a.expectancy_r??-9));
 return e('section',{className:'section','aria-label':'Chart patterns on past data'},e('h3',null,'Chart patterns on past data'),
  e('p',null,tests.enabled?whole(tests.enabled)+' of '+whole(tests.rows.length)+' tested pattern, side and chart combinations may create entry levels.':'No pattern passed every test, so entry levels are withheld. Patterns still appear on charts.'),
  e('p',{className:'small muted'},'Patterns with 30 trades or more first. ',whole(tests.stocks),' stocks · ',day(tests.tested_from),' to ',day(tests.tested_to),' · sealed check ',day(tests.holdout_from),' to ',day(tests.holdout_to),'. ',tests.costs,'. R is the amount risked between entry and stop.'),
  e('label',null,'Chart ',e('select',{value:chart,onChange:ev=>setChart(ev.target.value)},charts.map(x=>e('option',{key:x,value:x},x)))),
  e(Few,{rows,first:10,key:chart},few=>e('div',{className:'tablewrap'},e('table',null,e('thead',null,e('tr',null,...['Pattern','Trades','Won','Average after costs','Sealed year','Why not used'].map(x=>e('th',{key:x},x)))),
   e('tbody',null,few.map(r=>e('tr',{key:r.pattern+r.direction},e('td',null,r.pattern,' ',e('b',{className:r.direction==='BUY'?'positive-text':'negative-text'},r.direction)),e('td',null,whole(r.trades)),
    e('td',null,Number.isFinite(r.win_rate)?Math.round(100*r.win_rate)+'%':'—'),e('td',null,risk(r.expectancy_r)),e('td',null,risk(r.holdout_expectancy_r)),
    e('td',{title:r.enabled?'':r.reasons.join('; ')},r.enabled?'Entry levels allowed':r.reasons[0]+(r.reasons.length>1?` (and ${r.reasons.length-1} more)`:'')))))))));
}

export default function ModelHealth({data={}}){
 const [symbol,setSymbol]=useState('RELIANCE'),[days,setDays]=useState(7),[busy,setBusy]=useState(false),[message,setMessage]=useState(''),[datasets,setDatasets]=useState([]);
 const [endDate,setEndDate]=useState('');
 const live=useRef(true);
 useEffect(()=>{live.current=true;return()=>{live.current=false;};},[]);
 useEffect(()=>{setDatasets(data.datasets||[]);},[data]);
 const capture=async event=>{
  event.preventDefault();if(busy)return;setBusy(true);setMessage('Downloading and validating completed 5-minute candles…');
  try{
   const r=await fetch('/api/v1/market-insights/research/capture',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({symbol:symbol.trim(),days:Number(days),...(endDate?{end_date:endDate}:{})})});
   const d=await r.json();if(!r.ok)throw Error(d.error||'Snapshot request failed');
   if(!live.current)return;
   if(d.status==='BUSY'){setMessage(d.message);return;}
   setMessage(`Saved ${d.valid_rows} accepted candles; ${d.quarantined_rows} quarantined. Research only — training blocked.`);
   setDatasets(old=>[d,...old.filter(x=>x.dataset_id!==d.dataset_id)].slice(0,30));
  }catch(ex){if(live.current)setMessage(ex.message);}finally{if(live.current)setBusy(false);}
 };
 const repairSnapshot=async id=>{
  if(busy)return;setBusy(true);setMessage('Comparing fresh 5-minute and 1-minute history. This may take several minutes; do not submit again.');
  try{
   const r=await fetch('/api/v1/market-insights/research/repair',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({dataset_id:id})});
   const d=await r.json();if(!r.ok)throw Error(d.error||'Repair request failed');
   if(!live.current)return;
   if(!d.dataset_id){setMessage(d.message||d.status);return;}
   setDatasets(old=>[d,...old.filter(x=>x.dataset_id!==d.dataset_id)].slice(0,30));
   setMessage('Repair comparison saved: '+d.repair.added_rows+' rows recovered; '+d.repair.remaining_regular_grid_gaps+' regular-grid gaps remain; '+d.repair.conflicts+' conflicts. Original snapshot retained. Training remains blocked.');
  }catch(ex){if(live.current)setMessage(ex.message);}finally{if(live.current)setBusy(false);}
 };
 const history=()=>e('section',{className:'section'},
  e('h3',null,'Save research history'),
  e('p',null,'Select one mapped stock. Saves up to 30 calendar days of completed 5-minute candles. This can run after market close; no training or orders are started.'),
  e('form',{onSubmit:capture},
   e('label',null,'Symbol ',e('input',{value:symbol,onChange:ev=>setSymbol(ev.target.value),maxLength:64,required:true,disabled:busy})),
   e('label',null,' Calendar days ',e('input',{type:'number',min:1,max:30,value:days,onChange:ev=>setDays(ev.target.value),required:true,disabled:busy})),
   e('label',null,' Historical end date (optional) ',e('input',{type:'date',value:endDate,onChange:ev=>setEndDate(ev.target.value),disabled:busy})),
   e('button',{type:'submit',disabled:busy},busy?'Saving…':'Save Dhan snapshot')),
  endDate && e('p',{className:'small'},'Dhan is queried when you save. This snapshot uses a market-data cutoff of 3:40 pm IST on the selected date.'),
  e('p',{role:'status'},message),
  e('h3',null,'Saved snapshots'),
  datasets.length?e('div',{style:{overflowX:'auto'}},e('table',null,
   e('thead',null,e('tr',null,...['Symbol','Accepted','Quarantined','Last candle (IST)','Status'].map(x=>e('th',{key:x},x)))),
   e('tbody',null,datasets.map(d=>e('tr',{key:d.dataset_id,title:d.dataset_id},
    e('td',null,d.instrument?.symbol),e('td',null,d.valid_rows),e('td',null,d.quarantined_rows),
    e('td',null,d.last?new Date(d.last).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'}):'—'),e('td',null,d.status)))))):
    e('p',null,'No saved snapshots yet. A snapshot is created only when you request one.'),
  e('h3',null,'Snapshot readiness — review before training'),
  datasets.map(d=>e('details',{key:d.dataset_id,style:{marginBottom:12}},
   e('summary',null,(d.instrument?.symbol||'Snapshot')+' · '+(d.readiness?.status||'Audit available on next refresh')),
   d.readiness?e('div',null,
    e('p',null,d.readiness.scope),
    e('button',{type:'button',disabled:busy||d.instrument?.segment!=='NSE_EQ',onClick:()=>repairSnapshot(d.dataset_id)},'Verify and repair from Dhan'),
    e('p',null,'Checks up to five affected sessions per request; saves a new version. Unverified CAS tail intervals are excluded from repair. No invented candles or automatic training.'),
    d.repair?e('div',null,
     e('p',null,'Repair result: ',d.repair.outcome,' · Recovered: ',d.repair.added_rows,' · Remaining gaps: ',d.repair.remaining_regular_grid_gaps,' · Conflicts: ',d.repair.conflicts,' · Deferred sessions: ',d.repair.sessions_deferred),
     e('p',{className:'small'},'Parent snapshot: ',d.repair.parent_dataset_id),
     e('ul',null,d.repair.sessions.map(s=>e('li',{key:s.date},s.date+' · added '+s.added+' · conflicts '+s.conflicts+' · '+s.requests.map(r=>r.interval+'m: '+r.status+(r.usable_rows!=null?' ('+r.usable_rows+' usable)':'')).join('; '))))):null,
    e('p',null,'Missing bars in common continuous-session grid: ',d.readiness.missing_in_observed_sessions,' · Training approved: No'),
    e('ul',null,d.readiness.reasons.map((x,i)=>e('li',{key:i},x))),
    e('div',{style:{overflowX:'auto'}},e('table',null,
     e('thead',null,e('tr',null,...['Session','Expected grid range','Present','Missing','Classification'].map(x=>e('th',{key:x},x)))),
     e('tbody',null,d.readiness.sessions.map(s=>e('tr',{key:s.date},
      e('td',null,s.date),e('td',null,s.expected_regular_bars_max>s.expected_regular_bars?s.expected_regular_bars+'–'+s.expected_regular_bars_max:s.expected_regular_bars),e('td',null,s.present),
      e('td',null,s.missing_regular_bars),e('td',null,s.classification))))))):null)),
  );
 const needs=()=>e('section',{className:'section'},
  ['implemented','blocked_by','pending'].map(key=>e('div',{key},
   e('h3',null,{implemented:'Research foundation',blocked_by:'Data acceptance required',pending:'Evidence needed for model approval'}[key]),
   e('ul',null,(data[key]||[]).map(x=>e('li',{key:x},x))))),
  e('p',null,data.fallback||'Deterministic strategies remain unchanged.'));
 return e(React.Fragment,null,e('section',{className:'section','aria-label':'Model status'},e('h3',null,'Model status'),
   e('p',null,data.champion?'Approved model: '+data.champion:'No model is approved, so every signal in the app comes from fixed rules.',' Automatic training is ',data.automatic_training?'on':'off','.')),
  e(PatternTests,{tests:data.pattern_tests}),
  e(Tools,{label:'Research tools:',tools:[['Multi-stock validation',()=>e(MultiValidation,{request:researchRequest})],['Save and check history',history,datasets.length||null],
   ['Pattern review',()=>e(ResearchWorkbench,{datasets,reports:data.research_reports||[]})],['What a model still needs',needs]]}));
}

