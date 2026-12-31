import {when} from './format.js';
import React from 'react';
const e=React.createElement;
const day=s=>new Date(s+'T00:00:00+05:30').toLocaleDateString('en-IN',{timeZone:'Asia/Kolkata',weekday:'short',day:'numeric',month:'short',year:'numeric'});
export default function DataHealth({data,holidays:h}){
 if(!data)return null;
 const p=data.profile||{},q=data.quota||{},quality=data.quality||{};
 return e('details',{className:'notice data-health'},e('summary',null,e('span',{className:'dot '+(p.status==='VERIFIED RESPONSE'?'green':'amber'),'aria-hidden':'true'}),'Data health · ',p.status||'Not checked',q.quota_warning?' · QUOTA WARNING':''),
 e('p',null,'Data plan: ',p.data_plan||'Unverified',' · Token validity: ',p.token_validity||'Unverified',' · Data validity: ',p.data_validity||'Unverified'),
 p.error?e('p',{role:'alert'},p.error):null,
 e('p',null,'Data requests today: ',q.data_requests||0,' / ',q.data_limit||100000,' · Quote requests: ',q.requests?.quote||0),
 q.last_error?e('p',{role:'alert'},q.last_error):null,
 e('p',null,'Latest candle validation: ',quality.status||'No history checked',' · Latest stored bar: ',when(quality.last_bar)),
 h?e('p',{role:h.known?undefined:'alert'},'Trading holidays ',h.year,': ',h.known?`${h.weekdays} weekdays, NSE’s own list`:'not known yet',h.checked?' · checked '+when(h.checked):'',h.next?` · next: ${day(h.next.date)} (${h.next.name})`:'',h.next_year?` · ${h.year+1} is loaded too`:'',h.error?' · '+h.error:''):null,
 e('p',null,'Instrument master: ',data.master?.status||'Not loaded'),
 e('p',null,data.adjustment_status),e('p',null,q.quota_scope),e('p',null,data.live_validation));
}
