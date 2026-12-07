import React,{useEffect,useRef,useState} from 'react';
const h=React.createElement;
const words=s=>s.replaceAll('_',' ');
const hash='REPLACE_WITH_REVIEWED_DOCUMENT_SHA256';
const url='https://REPLACE-WITH-DATED-SOURCE';
const fees=Object.fromEntries(['brokerage_rate','brokerage_cap','brokerage_flat','stt_buy','stt_sell','exchange','sebi','stamp_buy','ipft','gst','delivery_sell_fee'].map(k=>[k,'ENTER_DOCUMENTED_VALUE']));
const stamp='YYYY-MM-DDTHH:MM:SS+05:30';
const examples={
  history:{from:'YYYY-MM-DD',through:'YYYY-MM-DD',intervals:[5,1440],instruments:[{
    id:'DHAN_SECURITY_ID',symbol:'EXCHANGE_SYMBOL',ticker:'EXCHANGE_SYMBOL',segment:'NSE_EQ',instrument:'EQUITY',
    listed_from:'YYYY-MM-DD',listed_until:'YYYY-MM-DD',known_at:stamp,source:url,source_hash:hash}]},
  context:[{isin:'EXCHANGE_ISIN',as_of:stamp,published_at:stamp,expires_at:stamp,source:url,source_hash:hash,
    fields:{sector:'ENTER_SECTOR',cap_group:'Large'}}],
  tariff:{first:'YYYY-MM-DD',last:'YYYY-MM-DD',sources:[{url,sha256:hash}],intraday:fees,delivery:fees},
  contract:{chunk:'SAVED_CANDLE_RECEIPT_FROM_MANIFEST',date:'YYYY-MM-DD',rules:{
    product:'OPTIDX',published_at:stamp,source:url,source_hash:hash,tick:'ENTER_RUPEES',lot:'ENTER_UNITS',
    volume_unit:'UNITS',opening:'09:15',session_close:'HH:MM',exit_by:'HH:MM',lower:'ENTER_PRICE',upper:'ENTER_PRICE',
    margin_buy_per_lot:'ENTER_RUPEES',margin_sell_per_lot:'ENTER_RUPEES',capital:'ENTER_PAPER_CAPITAL',eligible:'ENTER_TRUE_OR_FALSE',fees}}
};
examples.mapping={date:'YYYY-MM-DD',instrument:{id:'FIXED_DHAN_SECURITY_ID',symbol:'EXACT_CONTRACT_NAME',
  segment:'NSE_FNO',ticker:'UNDERLYING_TICKER',underlying:'UNDERLYING_ID',instrument:'OPTIDX',strike:'NUMERIC_STRIKE',
  side:'CE',expiry:'YYYY-MM-DD',listed_from:'YYYY-MM-DD',listed_until:'YYYY-MM-DD',known_at:stamp,source:url,source_hash:hash},
  rules:{...examples.contract.rules,capital:1000000}};
examples.calendar={year:'CALENDAR_YEAR',holidays:['YYYY-MM-DD'],published_at:stamp,source:url,source_hash:hash};
export function Template({kind,label}){
 return h('a',{href:'data:application/json;charset=utf-8,'+encodeURIComponent(JSON.stringify(examples[kind],null,2)),
   download:kind+'-template.json'},label||'Download JSON template');
}

export default function ContractResearch({id,request}){
 const [status,setStatus]=useState(''),[busy,setBusy]=useState(false),[recent,setRecent]=useState([]),[experiment,setStudy]=useState(null);
 const alive=useRef(true),working=useRef(false),loaded=useRef(false);
 const base='lab/history/'+id;
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 async function read(){
   const [catalog,record]=await Promise.all([request(base+'/contracts'),request(base+'/contract-study')]);
   if(alive.current){setRecent(catalog.saved);setStudy(record.experiment);}
   return record.job;
 }
 async function wait(job){
   while(alive.current&&job?.status==='RUNNING'){
     setStatus(job.stage);
     await new Promise(r=>setTimeout(r,1000));
     if(!alive.current)return;
     job=await request('lab/contract-jobs/'+job.job_id);
   }
   if(job?.status==='FAILED')throw Error(job.error);
   if(alive.current)await read();
 }
 async function act(fn){
   if(working.current)return;
   working.current=true;setBusy(true);
   try{await fn();}catch(e){if(alive.current)setStatus(e.message);}
   finally{working.current=false;if(alive.current)setBusy(false);}
 }
 return h('details',{onToggle:e=>{
   if(e.currentTarget.open&&!loaded.current){loaded.current=true;act(async()=>{const job=await read();if(job)await wait(job);});}
 }},h('summary',null,'Fixed futures and options research'),
   h('p',null,'Choose five-minute candles for one fixed contract. The replay checks the archived identity, lot and price range. Use the dated eligibility, margin and product fees that applied before the session opened.'),
   h(Template,{kind:'contract'}),' ',
   h('label',null,'Dated contract replay ',h('input',{type:'file',accept:'.json',disabled:busy,onChange:e=>{
     const file=e.target.files[0];if(!file)return;act(async()=>{
       if(file.size>65536)throw Error('Choose one dated replay file under 64 KB.');
       const result=await request(base+'/contracts',JSON.parse(await file.text()));
       if(alive.current)setStatus(words(result.status)+(result.issues.length?' · '+result.issues.join(' '):' · '+result.resolved+' resolved paper trades'));
       await read();
     });
   }})),h('p',{role:'status'},status),
   ...recent.slice(0,12).map(r=>h('p',{key:r.receipt_id},h('a',{href:'/api/v1/market-insights/'+base+'/contracts/'+r.report_id+'/'+r.receipt_id,
     download:'contract-'+r.receipt_id.slice(0,8)+'.json'},r.session_date+' · Download contract replay '+r.receipt_id.slice(0,8)))),
   recent.length>0&&h('button',{disabled:busy,onClick:()=>act(async()=>{await wait(await request(base+'/contract-study',{}));if(alive.current)setStatus('Contract comparison saved.');})},'Compare contract models'),
   experiment&&h('p',null,words(experiment.status)+' · '+experiment.dates.length+' development dates · '+experiment.resolved+' labels · ',
     h('a',{href:'/api/v1/market-insights/'+base+'/contract-study/'+experiment.receipt_id,download:'contract-models-'+experiment.receipt_id.slice(0,8)+'.json'},'Download contract experiment')));
}
