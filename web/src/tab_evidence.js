import React,{useEffect,useState} from 'react';
import {testedText} from './patterns.js';

const e=React.createElement;
const value=n=>Number.isFinite(n)?n.toLocaleString('en-IN',{maximumFractionDigits:3}):'—';
const price=n=>Number.isFinite(n)?'₹'+value(n):'—';
const stamp=s=>s&&Number.isFinite(Date.parse(s))?new Date(s).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'})+' IST':'—';
// A source address is shown as its site name, linked, instead of the whole URL.
const src=s=>{if(typeof s!=='string'||!/^https?:\/\//.test(s))return s;try{const u=new URL(s);return e('a',{href:s,target:'_blank',rel:'noopener noreferrer'},u.hostname.replace(/^www\./,''));}catch{return s;}};
const names={india_vix:'India VIX',gift_nifty:'GIFT Nifty futures',fii_net_cr:'FII/FPI net · ₹ crore',dii_net_cr:'DII net · ₹ crore',global_cue:'Global market cue',news:'Market news'};
const riskNames={round_trip_cost_inr:'Dated estimated fees per lot through T1 (₹)',iv_sample_days:'Prior sessions for this contract’s IV',rollover_at:'Rollover observation (IST)',funding_basis:'Funding basis',corporate_action_in_window:'Corporate action reported',fo_ban:'F&O ban reported',relative_strength_pct:'20-session return above NIFTY (%)',atr_stop:'ATR stop (₹)',through:'Holding window through',oi_buildup:'OI regime',rollover_pct:'Rollover (%)',lot_size:'Board lot',margin_per_lot:'Margin or funding per lot (₹)',iv_percentile:'IV percentile',max_pain:'Max pain',pcr:'Put/call OI ratio',expiry:'Expiry',strike:'Strike',theta:'Time decay',max_premium_risk_inr:'Premium at risk per lot (₹)'};

function Facts({data}){
 return e('dl',{className:'tab-facts'},...Object.entries(data).map(([k,v])=>e('div',{key:k},e('dt',null,k),e('dd',null,v))));
}

function ContextInput(){
 const [message,setMessage]=useState('');
 async function upload(ev){
  const file=ev.target.files[0];if(!file)return;
  try{
   if(file.size>2000000)throw Error('Choose a JSON file smaller than 2 MB.');
   const content=JSON.parse(await file.text());
   const res=await fetch('/api/v1/market-insights/tab-context',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(content)});
   const d=await res.json();if(!res.ok)throw Error(d.error||'Import failed');
   setMessage(d.saved+' dated fields saved. The next tab refresh uses eligible observations.');
  }catch(error){setMessage(error.message);}
 }
 return e('details',null,e('summary',null,'Add dated market or risk evidence'),e('p',null,'Use the JSON format in the Phase 4 guide. Each record requires its source and publication time.'),
  e('label',null,'Evidence file ',e('input',{type:'file',accept:'.json,application/json',onChange:upload})),e('p',{'aria-live':'polite'},message));
}

function DealChart({row}){
 const [response,setResponse]=useState(''),[busy,setBusy]=useState(false);
 async function load(){
  setBusy(true);
  try{
   const res=await fetch('/api/v1/market-insights/fii-stock-deals/chart',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({symbol:row.symbol,trade_date:row.trade_date})});
   const d=await res.json();if(!res.ok)throw Error(d.error);
   const ps=d.charts.flatMap(c=>c.patterns||[]);
   setResponse(ps.length?ps.map(p=>p.pattern+' · '+p.direction+' · '+(p.geometry_confirmed?'confirmed':'forming')).join(' / '):'No pattern on that completed session.');
  }catch(err){setResponse(err.message);}finally{setBusy(false);}
 }
 return e('div',null,e('button',{onClick:load,disabled:busy},busy?'Checking…':'Check disclosed session chart'),e('span',{'aria-live':'polite'},' '+response));
}

export function EvidenceCard({r}){
 // A rule score or model probability that does not exist is left out (no model is approved yet): every Pre-Market card
 // used to carry "Rule score —" and "Model probability Unavailable".
 const a=r.ai||{},p=r.levels, facts={'Pattern':r.pattern||r.geometry||'Awaiting chart','Timeframe':r.timeframe||'—'};
 if(Number.isFinite(r.rule_score))facts['Rule score / 100']=value(r.rule_score);
 if(a.probability!=null)facts['Model probability']=value(100*a.probability)+'%'+(a.band?' ('+a.band.map(v=>value(100*v)+'%').join(' – ')+')':'');
 if(p)Object.assign(facts,{'Entry reference':price(p.entry),'SL':price(p.stop),'Target 1':price(p.target1),'Target 2':price(p.target2),'Reward / risk':value(p.rr)});
 return e('article',{className:'tab-card'},e('div',{className:'signal-top'},e('strong',null,r.symbol,' · ',r.direction),e('span',{className:'small'},r.state)),
  e('p',null,r.strategy),e(Facts,{data:facts}),r.tested&&e('p',{className:'small muted'},'Pattern on past data: ',testedText(r.tested)),r.layers?.length>0&&e('ul',{className:'tab-layers','aria-label':'Trap and level check'},...r.layers.map((v,i)=>e('li',{key:i,className:v.tone},(v.tone==='against'?'Caution: ':'Supports: ')+v.text))),e('p',{className:'small muted'},'Chart available ',stamp(r.known_at),r.expires?' · Paper entry window ends '+stamp(r.expires):''),
  e('details',null,e('summary',null,'Why this setup'),e('ul',null,...(r.reasons||[]).map((v,i)=>e('li',{key:i},v))),
    r.holding&&e('p',null,r.holding),e('p',null,a.model?'Model '+a.model:a.status),
    (a.factors||[]).map(([name,score])=>e('p',{key:name},name+' '+value(score))),
    r.risk&&e(Facts,{data:Object.fromEntries(Object.entries(r.risk).filter(([k])=>riskNames[k]).map(([k,v])=>[riskNames[k],typeof v==='number'?value(v):typeof v==='boolean'?(v?'Yes':'No'):v??'Unavailable']))}),
    r.risk?.gap&&e('p',null,'Historical downside opening gap ',value(r.risk.gap.downside_gap_pct),'% at the 5th percentile across ',r.risk.gap.sessions,' sessions.'),
    r.deal_model&&e('p',null,'Same-session model observation · ',stamp(r.deal_model.known),' · ',r.deal_model.direction,' · ',value(100*r.deal_model.probability),'%'),
    r.trade_date&&e(DealChart,{row:r})),
   r.outcome&&e('p',null,r.outcome.status||r.review||'Awaiting outcome',r.outcome.net_r!=null?' · '+value(r.outcome.net_r)+' R after costs':''));
}

function GroupTable({groups}){
 return groups?.length?e('div',{className:'tablewrap'},e('table',null,e('thead',null,e('tr',null,...['Group','Name','Issued','Net outcomes','Win % after costs','Average / expected R','Max drawdown (R)'].map(k=>e('th',{key:k},k)))),
  e('tbody',null,...groups.map(x=>e('tr',{key:x.category+x.name},...[x.category,x.name,x.issued,x.net_resolved,value(x.win_rate_pct),value(x.expectancy_r),value(x.max_drawdown_r)].map((v,i)=>e('td',{key:i},v))))))):null;
}
const titles={dashboard:'Market context and top opportunities','pre-market':'08:00 watchlist evidence','pre-market-live':'Post-open breakout evidence',
 'fii-stock-deals':'Disclosed trades and chart evidence','track-record':'Signal outcomes after costs',positional:'Positional setup evidence',
 'index-options':'Index option setup evidence','fo-stocks':'Stock option setup evidence','swing-trades':'Swing setup evidence',btst:'Overnight setup evidence',
 'btst-closing':'Closing-strength evidence',multibagger:'Base and fundamental evidence',intraday:'Intraday setup evidence',analyse:'Chart and model evidence'};

export default function TabEvidence({info}){
 const [limit,setLimit]=useState(8),[clock,setClock]=useState(Date.now);
 useEffect(()=>{setLimit(8);},[info?.tab]);
 const timed=!![...(info?.items||[]),...(info?.opportunities||[]),...(info?.rows||[])].some(r=>r.expires||r.valid_until);
 useEffect(()=>{if(!timed)return;const id=setInterval(()=>setClock(Date.now()),1000);return()=>clearInterval(id);},[timed]);
 if(!info)return null;
 const rows=[...(info.opportunities||[]),...(info.items||[]),...(info.rows||[])].filter(r=>!r.expires||Date.parse(r.expires)>clock)
   .map(r=>r.valid_until&&Date.parse(r.valid_until)<=clock&&r.levels?{...r,levels:null,state:'Expired · awaiting fresh evidence'}:r);
 const b=info.breadth;
 const title=titles[info.tab]||'Setup evidence';
 // Nothing to show: one line that can still be opened for the model status, instead of a whole empty panel.
 const quiet=!rows.length&&!info.observations&&!b&&!['dashboard','track-record'].includes(info.tab)&&!info.square_off_review&&!info.oi_regimes?.length;
 return e(quiet?'details':'section',{className:'section tab-evidence'+(quiet?' fold':''),'aria-label':title},
  quiet?e('summary',null,e('span',{className:'fold-title'},title),e('span',{className:'fold-hint'},'nothing qualifying right now')):e('h3',null,title),
  (info.model_status||info.status)&&e('p',{className:'small muted'},'Model status · ',String(info.model_status||info.status).replaceAll('_',' ')),
  info.cutoff&&e('p',null,'Information cutoff ',stamp(info.cutoff)),
  // The global cue has no automatic feed since 15 Dec 2026 (only an imported evidence file fills it): an empty one is not
  // shown, instead of an "Unavailable" tile on every tab.
  info.observations&&e(Facts,{data:Object.fromEntries(Object.entries(info.observations).filter(([k,v])=>v||k!=='global_cue').map(([k,v])=>[names[k]||k,v?e('span',{className:typeof v.value==='string'&&v.value.length>36?'fact-long':undefined},typeof v.value==='number'?value(v.value):v.value,e('small',null,stamp(v.asof),' · ',src(v.source))):'Unavailable']))}),
  info.sources&&Object.keys(info.sources).length>0&&e('details',null,e('summary',null,'Market data source status'),...Object.entries(info.sources).map(([s,v])=>e('p',{key:s},s+' · '+v))),
  b&&e('p',null,b.scope,' · ',b.advances,' advances · ',b.declines,' declines · ',b.unchanged,' unchanged · ',stamp(b.asof)),
  info.tab==='dashboard'&&e(ContextInput),
  info.square_off_review&&e('p',{className:'notice warning'},'15:00 IST cash square-off review. Check any open positions.'),
  info.oi_regimes?.length>0&&e('details',null,e('summary',null,'Futures open-interest changes'),...info.oi_regimes.map(r=>e('p',{key:r.symbol},r.symbol,' · ',r.regime,' · ',stamp(r.asof)))),
  info.tab==='track-record'&&e(React.Fragment,null,e('p',null,(info.total||0)+' recorded rule issues. Returns and drawdowns use settled paper fills with dated fees and slippage.'),
    (()=>{const n=(info.groups||[]).filter(g=>g.category==='tab').reduce((a,g)=>a+(g.fees_carried_forward||0),0);
      return n?e('p',{className:'notice small'},n+' settled result'+(n>1?'s use':' uses')+' the fee schedule reviewed to 1 Dec 2026, carried forward because no newer schedule has been reviewed.'):null;})(),
    e(GroupTable,{groups:info.groups}),info.paper_groups?.length>0&&e('h4',null,'Forward-model paper outcomes'),e(GroupTable,{groups:info.paper_groups})),
  rows.length?e('div',{className:'tab-evidence-grid'},...rows.slice(0,limit).map((r,i)=>e(EvidenceCard,{key:[r.symbol,r.strategy,r.known_at,i].join('/'),r}))):
   e('p',{className:'small muted'},info.tab==='track-record'?'Completed observations appear here as signals settle.':'No qualifying evidence in this view yet.'),
  rows.length>limit&&e('button',{onClick:()=>setLimit(limit+20)},'Show more evidence'));
}
