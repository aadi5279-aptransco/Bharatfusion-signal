import React, {useEffect, useRef, useState} from 'react';
const h = React.createElement;
const money = value => value == null ? '—' : new Intl.NumberFormat('en-IN', {style:'currency', currency:'INR'}).format(value);
const clock = iso => !iso ? '—' : new Date(iso).toLocaleTimeString('en-IN', {timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'});
const reasons = {
  AFTER_ENTRY_WINDOW:'After intraday cutoff', OPPOSITE_SIGNALS:'Conflicting directions',
  POSITION_OVERLAP:'Earlier position open', REJECTED_CAPACITY:'Volume limit',
  QUARANTINED_LIQUIDITY:'Liquidity or price limit', OPERATING_RANGE_REVIEW:'Fill outside operating range',
  UNSUPPORTED_FILL:'Fill outside candle range', PENDING:'Insufficient completed candles', STOP:'Stop', TARGET:'Target', TIME:'Time exit'
};

export default function OutcomeReplay({reportId, day, request}) {
  const [run,setRun] = useState(null);
  const [busy,setBusy] = useState(true);
  const [error,setError] = useState('');
  const active = useRef(false);
  const path = 'report/'+reportId+'/outcomes';
  useEffect(() => {
    let current = true;
    active.current = true;
    request(path).then(v => { if (current) setRun(v.sessions.find(s=>s.session_date===day)||null); })
      .catch(e=>{if(current)setError(e.message);}).finally(()=>{if(current)setBusy(false);});
    return ()=>{current=false;active.current=false;};
  }, [path,day,request]);
  async function replay() {
    if(busy)return;
    setBusy(true); setError('');
    try {const result=await request(path,{date:day}); if(active.current)setRun(result);}
    catch(e){if(active.current)setError(e.message);}
    finally{if(active.current)setBusy(false);}
  }
  return h('section',null,
    h('h4',null,'Historical outcome replay'),
    h('p',null,'Simulate 100 shares on '+day+' using confirmed five-minute patterns. Entries use the next open with slippage. Exits use a 1 ATR stop, a 1.5 ATR target, or 12 candles, with a final exit by 3:05 pm IST.'),
    h('button',{type:'button',disabled:busy,onClick:replay},busy?'Checking replay…':'Verify eligibility and replay'),
    error && h('p',{role:'alert'},error),
    run && h('div',{'aria-live':'polite'},
      run.status==='REPLAY_BLOCKED' ? h('div',null,h('strong',null,'Replay blocked'),...run.issues.map((v,i)=>h('p',{key:i},v))) :
        h('div',null,h('p',null,run.confirmed_closes+' confirmed signal times · '+run.resolved+' simulated trades · Net after estimated charges '+money(run.net_inr)),
          !run.confirmed_closes && h('p',null,'No pattern met the confirmation rules for this session.'),
          run.outcomes?.length>0 && h('div',{style:{overflowX:'auto'}},h('table',null,
            h('thead',null,h('tr',null,...['Signal IST','Patterns','Direction','Entry IST','Entry','Stop','Target','Exit bar close IST','Exit','Outcome','Charges','Net'].map(v=>h('th',{key:v},v)))),
            h('tbody',null,...run.outcomes.map(r=>h('tr',{key:r.known_at},...[
              clock(r.known_at),r.patterns.join(', '),r.direction,clock(r.start),money(r.entry),money(r.stop),money(r.target),
              clock(r.end),money(r.exit),reasons[r.outcome||r.status]||r.status,money(r.fees_inr),money(r.net_inr)
            ].map((v,i)=>h('td',{key:i},v)))))))),
      run.eligibility && h('details',null,h('summary',null,'Eligibility sources'),
        run.eligibility.master?.tick && h('p',null,'NSE files dated '+run.eligibility.source_date+' · Tick '+money(run.eligibility.master.tick)+' · Board lot '+run.eligibility.master.lot+' · Initial operating range '+money(run.eligibility.master.lower)+' to '+money(run.eligibility.master.upper)),
        ...['master','surveillance'].map(key=>{
          const src=run.eligibility[key];
          return src && h('p',{key},src.status+' · ',h('a',{href:src.url,target:'_blank',rel:'noreferrer'},key==='master'?'NSE security master':'NSE surveillance file'));
        })),
      h('a',{href:'/api/v1/market-insights/research/'+path,download:'outcomes-'+reportId.slice(0,8)+'.json'},'Download saved replays')));
}
