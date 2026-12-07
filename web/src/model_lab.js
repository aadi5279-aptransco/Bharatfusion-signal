import React,{useEffect,useRef,useState} from 'react';
import ContractResearch,{Template} from './contract_research.js';
const h=React.createElement;
const number=(n,d=3)=>Number.isFinite(n)?n.toLocaleString('en-IN',{maximumFractionDigits:d}):'Insufficient evidence';
const pct=n=>Number.isFinite(n)?number(n*100,2)+'%':'Insufficient evidence';
const words=s=>String(s).replaceAll('_',' ');
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));

export default function ModelLab({request,selected}){
  const [opened,setOpen]=useState(false),[catalog,setCatalog]=useState(null),[report,setReport]=useState(null);
  const [message,setMessage]=useState(''),[busy,setBusy]=useState(false);
  const [plan,setPlan]=useState(''),[frames,setFrames]=useState(['5m','15m','1h']);
  const alive=useRef(true),lock=useRef(false);
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
  async function reload(){
    const c=await request('lab');
    if(alive.current)setCatalog(c);
    return c;
  }
  async function read(study,key){
    const r=await request('lab/'+study+'/'+key);
    if(alive.current)setReport(r.experiment);
  }
  async function watch(job,portfolio=false){
    while(alive.current && job.status==='RUNNING'){
      setMessage(job.stage);await pause(1000);
      if(!alive.current)return;
      job=await request((portfolio?'lab/portfolio/jobs/':'lab/jobs/')+job.job_id);
    }
    if(!alive.current)return;
    if(job.status==='FAILED')throw Error(job.error);
    await read(job.study_id,job.receipt_id);await reload();
    if(alive.current)setMessage('Experiment saved.');
  }
  async function act(fn){
    if(lock.current)return;
    lock.current=true;setBusy(true);setMessage('');
    try{await fn();}catch(e){if(alive.current)setMessage(e.message);}
    finally{lock.current=false;if(alive.current)setBusy(false);}
  }
  function refresh(){return act(async()=>{const c=await reload();if(c.portfolio_job)await watch(c.portfolio_job,true);else if(c.active_job)await watch(c.active_job);});}
  function upload(label,kind,path){
    return h('p',null,h(Template,{kind,label:'Download '+label.toLowerCase()+' template'}),' ',h('label',null,label+' ',h('input',{type:'file',accept:'.json',disabled:busy,onChange:e=>{
      const file=e.target.files[0];if(!file)return;act(async()=>{if(file.size>65536)throw Error('Choose a JSON file under 64 KB.');
        const r=await request(path,JSON.parse(await file.text()));await reload();setMessage(words(r.status)+(r.date?' · '+r.date+' · '+r.sleeve:''));});
    }})));
  }
  function change(action){
    return act(async()=>{await request('lab/'+report.report_id+'/'+report.receipt_id+'/'+action,{});await reload();});
  }
  const active=catalog?.latest_freeze;
  const f=catalog?.forward;
  const list=catalog?.saved||[];
  const reportUrl=report?'/api/v1/market-insights/research/lab/'+report.report_id+'/'+report.receipt_id:'';
  return h('details',{className:'alpha-lab',onToggle:e=>{
    if(e.currentTarget.open&&!opened){setOpen(true);refresh();}
  }},
    h('summary',null,'Phase 3 model experiments'),
    opened&&h('div',null,
      h('p',null,'Use the verified stock reports selected above. The result is saved on this computer.'),
      h('div',{className:'validation-controls'},
        h('button',{disabled:busy||!selected.length||selected.some(r=>!r.stress_id),onClick:()=>act(async()=>{
          const reports=selected.map(r=>({report_id:r.report_id,stress_id:r.stress_id}));
          await watch(await request('lab',{reports}));
        })},'Run model experiment'),
        h('button',{disabled:busy,onClick:refresh},'Refresh model status')),
      h('p',{role:'status'},message),
      h('details',null,h('summary',null,'Shared portfolio · cash and F&O'),
        h('p',null,'Use the selected cash reports above and optionally add a fixed-contract plan. All setups share ₹10 lakh of paper capital. Entries and exits use five-minute trades within the dated session.'),
        h('label',null,'Fixed-contract history ',h('select',{value:plan,disabled:busy,onChange:e=>setPlan(e.target.value)},
          h('option',{value:''},'Cash reports only'),...(catalog?.history||[]).filter(r=>r.fixed_contracts).map(r=>h('option',{key:r.id,value:r.id},r.id.slice(0,12)+' · '+r.status)))),
        h('fieldset',null,h('legend',null,'Chart intervals'),...['5m','15m','1h','daily','weekly','monthly'].map(f=>h('button',{type:'button',key:f,disabled:busy,'aria-pressed':frames.includes(f),
          onClick:()=>setFrames(frames.includes(f)?frames.filter(x=>x!==f):[...frames,f])},(frames.includes(f)?'✓ ':'')+f))),
        h('button',{disabled:busy||!frames.length||(!plan&&!selected.length)||selected.some(r=>!r.stress_id),onClick:()=>act(async()=>{
          const reports=selected.map(r=>({report_id:r.report_id,stress_id:r.stress_id}));
          await watch(await request('lab/portfolio',{reports,plan:plan||null,frames}),true);
        })},'Run shared portfolio'),
        upload('Dated exchange calendar','calendar','lab/portfolio/calendar'),
        ...[...new Set([catalog?.program,active].filter(r=>r?.book_version&&Object.values(r.securities).some(i=>i.segment==='NSE_FNO')).map(r=>r.receipt))].map(k=>
          h('div',{key:k},h('p',null,'File the exact eligible contract before 09:15 IST for portfolio '+k.slice(0,10)+'.'),
            catalog.mappings?.[k]&&h('p',null,catalog.mappings[k].day+' · '+(catalog.mappings[k].missing.length?
              (catalog.mappings[k].deadline_passed?'Deadline passed for ':'Awaiting ')+catalog.mappings[k].missing.join(', '):'All contract mappings recorded.')),
            upload('Pre-open contract mapping','mapping','lab/portfolio/'+k+'/mapping')))),
      list.length>0&&h('label',null,'Saved experiment ',h('select',{value:report?.receipt_id||'',disabled:busy,onChange:e=>{
        const r=list.find(x=>x.receipt_id===e.target.value);if(r)act(()=>read(r.report_id,r.receipt_id));
      }},h('option',{value:''},'Choose a result'),...list.map(r=>h('option',{key:r.receipt_id,value:r.receipt_id},r.session_date+' · '+r.receipt_id.slice(0,10))))),
      report&&h('section',{'aria-label':'Model experiment result'},
        h('h4',null,words(report.status)),
        h('p',null,report.research_dates.length+' development dates · '+report.resolved_labels+' resolved candidate labels · '+report.scope),
        report.blockers.length>0&&h('ul',null,...report.blockers.map(x=>h('li',{key:x},words(x)))),
        report.selection?.winner&&h('p',null,'Highest historical return · '+report.selection.winner+' · Deflated Sharpe probability '+pct(report.selection.deflated_sharpe)+' · Estimated overfitting probability '+pct(report.selection.pbo?.probability)),
        report.selection?.mean_daily_return&&h('table',null,h('thead',null,h('tr',null,h('th',null,'Comparison'),h('th',null,'Mean daily return'))),
          h('tbody',null,...Object.entries(report.selection.mean_daily_return).map(([k,v])=>h('tr',{key:k},h('td',null,words(k)),h('td',null,pct(v)))))),
        !!report.failures.length&&h('details',null,h('summary',null,'Results by pattern, regime and year'),h('ul',null,...report.failures.map(r=>h('li',{key:r.group},r.group+' · '+r.trades+' trades · '+number(r.mean_net_r)+' R')))),
        h('p',null,h('a',{href:reportUrl,download:'alpha-'+report.receipt_id.slice(0,8)+'.json'},'Download model experiment')),
        catalog?.program?.receipt===report.receipt_id?
          h('button',{disabled:busy,onClick:()=>change('pause')},'Pause after-close research'):
          h('button',{disabled:busy,onClick:()=>change('enrol')},report.book_version?'Enable after-close portfolio research':'Enable after-close research for these stocks'),
        report.status==='READY_FOR_FORWARD'&&h('button',{disabled:busy,onClick:()=>change('freeze')},'Freeze for forward observation'),
        report.receipt_id===active?.receipt&&f?.eligible&&h('button',{disabled:busy,onClick:()=>change('promote')},'Promote evaluated model'),
        report.receipt_id===catalog?.champion&&h('button',{disabled:busy,onClick:()=>change('rollback')},'Roll back model')),
      catalog?.calendar_available===false&&(catalog.program||active)&&h('p',{role:'status'},'The research scheduler is waiting for the current exchange holiday file. Check INSIGHTS_HOLIDAY_FILE in your application settings.'),
      (catalog?.recent_research||[]).map(r=>h('p',{key:r.id},r.day+' · '+(r.kind==='INGEST'?words(r.body.chunks?.status||'Dhan history archived'):r.kind==='DELAYED'?r.body.stage+' delayed · '+r.body.reason:words(r.body.status)))),
      h('h4',null,'Forward observation'),
      h('p',null,active?'Holdout starts '+active.holdout_start+' · Paper starts '+active.paper_start+' · Paper ends '+active.paper_end:'No frozen candidate. Live tabs use the deterministic strategies.'),
      catalog?.fallback_reason&&h('p',null,catalog.fallback_reason),
      f&&h('p',null,'Complete holdout dates '+f.holdout.complete_dates+' · Complete paper dates '+f.paper.complete_dates+' · Paper drawdown '+number(f.paper.drawdown_r)+' R'),
      f?.holdout.sealed&&h('p',null,'Holdout results open after the paper evaluation ends.'),
      !!f?.paper.calibration?.length&&h('table',null,h('caption',null,'Paper calibration by probability band'),h('thead',null,h('tr',null,...['Band','Predictions','Mean forecast','Realised success'].map(k=>h('th',{key:k},k)))),
        h('tbody',null,...f.paper.calibration.map(b=>h('tr',{key:b.bin},...[(20*b.bin)+'–'+(20*(b.bin+1))+'%',b.trades,pct(b.predicted),pct(b.realised)].map((v,j)=>h('td',{key:j},v)))))),
      !!f?.paper.failure_groups?.length&&h('details',null,h('summary',null,'Recurring paper losses'),h('ul',null,...f.paper.failure_groups.map((r,i)=>h('li',{key:i},r.pattern+' · '+r.regime+' · '+r.direction+' · '+r.trades+' observations · mean '+number(r.mean_r)+' R')))),
      (()=>{const last=catalog?.observations?.find(r=>r.kind==='ISSUED'&&r.body.decision);if(!last)return null;
        const d=last.body.decision,p=d.estimate;return h('div',null,h('h4',null,'Last forward prediction'),
          h('p',null,last.body.instrument.ticker+' · '+d.raw.direction+' · '+d.raw.patterns.join(', ')+' · rule score '+d.raw.rule_score+' · '+p.regime),
          h('p',null,'Estimated success '+pct(p.probability)+' · band '+p.probability_band.map(pct).join(' – ')+' · expected '+number(p.expected_net_r)+' R · conservative '+number(p.score_r)+' R · '+d.quantity+' paper shares'),
          h('p',null,p.factors.map(([name,v])=>name+' '+number(v)).join(' · ')));})(),
      h('details',null,h('summary',null,'Historical data and market context'),
        h('p',null,'Import a dated history plan for Dhan collection, or upload point-in-time context for model features and sector limits.'),
        ...[['History plan','lab/history','history'],['Market context','lab/context','context']].map(([label,path,kind])=>h('div',{key:path},h(Template,{kind,label:'Download '+label.toLowerCase()+' template'}),' ',h('label',null,label+' ',h('input',{
          type:'file',accept:'.json',disabled:busy,onChange:e=>{
            const file=e.target.files[0];if(!file)return;act(async()=>{if(file.size>2000000)throw Error('Choose a JSON file smaller than 2 MB.');
              const r=await request(path,JSON.parse(await file.text()));await reload();setMessage(r.id?'History plan '+r.id.slice(0,10)+' · '+r.status:'Context saved.');});
          }})))),
        ...(catalog?.history||[]).map(r=>h('div',{key:r.id},h('p',null,r.status+' · '+r.stage+' · '+r.saved+' saved · '+r.failed+' failed'),
          r.issues?.map((v,i)=>h('p',{key:i},v)),h('a',{href:'/api/v1/market-insights/research/lab/history/'+r.id+'/manifest',download:'history-'+r.id.slice(0,8)+'.json'},'Download collection manifest'),
          r.fixed_contracts&&h(ContractResearch,{id:r.id,request})))),
      h('details',null,h('summary',null,'Register a dated cash fee schedule'),
        h('p',null,'Select your reviewed JSON fee schedule to cover an additional historical or forward period.'),
        h(Template,{kind:'tariff'}),' ',
        h('input',{type:'file',accept:'.json',disabled:busy,'aria-label':'Dated cash fee schedule',onChange:e=>{
          const file=e.target.files[0];if(!file)return;
          act(async()=>{if(file.size>65536)throw Error('Choose a schedule under 64 KB.');const r=await request('lab/tariff',JSON.parse(await file.text()));setMessage('Saved tariff '+r.receipt_id.slice(0,10));});
        }}))));
}
