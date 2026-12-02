import React, {useEffect, useRef, useState} from 'react';
import ReplayStress from './replay_stress.js';

const h=React.createElement;
const money=x=>x==null?'—':new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'}).format(x);
const percent=x=>x==null?'—':x.toFixed(2)+'%';
const range=(values,format=money)=>values[0]===null?'—':values[0]===values[1]?format(values[0]):format(values[0])+' to '+format(values[1]);
const logisticText={
  EARLIER_REPORT_REQUIRED:'Select an earlier report to test the logistic filter.',
  MORE_REFERENCE_OUTCOMES_NEEDED:'The logistic filter needs 40 completed earlier trades, including at least five profitable and five nonprofitable examples.',
  INCOMPLETE_REFERENCE_OUTCOMES:'The earlier period contains unresolved trades.'
};

function Results({r}) {
  const rand=r.random, model=r.logistic;
  const rows=[
    ['Shared pattern rules',r.rule.trades,money(r.rule.net_inr),percent(r.rule.return_pct),r.rule.unresolved+' unresolved'],
    ['Random entries',rand.median_trades,range(rand.median_net_bounds_inr),range(rand.median_return_bounds_pct,percent),'Median across '+rand.paths+' paths · '+rand.complete_paths+' complete'],
    ['Buy and hold · '+r.ticker,r.passive.status==='SIMULATED'?1:'—',money(r.passive.net_inr),percent(r.passive.return_pct),r.passive.reason||'100 shares held over the evaluation period'],
    ['Logistic filter',model.trades??'—',money(model.net_inr),percent(model.return_pct),logisticText[model.status]||'Fitted on '+model.usable_labels+' earlier trades']
  ];
  return h('div',null,
    h('p',null,(r.mode==='SEPARATE_HISTORICAL_PERIOD'?'Separate historical period':'Single-report diagnostic')+' · '+r.days[0]+' to '+r.session_date+' · '+r.days.length+' evaluated sessions.'),
    r.reference_rule && h('p',null,'Earlier reference '+r.reference_report_id.slice(0,8)+' · '+r.reference_days[0]+' to '+r.reference_days.at(-1)+' · '+r.reference_rule.trades+' rule trades · '+money(r.reference_rule.net_inr)+' net.'),
    h('div',{style:{overflowX:'auto'}},h('table',null,
      h('thead',null,h('tr',null,...['Benchmark','Simulated trades','Net after costs','Return on reference value','Coverage'].map(v=>h('th',{scope:'col',key:v},v)))),
      h('tbody',null,...rows.map(row=>h('tr',{key:row[0]},...row.map((v,i)=>h('td',{key:i},v))))))),
    rand.unresolved_outcomes>0 && h('p',null,rand.unresolved_outcomes+' random outcomes could not be resolved from the candles. '+(rand.median_net_bounds_inr[0]==null?'The full-sample median is unavailable.':'The range accounts for missing path outcomes.')),
    h('p',null,r.nifty.status==='PRICE_INDEX'?'Nifty 50 price index · '+percent(r.nifty.return_pct)+' from the first session open to the last session close.':'Nifty 50 reference unavailable.'),
    r.clipped_capture_dates.length>0 && h('p',null,'Partial capture dates excluded: '+r.clipped_capture_dates.join(', ')),
    h('details',null,h('summary',null,'Method and source records'),
      h('p',null,'Stock returns use the same starting reference value of '+money(r.reference_notional_inr)+'. Mean net R for completed rule trades: '+(r.rule.mean_net_r?.toFixed(2)??'—')+'.'),
      h('p',null,'All stock strategies use 100 shares. Each random path schedules two attempts per day and uses the same exits, liquidity rules, slippage and charges as the rule replay. Missing path outcomes widen the median range.'),
      h('p',null,'The passive position buys at 9:20 am and exits at 3:05 pm IST on the last date. An overnight holding uses the published delivery tariff. Nifty is a gross market reference.'),
      r.logistic.fit_performed && h('p',null,'The fixed logistic comparison uses an earlier sample and a 24-hour embargo. Its coefficients are discarded after the comparison.'),
      ...[r.action_window,...r.nifty.sources].map((s,i)=>h('p',{key:i},h('a',{href:s.url,target:'_blank',rel:'noreferrer'},i?'NSE index record '+(s.date||i):'NSE corporate actions'),s.reason?' · '+s.reason:''))));
}

export default function ResearchBenchmarks({reportId,request}){
  const [reference,setReference]=useState('');
  const [options,setOptions]=useState([]);
  const [result,setResult]=useState(null);
  const [stale,setStale]=useState(false);
  const [needed,setNeeded]=useState([]);
  const [issues,setIssues]=useState([]);
  const [busy,setBusy]=useState(true);
  const [message,setMessage]=useState('');
  const active=useRef(false);
  const path='report/'+reportId+'/benchmarks';
  useEffect(()=>{
    let current=true;active.current=true;
    request(path).then(s=>{
      if(!current)return;
      setOptions(s.references);
      if(s.comparison){
        setResult(s.comparison);
        setStale(s.inputs_changed);
        setReference(s.comparison.reference_report_id||'');
        if(s.inputs_changed)setMessage('Saved inputs changed. Run the comparison again.');
      }
    }).catch(e=>{if(current)setMessage(e.message);}).finally(()=>{if(current)setBusy(false);});
    return ()=>{current=false;active.current=false;};
  },[path,request]);
  async function compare(prepare){
    if(busy)return;
    setBusy(true);setResult(null);setIssues([]);setMessage('Comparing saved sessions…');
    try{
      if(prepare){
        for(let i=0;i<needed.length;i++){
          if(!active.current)return;
          const pending=needed[i];
          setMessage('Preparing replay '+(i+1)+' of '+needed.length+' · '+pending.date);
          const replay=await request('report/'+pending.report_id+'/outcomes',{date:pending.date});
          if(replay.status!=='REPLAY_COMPLETE')throw Error(pending.date+' · '+(replay.issues||[]).join(' '));
          if(active.current)setNeeded(needed.slice(i+1));
        }
      }
      if(!active.current)return;
      const r=await request(path,{reference_report_id:reference||null});
      if(!active.current)return;
      setNeeded(r.needed||[]);setIssues(r.issues||[]);
      if(r.status==='COMPARISON_SAVED'){setResult(r);setStale(false);setMessage('Comparison saved.');}
      else setMessage(r.status==='REPLAY_INPUTS_NEEDED'?'Verified replays required for '+r.needed.map(x=>x.date).join(', '):'Comparison blocked.');
    }catch(e){if(active.current)setMessage(e.message);}
    finally{if(active.current)setBusy(false);}
  }
  return h('section',null,h('h4',null,'Historical benchmark comparison'),
    h('label',null,'Earlier reference report (optional) ',h('select',{disabled:busy,value:reference,onChange:e=>{
      setReference(e.target.value);setResult(null);setNeeded([]);setIssues([]);setMessage('');
    }},h('option',{value:''},'This report only'),...options.map(o=>h('option',{value:o.report_id,key:o.report_id},o.symbol+' · '+o.report_id.slice(0,8)+' · holdout '+o.holdout_start.slice(0,10))))),
    h('button',{type:'button',disabled:busy,onClick:()=>compare(false)},'Compare benchmarks'),
    needed.length>0 && issues.length===0 && h('button',{type:'button',disabled:busy,onClick:()=>compare(true)},'Prepare missing replays and compare'),
    message && h('p',{role:'status'},message), ...issues.map((v,i)=>h('p',{key:i},v)),
    result && h(React.Fragment,null,h(Results,{r:result}),
      h('a',{href:'/api/v1/market-insights/research/'+path+'?download=1&receipt='+result.receipt_id,download:'benchmarks-'+reportId.slice(0,8)+'.json'},'Download benchmark comparison'),
      !stale && h(ReplayStress,{key:result.receipt_id,reportId,benchmarkId:result.receipt_id,request})));
}
