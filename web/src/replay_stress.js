import React, {useEffect, useRef, useState} from 'react';

const h = React.createElement;
const rupees = new Intl.NumberFormat('en-IN', {style:'currency', currency:'INR'});
const cash = value => value == null ? '—' : rupees.format(value);
const risk = value => value == null ? '—' : value.toFixed(2)+' R';
const labels = {
  UNSUPPORTED_FILL:'fill outside candle range', OPERATING_RANGE_REVIEW:'operating range needs review',
  QUARANTINED_LIQUIDITY:'insufficient execution liquidity', PENDING:'pending fill',
  REJECTED_CAPACITY:'exceeds the volume limit', POSITION_OVERLAP:'another position is open',
  AFTER_ENTRY_WINDOW:'past the entry window', OPPOSITE_SIGNALS:'conflicting directions'
};

function Table({head, rows}) {
  return h('div',{style:{overflowX:'auto'}},h('table',null,
    h('thead',null,h('tr',null,...head.map(col=>h('th',{key:col,scope:'col'},col)))),
    h('tbody',null,...rows.map(([name,...values])=>h('tr',{key:name},
      h('th',{scope:'row'},name),...values.map((value,i)=>h('td',{key:i},value)))))));
}

function StressResults({report}) {
  const [dimension,setDimension]=useState('direction');
  const top=report.top_five_percent;
  const base=report.scenarios[0];
  const groups=report.resolved_breakdowns[dimension];
  return h(React.Fragment,null,
    h('p',null,report.ticker+' · '+report.days[0]+' to '+report.session_date+' · '+report.days.length+
      ' sessions · '+base.trades+' completed original trades.'),
    h(Table,{head:['Scenario','Completed trades','Unresolved','Net after charges','Mean net R','Max realised drawdown'],
      rows:report.scenarios.map(s=>[s.title,s.trades??'—',
        s.status==='LOT_INCOMPATIBLE'?'Quantity outside board lot':s.unresolved,
        cash(s.net_inr),risk(s.mean_net_r),cash(s.max_drawdown_inr)])}),
    h('p',null,'An unresolved fill makes the full-period net and drawdown unavailable. R measures the result per unit of initial stop risk.'),
    h('p',null,top.status==='CALCULATED'
      ? 'After removing the top 5% by net R ('+top.removed+' of '+base.trades+' trades), the remaining net is '+cash(top.net_inr)+'.'
      : top.reason),
    h('details',null,h('summary',null,'Session results and concentration'),
      h(Table,{head:['Session (IST)','Completed trades','Net after charges','Net excluding this session'],
        rows:report.sessions.map(s=>[s.date,s.trades,cash(s.net_inr),cash(s.net_without_day_inr)])})),
    h('details',null,h('summary',null,'Gains and losses on completed trades'),
      h('label',null,'Group results by ',h('select',{value:dimension,onChange:e=>setDimension(e.target.value)},
        ...Object.entries({direction:'Direction',exit:'Exit reason',patterns:'Pattern combination',year:'Year'})
          .map(([key,label])=>h('option',{value:key,key},label)))),
      groups.length?h(Table,{head:['Group','Trades','Profitable','Gross','Estimated charges','Net'],
        rows:groups.map(s=>[s.group,s.trades,s.wins,cash(s.gross_inr),cash(s.fees_inr),cash(s.net_inr)])})
        :h('p',null,'No completed trades in this period.')),
    h('details',null,h('summary',null,'Execution assumptions and skipped signals'),
      h('p',null,'All presets use the original decisions. Slippage changes the simulated fills, size changes liquidity participation, and the delayed entry keeps the original signal’s ATR and volume. Doubled charges scale the fees on each simulated fill. Drawdown uses closed trades.'),
      h(Table,{head:['Scenario','Skipped or unresolved signals'],
        rows:report.scenarios.map(s=>[s.title,s.status==='LOT_INCOMPATIBLE'?'Board lot on '+s.affected_dates.join(', '):
          Object.entries(s.counts).filter(([k])=>k!=='RESOLVED').map(([k,n])=>n+' '+(labels[k]||k)).join(' · ')||'None'])})));
}

export default function ReplayStress({reportId,benchmarkId,request}) {
  const path='report/'+reportId+'/stress';
  const [report,setReport]=useState(null);
  const [busy,setBusy]=useState(true);
  const [message,setMessage]=useState('');
  const active=useRef(false);
  useEffect(()=>{
    let current=true;
    active.current=true;
    request(path).then(data=>{
      if(!current)return;
      if(data.stress_report?.benchmark_id===benchmarkId && !data.inputs_changed)
        setReport(data.stress_report);
      else if(data.stress_report)setMessage('The saved stress test uses older inputs. Run it again for this comparison.');
    }).catch(e=>{if(current)setMessage(e.message);}).finally(()=>{if(current)setBusy(false);});
    return ()=>{current=false;active.current=false;};
  },[path,benchmarkId,request]);
  async function run(){
    if(busy)return;
    setBusy(true);setMessage('Replaying fixed scenarios using saved candles…');setReport(null);
    try{
      const result=await request(path,{benchmark_id:benchmarkId});
      if(active.current){setReport(result);setMessage('Stress test saved.');}
    }catch(e){if(active.current)setMessage(e.message);}
    finally{if(active.current)setBusy(false);}
  }
  return h('section',null,h('h4',null,'Rule stress test'),
    h('p',null,'Test costs, fills, stop and target distances, and order size on the saved evaluation period.'),
    h('button',{type:'button',disabled:busy,onClick:run},'Run stress tests'),
    message && h('p',{role:'status'},message),
    report && h(React.Fragment,null,h(StressResults,{report}),
      h('a',{href:'/api/v1/market-insights/research/'+path+'?receipt='+report.receipt_id,
             download:'stress-'+reportId.slice(0,8)+'.json'},'Download stress report')));
}
