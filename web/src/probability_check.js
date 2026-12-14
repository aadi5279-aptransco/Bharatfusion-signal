import {when} from './format.js';
import React,{useState} from 'react';

const h=React.createElement;
const percent=v=>v==null?'—':(100*v).toFixed(1)+'%';
const number=v=>v==null?'—':v.toFixed(3);
const names={model:'Fit the model',calibration:'Calibrate probabilities',reference:'Estimate uncertainty',test:'Test on later dates'};
const PAGE=20;

function bandValue(value,observed=false){
  if(value==null)return '—';
  return h('span',{className:'probability-band'},h('span',{'aria-hidden':'true',className:'probability-track'},
    h('span',{className:observed?'observed':'predicted',style:{width:(100*value)+'%'}})),percent(value));
}

function shortage(check){
  const {settings:s,stages:c}=check;
  switch(check.status){
    case 'NEED_MODEL':
      return c.model.resolved+' of '+s.model_min+' resolved trades for the initial model. '+c.model.profitable+
        ' profitable and '+c.model.nonprofitable+' nonprofitable. At least '+s.min_per_class+' of each are required.';
    case 'NEED_CALIBRATION':
      return c.calibration.resolved+' of '+s.calibration_min+' resolved trades on separate calibration dates. '+
        c.calibration.profitable+' profitable and '+c.calibration.nonprofitable+' nonprofitable. At least '+s.min_per_class+' of each are required.';
    case 'NEED_REFERENCE':
      return c.reference.active_dates+' of '+s.reference_dates+' reference trading dates with attempted trades. These dates set the uncertainty bounds.';
    default:
      return 'The uncertainty bounds are ready. A later test date with a resolved trade is needed to measure accuracy.';
  }
}

function Predictions({rows,Table}){
  const [page,setPage]=useState(0);
  const start=page*PAGE;
  const pageRows=rows.slice(Math.max(0,rows.length-start-PAGE),rows.length-start).reverse();
  return h('details',null,h('summary',null,'Historical trade predictions'),
    h(Table,{heads:['Stock and decision (IST)','Side','Raw probability','Calibrated probability','Possible outcomes','Expected net R','Net R interval','Realised net R'],
      rows:pageRows.map(r=>[r.isin+r.known_at,r.ticker+' · '+when(r.known_at).slice(0,16).replace('T',' '),r.direction,
        percent(r.raw_probability),percent(r.probability),r.outcome_set.length===2?'Both outcomes':
        r.outcome_set.length===0?'Empty set':r.outcome_set[0]==='PROFITABLE'?'Profitable':'Nonprofitable',
        number(r.expected_net_r),r.low_r==null?'Unbounded':number(r.low_r)+' to '+number(r.high_r),
        r.observed_net_r==null?'Unresolved':number(r.observed_net_r)])}),
    rows.length>PAGE&&h('div',{className:'validation-controls'},
      h('button',{disabled:page===0,onClick:()=>setPage(page-1)},'Newer predictions'),
      h('span',null,(start+1)+'–'+Math.min(start+PAGE,rows.length)+' of '+rows.length),
      h('button',{disabled:start+PAGE>=rows.length,onClick:()=>setPage(page+1)},'Older predictions')));
}

export default function ProbabilityCheck({check,Table}){
  if(!check)return h('section',null,h('h4',null,'Probability and uncertainty'),
    h('p',null,'This saved result was created with Phase 3K. Click Run validation to calculate the probability check for the selected reports.'));
  const m=check.metrics;
  return h('section',{className:'probability-check'},
    h('h4',null,'Probability and uncertainty'),
    !m&&h('p',{role:'status'},h('strong',null,'More history needed. '),shortage(check)),
    m&&h('p',null,h('strong',null,'Historical probability results. '),m.resolved+' resolved trades on later dates. '+
      m.unresolved+' unresolved attempts excluded from probability-error measurements.'),
    h('details',{open:!m||undefined},h('summary',null,'Dates and sample sizes'),
      h(Table,{heads:['Stage','Dates used (IST)','Active dates','Resolved','Profitable','Nonprofitable','Unresolved'],
        rows:Object.entries(names).map(([key,name])=>{
          const s=check.stages[key];return [key,name,s.dates.length?s.dates[0]+' to '+s.dates.at(-1):'Waiting',
            s.active_dates,s.resolved,s.profitable,s.nonprofitable,s.unresolved];})}),
      h('p',{className:'small'},check.embargo_dates.length+' trading dates set aside for the 24-hour gaps. All stocks on a date stay together.')),
    !m&&h('p',{className:'small'},'Use Add earlier history above to collect the preceding two weeks for the template stock. Then run validation with both periods selected.'),
    m&&h(React.Fragment,null,
      h(Table,{heads:['Probability estimate','Brier score','Log loss'],rows:
        [['base_rate','Historical profit frequency'],['raw','Original model'],['calibrated','After calibration']]
          .map(([key,label])=>[key,label,number(m.errors[key].brier),number(m.errors[key].log_loss)])}),
      h('p',{className:'small'},'Lower scores indicate smaller probability errors. Profit means a simulated trade finished above zero after costs.'),
      h('details',null,h('summary',null,'Calibration by probability band'),
        h('p',null,'Average absolute calibration gap across bands, weighted by trade count: '+percent(m.calibration_error)+'.'),
        h(Table,{heads:['Probability band','Trades','Mean predicted','Observed profitable'],rows:m.reliability.map((b,i)=>
          [i,Math.round(100*b.low)+'–'+Math.round(100*b.high)+'%',b.count,bandValue(b.mean_probability),bandValue(b.observed_rate,true)])})),
      h('details',null,h('summary',null,'Uncertainty coverage'),
        h('p',null,'Nominal coverage '+percent(check.settings.target_coverage)+'. The outcome set contained the result on '+
          percent(m.class_coverage)+' of resolved trades. The net R interval contained '+percent(m.return_coverage)+'.'),
        h('p',null,'Across '+m.complete_dates+' fully resolved test dates, every outcome was covered on '+percent(m.class_date_coverage)+
          ' of dates and every return on '+percent(m.return_date_coverage)+'. Single-outcome sets occurred on '+percent(m.singleton_rate)+' of resolved trades.'),
        h('p',null,check.limits.net_r_radius==null?'The reference data require an unbounded return interval.':
          'The return interval extends '+number(check.limits.net_r_radius)+' R on either side of each expected return.'),
        h('p',{className:'small'},'A set can include both outcomes. Historical coverage can change as market conditions change.'))),
    check.predictions.length>0&&h(Predictions,{rows:check.predictions,Table}));
}
