import React,{useEffect,useRef,useState} from 'react';
import ProbabilityCheck from './probability_check.js';

const h=React.createElement;
const ModelLab=React.lazy(()=>import('./model_lab.js'));
const money=new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'});
const cash=v=>v==null?'—':money.format(v);
const risk=v=>v==null?'—':v.toFixed(3)+' R';
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const jobKey='bharatsignal.multiStockJob';
function remember(id){
  try{if(id)sessionStorage.setItem(jobKey,id);else sessionStorage.removeItem(jobKey);}catch{}
}
function remembered(){try{return sessionStorage.getItem(jobKey);}catch{return null;}}
function resultsPath(study,receipt){return 'validation/'+study+'/'+receipt;}

function Table({heads,rows}){
  return h('div',{className:'validation-scroll'},h('table',null,
    h('thead',null,h('tr',null,...heads.map(k=>h('th',{key:k,scope:'col'},k)))),
    h('tbody',null,...rows.map(([key,...cells])=>h('tr',{key},...cells.map((cell,i)=>h(i?'td':'th',
      i?{key:i}:{key:i,scope:'row'},cell)))))));
}

function Summary({data}){
  const r=data.validation,f=r.walk_forward,last=f.warmup.at(-1);
  return h('div',{className:'validation-results'},
    h('h4',null,r.scope==='SINGLE_STOCK'?'Single-stock result':'Multi-stock result'),
    data.inputs_changed && h('p',{role:'status'},'Saved inputs have changed. '+data.reason),
    h('p',null,r.securities+' stock'+(r.securities===1?'':'s')+' · '+r.unique_dates+' trading dates · '+
      r.stock_sessions+' stock sessions · '+r.pooled.trades+' completed trades.'),
    h('p',null,'Combined net '+cash(r.pooled.net_inr)+' · Mean per trade '+risk(r.pooled.mean_net_r)+
      ' · End-of-day drawdown '+cash(r.pooled.end_of_day_drawdown_inr)+'.'),
    h(Table,{heads:['Stock','Period','Trades','Unresolved','Net after costs','Mean net R','Net without this stock'],
      rows:r.by_stock.map(s=>[s.isin,s.ticker,s.first+' to '+s.last,s.trades,s.unresolved,cash(s.net_inr),
                               risk(s.mean_net_r),cash(s.net_without_stock_inr)])}),
    h('p',{className:'small'},'Stock simulations use 100 shares per original trade. Combined rupees assume each stock can take its own trades.'),
    h(ProbabilityCheck,{key:r.receipt_id,check:r.probability_check,Table}),
    h('h4',null,'Walk-forward validation'),
    f.folds.length?h(React.Fragment,null,
      h('p',null,f.folds.length+' historical folds · '+f.tested_dates+' tested dates. Rules '+cash(f.rules.net_inr)+
        ' · Logistic filter '+cash(f.logistic.net_inr)+' on the same dates.'),
      h(Table,{heads:['Test dates','Earlier labels','Earlier unresolved excluded','Rules · net','Filter · net','Filter · trades'],
        rows:f.folds.map(x=>[x.test_days[0],x.test_days[0]+' to '+x.test_days.at(-1),x.earlier.resolved,
                             x.earlier.unresolved_excluded,cash(x.rules.net_inr),cash(x.logistic.net_inr),x.logistic.trades])})):
      h('p',null,'Insufficient earlier trades for a walk-forward test. '+(last?'At the last test date, '+last.resolved+
        ' earlier labels were eligible ('+last.profitable+' profitable, '+last.nonprofitable+' nonprofitable). ':'')+
        'The filter needs '+f.min_labels+' resolved earlier trades, including '+f.min_per_class+' in each group.'),
    h('p',{className:'small'},'All stocks on a date stay together. A 24-hour embargo separates earlier labels from the first test open. Each fit is used on up to five later trading dates and then discarded.'),
    h('details',null,h('summary',null,'Daily results and stress tests'),
      h(Table,{heads:['Date (IST)','Stocks present','Trades','Unresolved','Net after costs'],rows:r.by_date.map(d=>
        [d.date,d.date,d.securities,d.trades,d.unresolved,cash(d.net_inr)])}),
      h(Table,{heads:['Scenario','Trades','Unresolved','Stocks outside lot size','Net after costs','Mean net R'],
        rows:r.scenarios.map(s=>[s.key,s.title,s.trades,s.unresolved,s.incompatible_stocks,cash(s.net_inr),risk(s.mean_net_r)])})),
    h('details',null,h('summary',null,'Coverage and source reports'),
      h('p',null,'Duplicate stock sessions removed: '+r.duplicate_stock_sessions_removed+'. Reserved dates excluded: '+
        (Object.keys(r.protected_dates).join(', ')||'none within these research windows')+'. Equal-stock mean: '+risk(r.pooled.equal_stock_mean_r)+'.'),
      h('ul',null,...r.members.map(m=>h('li',{key:m.report_id},m.ticker+' · '+m.report_id.slice(0,8)+' · '+
        m.used_days.length+' dates used · holdout '+m.holdout_start.slice(0,10))))),
    h('a',{href:'/api/v1/market-insights/research/'+resultsPath(r.report_id,r.receipt_id),
           download:'validation-'+r.receipt_id.slice(0,8)+'.json'},'Download validation report'));
}

function Workspace({request}){
  const [catalog,setCatalog]=useState({reports:[],saved:[]}),[selected,choose]=useState([]);
  const [template,setTemplate]=useState(''),[symbol,setSymbol]=useState('');
  const [busy,setBusy]=useState(true),[message,setMessage]=useState('Loading saved reports…'),[shown,show]=useState(null);
  const mounted=useRef(false),locked=useRef(false);
  function live(){if(!mounted.current)throw Error('View closed.');}
  async function reload(){
    const data=await request('validation');live();setCatalog(data);
    setTemplate(old=>data.reports.some(r=>r.report_id===old)?old:
      (data.reports.find(r=>r.stress_id)||data.reports[0])?.report_id||'');
    return data;
  }
  async function open(study,receipt){
    const data=await request(resultsPath(study,receipt));live();show(data);
    choose(data.validation.members.map(m=>m.report_id));
  }
  async function watch(id){
    remember(id);
    let failures=0;
    for(;;){
      live();
      let job;
      try{job=await request('validation/jobs/'+id);failures=0;}
      catch(e){live();if(e.status===404)remember(null);
        if(e.status===404||++failures>=3)throw e;
        setMessage('Reconnecting to validation…');await wait(1500);continue;}
      live();setMessage(job.stage);
      if(job.status==='READY'){
        remember(null);await reload();await open(job.study_id,job.receipt_id);return;
      }
      if(job.status==='FAILED'){remember(null);throw Error(job.error);}
      await wait(800);
    }
  }
  useEffect(()=>{
    mounted.current=true;
    (async()=>{
      const data=await reload();
      if(data.active_job||remembered())await watch(data.active_job?.job_id||remembered());
      else{
        const ready=data.reports.filter(r=>r.stress_id);
        if(ready.length===1)choose([ready[0].report_id]);
        setMessage('');
      }
    })().catch(e=>{if(mounted.current)setMessage(e.message);}).finally(()=>{if(mounted.current)setBusy(false);});
    return ()=>{mounted.current=false;};
  },[request]);
  async function act(fn){
    if(busy||locked.current)return;
    locked.current=true;setBusy(true);setMessage('');
    try{await fn();}
    catch(e){if(mounted.current){setMessage(e.message);try{await reload();}catch{}}}
    finally{locked.current=false;if(mounted.current)setBusy(false);}
  }
  async function verify(id,label){
    const path='report/'+id+'/';
    live();setMessage('Checking saved inputs for '+label+'…');
    const previous=await request(path+'benchmarks');live();
    let comparison=previous.comparison;
    if(!comparison||previous.inputs_changed){
      const params={reference_report_id:comparison?.reference_report_id||null};
      comparison=await request(path+'benchmarks',params);live();
      if(comparison.status!=='COMPARISON_SAVED'){
        const dates=[...(comparison.needed||[]),...(comparison.blocked_replays||[])];
        if(!dates.length)throw Error((comparison.issues||[]).join(' ')||'Historical evidence needs review.');
        for(const [i,item] of dates.entries()){
          live();setMessage(label+' · verifying '+item.date+' ('+(i+1)+' of '+dates.length+')');
          const replay=await request('report/'+item.report_id+'/outcomes',{date:item.date});
          if(replay.status!=='REPLAY_COMPLETE')throw Error(label+' · '+item.date+' · '+(replay.issues||[]).join(' '));
        }
        live();comparison=await request(path+'benchmarks',params);
        if(comparison.status!=='COMPARISON_SAVED')throw Error((comparison.issues||[]).join(' ')||'Recheck the saved benchmark.');
      }
    }
    live();const prior=await request(path+'stress');live();
    if(prior.stress_report?.benchmark_id===comparison.receipt_id&&!prior.inputs_changed)return;
    setMessage('Preparing stress tests for '+label+'…');
    await request(path+'stress',{benchmark_id:comparison.receipt_id});
  }
  const picked=catalog.reports.filter(r=>selected.includes(r.report_id));
  function run(){
    return act(async()=>{
      show(null);const job=await request('validation',{reports:picked.map(r=>({report_id:r.report_id,stress_id:r.stress_id}))});
      live();await watch(job.job_id);
    });
  }
  function add(previous=false){
    return act(async()=>{
      const name=previous?(catalog.reports.find(r=>r.report_id===template)?.symbol||'Stock'):symbol.trim();
      setMessage(previous?'Fetching the preceding two weeks for '+name+'…':'Fetching '+name+' for the template dates…');
      const body=previous?{report_id:template,period:'previous'}:{report_id:template,symbol:name};
      const capture=await request('validation/capture',body);live();
      if(capture.status==='BUSY')throw Error(capture.message);
      let id=capture.existing_report_id;
      if(!id){
        let job=await request('prepare',{dataset_id:capture.dataset_id,holdout_start:capture.holdout_start},true);
        while(job.status!=='READY'){
          live();if(job.status==='FAILED')throw Error(job.error);
          setMessage(name+' · '+job.stage+' · '+(job.completed_bars||0)+' candles processed');
          await wait(800);live();job=await request('jobs/'+job.job_id);
        }
        id=job.report_id;
      }
      live();await reload();choose(old=>[...new Set([...old,template,id])]);show(null);
      await verify(id,capture.symbol);await reload();live();setSymbol('');
      if(previous)setTemplate(id);
      setMessage(capture.symbol+' is ready. '+(previous?'The earlier window ends '+capture.holdout_start.slice(0,10)+'. ':'')+
        'Click Run validation to include the selected reports.');
    });
  }
  return h('div',null,
    h('p',null,'Select saved research reports to compare stocks or periods. The calculation uses verified local replays.'),
    catalog.reports.length?h('div',{className:'validation-picker'},...catalog.reports.map(r=>h('label',{key:r.report_id},
      h('input',{type:'checkbox',disabled:busy,checked:selected.includes(r.report_id),onChange:e=>{
        const checked=e.target.checked;choose(old=>checked?[...old,r.report_id]:old.filter(x=>x!==r.report_id));show(null);
      }}),' '+r.symbol+' · '+r.report_id.slice(0,8)+' · holdout '+r.holdout_start.slice(0,10)+' · '+
        (r.stress_id?'Stress test saved':'Needs verification')))):
      !busy&&h('p',null,'Prepare your first equity report under Save research history and Research preparation below.'),
    h('div',{className:'validation-controls'},
      h('button',{disabled:busy||!picked.length||picked.some(r=>!r.stress_id),onClick:run},'Run validation'),
      h('button',{disabled:busy||!picked.length,onClick:()=>act(async()=>{
        for(const r of picked)await verify(r.report_id,r.symbol);
        await reload();setMessage('Selected reports are ready.');
      })},'Verify selected reports'),
      h('button',{disabled:busy,onClick:()=>act(async()=>{const data=await reload();if(data.active_job)await watch(data.active_job.job_id);})},'Refresh report list')),
    catalog.reports.length>0&&h('form',{className:'validation-controls',onSubmit:e=>{e.preventDefault();add();}},
      h('label',null,'Date template ',h('select',{disabled:busy,value:template,onChange:e=>setTemplate(e.target.value)},
        ...catalog.reports.map(r=>h('option',{key:r.report_id,value:r.report_id},r.symbol+' · '+r.report_id.slice(0,8)+' · holdout '+r.holdout_start.slice(0,10))))),
      h('label',null,'Additional stock ',h('input',{value:symbol,maxLength:64,disabled:busy,onChange:e=>setSymbol(e.target.value),placeholder:'NSE symbol'})),
      h('button',{disabled:busy||!template||!symbol.trim(),type:'submit'},'Add and verify stock'),
      h('button',{disabled:busy||!template,type:'button',onClick:()=>add(true)},'Add earlier history')),
    message&&h('p',{role:'status'},message),
    catalog.saved.length>0&&h('details',null,h('summary',null,'Saved validation reports'),
      ...catalog.saved.map(r=>h('p',{key:r.receipt_id},h('button',{disabled:busy,onClick:()=>act(()=>open(r.report_id,r.receipt_id))},
        'Open validation '+r.receipt_id.slice(0,8)),' · source window ends '+r.session_date))),
    h(React.Suspense,{fallback:h('p',{role:'status'},'Loading model experiments…')},h(ModelLab,{request,selected:picked})),
    shown&&h(Summary,{data:shown}));
}

export default function MultiValidation({request}){
  const [loaded,load]=useState(false);
  return h('details',{className:'validation-panel',onToggle:e=>{if(e.currentTarget.open)load(true);}},
    h('summary',null,'Multi-stock validation'),loaded&&h(Workspace,{request}));
}
