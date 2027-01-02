import React,{useEffect,useState} from 'react';
import {testedText} from './patterns.js';
import {Few,Tools} from './compact.jsx';

const e=React.createElement;
const short=(n,d)=>Number.isFinite(n)?(n<0?'−':'')+Math.abs(n).toLocaleString('en-IN',{maximumFractionDigits:d}):'—';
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

export function ContextInput(){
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
 return e('section',{className:'section'},e('h3',null,'Add dated market or risk evidence'),e('p',null,'Use the JSON format in the Phase 4 guide. Each record requires its source and publication time.'),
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

const titles={dashboard:'Top opportunities','pre-market':'Premarket watchlist evidence','pre-market-live':'Post-open breakout evidence',
 'fii-stock-deals':'Disclosed trades and chart evidence',positional:'Positional setup evidence',
 'index-options':'Index option setup evidence','fo-stocks':'Stock option setup evidence','swing-trades':'Swing setup evidence',btst:'Overnight setup evidence',
 'btst-closing':'Closing-strength evidence',multibagger:'Base and fundamental evidence',intraday:'Intraday setup evidence',analyse:'Chart and model evidence'};

// How many setups of a tab are worth opening: shown on its button. None: the button is not there.
export function evidenceCount(info){
 if(!info)return 0;
 const now=Date.now();
 return [...(info.opportunities||[]),...(info.items||[]),...(info.rows||[])].filter(r=>!r.expires||Date.parse(r.expires)>now).length;
}

/** Dashboard: only the market figures that were received; a missing one is left out, not shown as an empty tile. */
export function MarketFigures({info}){
 const o=info?.observations||{},b=info?.breadth,facts={};
 for(const k of ['fii_net_cr','dii_net_cr','gift_nifty','india_vix'])if(o[k])facts[names[k]]=e('span',{className:k.endsWith('_cr')?(o[k].value>0?'positive-text':'negative-text'):undefined},typeof o[k].value==='number'?value(o[k].value):o[k].value,e('small',null,stamp(o[k].asof)));
 if(b)facts['NIFTY 500 shares up · down']=e('span',null,b.advances+' · '+b.declines,e('small',null,stamp(b.asof)));
 return Object.keys(facts).length?e(Facts,{data:facts}):null;
}

const tabNames={'index-options':'Index Options','pre-market-live':'Pre-Market, live from 09:30','fo-stocks':'F&O Stocks',intraday:'Intraday',btst:'BTST','btst-closing':'BTST closing strength','swing-trades':'Swing Trades',positional:'Positional',multibagger:'Multibagger',analyse:'Analyse'};

/** Track Record: four figures and one line a tab; patterns and the single trades open on demand. */
export function TrackSummary({info}){
 const groups=info?.groups||[],all=groups.find(g=>g.category==='model'),tabs=groups.filter(g=>g.category==='tab'),patterns=groups.filter(g=>g.category==='pattern'&&g.net_resolved);
 const carried=tabs.reduce((a,g)=>a+(g.fees_carried_forward||0),0),rows=info?.rows||[];
 if(!info)return e('p',{className:'muted'},'Loading…');
 const table=(label,list,name)=>e('div',{className:'tablewrap'},e('table',{'aria-label':label},e('thead',null,e('tr',null,...[label,'Signals','Settled','Won','Average result','Worst fall'].map(k=>e('th',{key:k},k)))),
  e('tbody',null,...list.map(x=>e('tr',{key:x.name},...[name(x),x.issued,x.net_resolved,x.net_resolved?short(x.win_rate_pct,0)+'%':'—',x.net_resolved?e('span',{className:x.expectancy_r>0?'positive-text':'negative-text'},short(x.expectancy_r,2)+' R'):'—',x.net_resolved?short(x.max_drawdown_r,1)+' R':'—'].map((v,i)=>e('td',{key:i},v)))))));
 return e(React.Fragment,null,e('section',{className:'section','aria-label':'Signal outcomes after costs'},e('h3',null,'What the signals made after costs'),
   e(Facts,{data:{'Signals given':info.total||0,'Settled':all?.net_resolved??0,'Won':all?.net_resolved?short(all.win_rate_pct,0)+'%':'—',
    'Average result':all?.net_resolved?e('span',{className:all.expectancy_r>0?'positive-text':'negative-text'},short(all.expectancy_r,2)+' R'):'—'}}),
   tabs.length?table('Tab',tabs,x=>tabNames[x.name]||x.name):e('p',{className:'empty'},'Completed observations appear here as signals settle.'),
   e('p',{className:'small muted'},'Paper results after fees and slippage. R is the amount risked between entry and stop. Open signals are not counted.',carried?` ${carried} results use the fee schedule reviewed to 1 Dec 2026.`:'')),
  e(Tools,{label:'Look closer:',tools:[patterns.length?['By pattern',()=>e('section',{className:'section'},table('Pattern',patterns.slice().sort((a,b)=>b.expectancy_r-a.expectancy_r),x=>x.name)),patterns.length]:null,
   info.paper_groups?.length?['Forward-model paper outcomes',()=>e('section',{className:'section'},table('Model',info.paper_groups,x=>x.name)),info.paper_groups.length]:null,
   rows.length?['Single signals',()=>e(Few,{rows,first:6},few=>e('div',{className:'tab-evidence-grid'},...few.map((r,i)=>e(EvidenceCard,{key:[r.symbol,r.strategy,r.known_at,i].join('/'),r})))),rows.length]:null]}));
}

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
 const quiet=!rows.length&&!info.observations&&!b;
 return e(quiet?'details':'section',{className:'section tab-evidence'+(quiet?' fold':''),'aria-label':title},
  quiet?e('summary',null,e('span',{className:'fold-title'},title),e('span',{className:'fold-hint'},'nothing qualifying right now')):e('h3',null,title),
  (info.model_status||info.status)&&e('p',{className:'small muted'},'Model status · ',String(info.model_status||info.status).replaceAll('_',' ')),
  info.cutoff&&e('p',null,'Information cutoff ',stamp(info.cutoff)),
  // The global cue has no automatic feed since 15 Dec 2026 (only an imported evidence file fills it): an empty one is not
  // shown, instead of an "Unavailable" tile on every tab.
  info.observations&&e(Facts,{data:Object.fromEntries(Object.entries(info.observations).filter(([k,v])=>v||k!=='global_cue').map(([k,v])=>[names[k]||k,v?e('span',{className:typeof v.value==='string'&&v.value.length>36?'fact-long':undefined},typeof v.value==='number'?value(v.value):v.value,e('small',null,stamp(v.asof),' · ',src(v.source))):'Unavailable']))}),
  info.sources&&Object.keys(info.sources).length>0&&e('details',null,e('summary',null,'Market data source status'),...Object.entries(info.sources).map(([s,v])=>e('p',{key:s},s+' · '+v))),
  b&&e('p',null,b.scope,' · ',b.advances,' advances · ',b.declines,' declines · ',b.unchanged,' unchanged · ',stamp(b.asof)),
  rows.length?e('div',{className:'tab-evidence-grid'},...rows.slice(0,limit).map((r,i)=>e(EvidenceCard,{key:[r.symbol,r.strategy,r.known_at,i].join('/'),r}))):
   e('p',{className:'small muted'},'No qualifying evidence in this view yet.'),
  rows.length>limit&&e('button',{onClick:()=>setLimit(limit+20)},'Show more evidence'));
}
