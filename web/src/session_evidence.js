import React, {useEffect, useRef, useState} from 'react';
const e = React.createElement;
const descriptions = {
 BOUNDS_AGREE: 'Saved highs, lows and volume fit within the exchange daily totals.',
 BOUNDS_CONFLICT: 'The saved candles conflict with the exchange daily totals.',
 IDENTITY_UNVERIFIED: 'The dated cash identity could not be verified.',
 IDENTITY_CONFLICT: 'The saved identity conflicts with the dated cash record.',
 TRADED_STOCK_FUTURE: 'NSE recorded a trade in a stock future for this underlying.',
 NO_TRADED_FUTURE_FOUND: 'The NSE file contains no matching traded stock future. Eligibility is undetermined.',
 EX_DATE_REVIEW: 'NSE lists a corporate action with this ex-date. Review the adjustment.',
 NO_RECORD_RETURNED: 'The dated corporate-action query returned no records.',
 UNAVAILABLE: 'Source unavailable.',
 WAITING_FOR_CASH_IDENTITY: 'Requires a matched dated cash identity.'
};

function Check({label, result}) {
 return e('div',null,
  e('strong',null,label+' '), descriptions[result.status] || result.status,
  result.reason ? e('p',null,result.reason) : null,
  result.identity_match ? e('p',null,result.ticker+' · '+result.isin+' · '+result.identity_match) : null,
  result.daily_volume != null ? e('p',null,'Exchange low ₹'+result.daily_low+' · high ₹'+result.daily_high+' · volume '+result.daily_volume.toLocaleString('en-IN')) : null,
  ...(result.issues||[]).map(issue=>e('p',{key:issue},issue)),
  result.expiries?.length ? e('p',null,'Matching expiries '+result.expiries.join(', ')) : null,
  ...(result.events||[]).map((event,i)=>e('p',{key:i},event.ex_date+' · '+event.purpose)),
  result.url ? e('details',null,e('summary',null,'Source record'),
   e('a',{href:result.url,target:'_blank',rel:'noreferrer'},'NSE source'),
   result.sha256 ? e('p',{style:{overflowWrap:'anywhere'}},'SHA-256 '+result.sha256) : null) : null);
}

export default function SessionEvidence({report, request}) {
 const days = report.audit.sessions.filter(s=>s.present>0 && s.classification!=='HOLIDAY_DATA_CONFLICT' && s.date<report.holdout_start.slice(0,10)).map(s=>s.date);
 const [day,setDay] = useState(days[0]||'');
 const [receipts,setReceipts] = useState([]);
 const [busy,setBusy] = useState(true);
 const [message,setMessage] = useState('');
 const mounted = useRef(false);
 const path = 'report/'+report.report_id+'/evidence';
 useEffect(()=>{
  let current=true;
  mounted.current=true;
  request(path).then(d=>{if(current)setReceipts(d.sessions);})
   .catch(err=>{if(current)setMessage(err.message);})
   .finally(()=>{if(current)setBusy(false);});
  return ()=>{current=false;mounted.current=false;};
 },[path,request]);
 async function verify(ev){
  ev.preventDefault();
  if(busy||!day)return;
  setBusy(true);
  setMessage('Fetching the dated NSE records…');
  try{
   const receipt = await request(path,{date:day});
   if(mounted.current){
    setReceipts(old=>[...old.filter(r=>r.session_date!==day),receipt]);
    setMessage('Check saved for '+day+'.');
   }
  }catch(error){if(mounted.current)setMessage(error.message);}
  finally{if(mounted.current)setBusy(false);}
 }
 const receipt=receipts.find(r=>r.session_date===day);
 return e('section',null,
  e('h4',null,'Historical data verification'),
  e('p',null,'Compare one research session with NSE records. The daily figures can include auction activity. Missing records and corporate actions need review.'),
  e('form',{onSubmit:verify},
   e('label',null,'Research session (IST) ',e('select',{value:day,disabled:busy||!days.length,onChange:ev=>{setDay(ev.target.value);setMessage('');}},
     ...days.map(d=>e('option',{value:d,key:d},d)))),
   e('button',{disabled:busy||!day,type:'submit'},'Check NSE records')),
  e('p',{role:'status'},message),
  receipt ? e('div',null,
   e('p',null,'Checked '+new Date(receipt.checked_at).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})+' IST · '+receipt.bars.count+' saved candles'),
   e('p',null,'Saved low ₹'+receipt.bars.low+' · high ₹'+receipt.bars.high+' · volume '+receipt.bars.volume.toLocaleString('en-IN')),
   e(Check,{label:'Cash-market bounds.',result:receipt.cash}),
   e(Check,{label:'Dated derivatives evidence.',result:receipt.stock_futures}),
   e(Check,{label:'Corporate actions.',result:receipt.corporate_actions}),
   e('p',null,'Retrospective research only. CAS flags, trade permissions and price adjustments still require separate evidence.')) : null);
}
