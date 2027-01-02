import {grouped,when} from './format.js';
import TabEvidence,{ContextInput,MarketFigures,TrackSummary,evidenceCount} from './tab_evidence.js';
import {Few,Tools} from './compact.jsx';
import ModelHealth from './model_health.js';
import PatternInspector from './patterns.js';
import DataHealth from './data_health';
import IndexPremium from './index_premium';
import UniverseCoverage from './universe';
import React, {useEffect,useMemo,useRef,useState} from 'react';
import StrongStocks from './strong_stocks.jsx';
import MyRules from './my_rules.jsx';
import NextDay from './next_day.jsx';
import {createRoot} from 'react-dom/client';
import {createChart, createSeriesMarkers, CandlestickSeries} from 'lightweight-charts';
import './styles.css';
import ScannerPanel from './scanner.js';
import AnalyseChart from './analyse_chart.jsx';
import PositionalPanel from './positional.js';
import IndexOrderFlowPanel from './index_orderflow.js';
import QGLPPanel from './qglp.js';
import TrendMeter from './trend_meter.js';
import PremarketFollowthrough from './premarket_followthrough.js';
import {NotificationCenter} from './event_center.js';
import GapFinder from './gap_finder.jsx';
import TripleEma from './triple_ema.jsx';
import OptionRetest from './option_retest.jsx';
import OiLadder from './oi_ladder.jsx';
import Renko from './renko.jsx';
import SmartMoneyPanel from './smart_money.jsx';
import OpeningTop5 from './opening_top5.jsx';
import Stretch0930 from './stretch_0930.jsx';
import PreOpenImbalance from './preopen_imbalance.jsx';
import SectorFlow from './sector_flow.jsx';
import SwingSetups from './swing_setups.jsx';
import GrowthSwing from './growth_swing.jsx';
import OwnSetups from './own_setups.jsx';
import WeeklyWatch from './weekly_watch.jsx';
import StretchSwing from './stretch_swing.jsx';
import FundamentalAnalysis from './fundamental.jsx';
import TechnicalAnalysis from './technical.jsx';
import InstitutionalResearch from './research.jsx';
import {FnoPaper,OpenPaper} from './paper_trades.jsx';
import StrikeOI from './strike_oi.jsx';
import Expiry from './expiry.jsx';
import Buildup from './buildup.jsx';
import EntryCheck from './entry_check.jsx';
import IndexDesk from './index_desk.jsx';
import FnoMovers from './fno_movers.jsx';
import HelpButton from './help.jsx';
import ScorecardShortlist from './scorecard.jsx';
import ParticipantTrend from './participant_trend.jsx';
// The short list of strong shares leads these tabs (the user, 30 Dec 2026); every other list is a button under it (31 Dec 2026).
const STRONG_TABS={'Intraday':'intraday','Swing Trades':'swing','Positional':'positional','Multibagger':'multibagger'};
const SMART_TABS={'Intraday':'intraday','F&O Stocks':'fno','Swing Trades':'swing','Positional':'positional','Multibagger':'multibagger'};
const AiDashboard=React.lazy(()=>import('./ai_dashboard.jsx'));
const e=React.createElement;
// Names of one index are written differently by the scans: NIFTY 50, NIFTY BANK, CRUDE OIL.
const plainName=s=>({NIFTY50:'NIFTY',NIFTYBANK:'BANKNIFTY',NIFTYFINSERVICE:'FINNIFTY',NIFTYMIDCAPSELECT:'MIDCPNIFTY',NIFTYMIDSELECT:'MIDCPNIFTY'})[String(s||'').toUpperCase().replace(/[^A-Z0-9]/g,'')]||String(s||'').toUpperCase().replace(/[^A-Z0-9]/g,'');
const RISK='Rule-based analytics, not investment advice. Entries and targets are not guaranteed. Trading carries risk of loss. No orders are placed.';
const tabs=[['Dashboard','▦'],['AI Dash board','◈'],['Scanner','▤'],['Positional','◈'],['Analyse','⌕'],['Premarket analysis','☼'],['Intraday','↗'],['BTST','◷'],['FII Stock Deals','⇄'],['Index Options','⌁'],['F&O Stocks','≋'],['Swing Trades','↝'],['Multibagger','✦'],['Fundamental Analysis','§'],['Technical Analysis','⟋'],['Institutional Research','◎'],['Track Record','▤'],['Model Health','◉']];
const NAV_GROUPS=[['Overview',['Dashboard','AI Dash board','Track Record','Model Health']],
 ['Trade ideas',['Premarket analysis','Intraday','BTST','Swing Trades','Positional','Multibagger']],
 ['Derivatives',['Index Options','F&O Stocks']],
 ['Research',['Scanner','Analyse','Fundamental Analysis','Technical Analysis','FII Stock Deals']],
 ['Institutional Research',['Institutional Research']]];
const ICON=Object.fromEntries(tabs);
const renamed=t=>t==='Pre-Market 8 AM'?'Premarket analysis':t;      // its name until 2 January 2027: saved messages still carry it
const route={'Institutional Research':'research','Fundamental Analysis':'fundamental','Technical Analysis':'technical','AI Dash board':'ai-dashboard','Model Health':'model-health','Scanner':'scanner','Positional':'positional','Dashboard':'dashboard','Analyse':'analyse','Premarket analysis':'pre-market','Intraday':'intraday','BTST':'btst','FII Stock Deals':'fii-stock-deals','Index Options':'index-options','F&O Stocks':'fo-stocks','Swing Trades':'swing-trades','Multibagger':'multibagger','Track Record':'track-record'};
async function api(url,options={}){const res=await fetch(url,{...options,headers:{Accept:'application/json',...(options.headers||{})},cache:'no-store'});const body=await res.json();if(!res.ok)throw Error(body.error||`HTTP ${res.status}`);return body;}
function Text({children,muted=false}){return e('span',{className:muted?'muted':''},children);}
function Badge({children,type=''}){return e('span',{className:`badge ${type}`},children);}
function Tile({title,value,sub,accent}){return e('div',{className:'tile'},e('div',{className:'kicker'},title),e('div',{className:'tile-value',style:{color:accent||'var(--ink)'}},value??'—'),e('div',{className:'small muted'},sub||''));}
function Notice({children,warning=false}){return e('div',{className:warning?'notice warning':'notice'},children);}
function Section({title,children,extra,fold,hint}){
 // fold: diagnostics and background detail start as one line that opens on click.
 if(fold)return e('details',{className:'section fold'},e('summary',null,e('span',{className:'fold-title'},title),hint?e('span',{className:'fold-hint'},hint):null,extra||null),children);
 return e('section',{className:'section'},e('div',{className:'section-head'},e('h3',null,title),extra||null),children);}
const price=n=>typeof n==='number'&&Number.isFinite(n)?'₹'+n.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
function Signals({items=[],empty='No validated signals available.'}){
 if(!items.length)return e('div',{className:'empty'},empty);
 return e('div',{className:'signal-grid'},items.map((s,i)=>e('article',{className:'signal',key:(s.symbol||'')+(s.signal_at||'')+i},
   e('div',{className:'signal-top'},e('div',null,e('h3',null,s.symbol||s.underlying),e(Text,{muted:true},s.strategy||'Rule-based candidate')),
   e(Badge,{type:s.direction==='BUY'||s.direction==='CE'?'positive':'negative'},s.direction||'WATCH')),
   e('div',{className:'levels'},e('div',null,e('label',null,'Entry'),e('b',null,price(s.entry))),e('div',null,e('label',null,'Stop-loss'),e('b',{className:'loss'},price(s.sl))),e('div',null,e('label',null,'Target 1'),e('b',null,price(s.t1))),e('div',null,e('label',null,'Target 2'),e('b',null,price(s.t2)))),
   e('div',{className:'signal-foot'},e('span',null,'R:R ',s.rr??'—'),e('span',null,'Rank ',s.selection_rank??s.ai_score??s.confidence??'—'),e('span',null,'As of ',when(s.signal_at))),
   s.rvol!=null?e('p',{className:'small muted'},'5m relative volume: ',s.rvol,'×'):null,
   s.mtf?e('p',{className:'small muted'},'Multi-timeframe: ',
     Object.entries(s.mtf).map(([k,v])=>k+' '+v).join(' · ')):null,
   s.order_flow_proxy?e('p',{className:'small muted'},'Flow evidence: ',s.order_flow_proxy):null,
   s.gann_wave?e('p',{className:'small muted'},
      'Gann levels ',s.gann_wave.gann?.support??'—',' / ',s.gann_wave.gann?.resistance??'—',
      ' · Time cycles ',(s.gann_wave.time_cycle?.near_cycle_minutes||[]).join(', ')||'None',
      ' · Swing-wave ',s.gann_wave.wave?.structure||'UNAVAILABLE',
      ' · alignment ',s.wave_alignment||'UNAVAILABLE'):null,
   e(Badge,{type:'warning'},s.status||s.backtest_status||'RESEARCH ONLY'),
   (s.warnings||[]).length?e('p',{className:'small loss'},s.warnings.join(' · ')):null,
   e('details',null,e('summary',null,'Why this candidate?'),e('ul',null,...(s.reasons||['Awaiting qualifying rules']).map((v,j)=>e('li',{key:j},v)))))));
}
function PriceChart({candles=[],fib=null,chartEvidence=null,plan=null}){
 const ref=useRef(null);
 useEffect(()=>{
  if(!ref.current||!candles.length)return;
  const chart=createChart(ref.current,{width:ref.current.clientWidth||640,height:280,
   layout:{background:{color:getComputedStyle(ref.current).getPropertyValue('--panel').trim()||'#111d30'},textColor:getComputedStyle(ref.current).getPropertyValue('--muted').trim()||'#9da9bd'},
   grid:{vertLines:{visible:false},horzLines:{color:'#233349'}}});
  const series=chart.addSeries(CandlestickSeries,{upColor:'#41cba5',downColor:'#ef6576',borderVisible:false,wickUpColor:'#41cba5',wickDownColor:'#ef6576'});
  series.setData(candles.map(c=>({time:c.time,open:c.open,high:c.high,low:c.low,close:c.close})));
  if(chartEvidence){
    const visible=chartEvidence.patterns||[], seen=new Set(), markers=[];
    for(const p of visible){
      const time=Math.floor(Date.parse(p.time)/1000);
      if(candles.some(c=>c.time===time))markers.push({time,position:p.direction==='SELL'?'aboveBar':'belowBar',color:p.geometry_confirmed?'#13846b':'#a76a14',shape:p.direction==='SELL'?'arrowDown':'arrowUp',text:p.pattern});
      for(const [name,level] of Object.entries(p.levels||{})){
        if(!['breakout','pattern_stop','pattern_high','pattern_low','neckline','support','resistance'].includes(name)||!Number.isFinite(level)||seen.has(level)||seen.size>=8)continue;
        seen.add(level);series.createPriceLine({price:level,color:'#a77d27',lineWidth:1,lineStyle:2,axisLabelVisible:true,title:name.replaceAll('_',' ')});
      }
    }
    if(markers.length)createSeriesMarkers(series,markers.sort((a,b)=>a.time-b.time));
    if(plan)for(const [label,v] of Object.entries({Entry:plan.entry,SL:plan.sl,T1:plan.t1,T2:plan.t2})){
      if(Number.isFinite(v)&&v>0)series.createPriceLine({price:v,color:label==='SL'?'#db5969':'#168b75',lineWidth:1,lineStyle:2,axisLabelVisible:true,title:label});
    }
  }
  if(fib)for(const level of ['0','0.44','0.5','0.56','1']){
    const v=Number(fib[level]);
    if(!Number.isFinite(v)||v<=0)continue;
    series.createPriceLine({price:v,color:level==='0.44'?'#eeb95f':level==='0.5'?'#77adfa':level==='1'?'#62dbb8':level==='0.56'?'#d993e9':'#ff8b9b',
      lineWidth:1,lineStyle:2,axisLabelVisible:true,title:'Fib '+level});
  }
  chart.timeScale().fitContent();
  const obs=new ResizeObserver(()=>chart.applyOptions({width:ref.current?.clientWidth||640}));obs.observe(ref.current);
  return()=>{obs.disconnect();chart.remove();};
 },[candles,fib,chartEvidence,plan]);
 return candles.length?e('div',{className:'chart',ref}):e('p',{className:'muted'},'Price candles not available from Dhan.');
}
function ParticipantRings({report}){
 const rows=[['FII','FII','Outer'],['PRO','Pro','Middle'],['CLIENT','Retail / Client','Inner']];
 const rings=[{r:120,key:'FII'},{r:88,key:'PRO'},{r:56,key:'CLIENT'}];
 const members=report?.participants||{};
 const tint=dir=>dir==='UP'?'var(--green)':dir==='DOWN'?'var(--red)':'var(--muted)';
 const overall=report?.overall_direction||'UNAVAILABLE';
 const display=(n,unit='')=>typeof n==='number'&&Number.isFinite(n)?
   (n>0?'+':'')+n.toLocaleString('en-IN',{maximumFractionDigits:2})+unit:'—';
 return e('div',{className:'participant-grid'},
   e('div',{className:'participant-visual'},
     e('svg',{viewBox:'0 0 320 320',role:'img',
        'aria-label':'Nested participant positioning circles: FII outer, Pro middle, Retail inner',
        className:'participant-rings'},
       ...rings.flatMap(({r,key})=>[
         e('circle',{key:key+'-bg',cx:160,cy:160,r,fill:'none',
               stroke:'var(--line)',strokeWidth:22}),
         e('circle',{key:key+'-signal',cx:160,cy:160,r,fill:'none',
               stroke:tint(members[key]?.direction),strokeWidth:19})
       ]),
       e('text',{x:160,y:154,textAnchor:'middle',className:'participant-centre-caption'},'BIAS'),
       e('text',{x:160,y:178,textAnchor:'middle',className:'participant-centre-value'},overall)
     ),
     e('p',{className:'small muted'},'Outside to inside: FII · Pro · Client (Retail)')),
   e('div',{className:'participant-legend'},
     ...rows.map(([key,name,ring])=>{
       const item=members[key]||{};
       return e('div',{key,className:'participant-legend-item'},
          e('div',{className:'participant-legend-heading'},
             e('span',{className:'participant-swatch',
               style:{background:tint(item.direction)}}),
             e('strong',null,name),
             e('span',{className:'small muted'},ring+' circle'),
             e('b',{style:{color:tint(item.direction)}},item.direction||'—')),
          e('p',{className:'small muted'},'Position score: ',display(item.score),
            ' · Day-to-day score Δ: ',display(item.daily_score_change)),
          e('p',{className:'small muted'},'Index futures net: ',
              display(item.index_futures_net),
              ' · Δ from prior report: ',display(item.index_futures_net_change)),
          e('p',{className:'small muted'},'Expiry-window futures net Δ: ',
              display(item.cycle_futures_net_change),
              ' · Volume participation: ',item.volume_alignment||'UNAVAILABLE')
       );
     }))
 );
}
function ParticipantPositioning(){
 const [report,setReport]=useState({status:'LOADING — NSE DAILY REPORTS',participants:{}});
 const [loadError,setLoadError]=useState('');
 const [refresh,setRefresh]=useState(false);
 useEffect(()=>{
   let live=true;
   const load=()=>api('/api/v1/market-insights/participant-positioning')
     .then(data=>{if(live){setReport(data);setLoadError('');}})
     .catch(err=>{if(live)setLoadError('Participant archive unavailable: '+err.message);});
   load();
   const id=setInterval(load,12000);
   return()=>{live=false;clearInterval(id);};
 },[]);
 const manuallyRefresh=async()=>{
   setRefresh(true);setLoadError('');
   try{
      const res=await api('/api/v1/market-insights/participant-positioning/refresh',
                          {method:'POST'});
      if(res.status!=='STARTED')setLoadError(res.status||'NSE refresh not started');
   }catch(err){setLoadError('NSE refresh: '+err.message);}
   finally{setRefresh(false);}
 };
 const loaded=report.participants&&Object.keys(report.participants).length>0;
 return e(Section,{title:'Open positions of FII, Pro and Retail',
   extra:e('button',{className:'refresh-btn',onClick:manuallyRefresh,disabled:refresh,
        type:'button'},refresh?'Requesting…':'↻ Refresh NSE reports')},
   e('p',{className:'small muted'},
      'Source: NSE after-close participant futures/options OI and volume reports. ',
      'These figures cover ALL index instruments and expiries, not individual expiry contracts.'),
   e('div',{className:'tile-grid'},
      e(Tile,{title:'POSITIONING BIAS',value:report.overall_direction||'UNAVAILABLE',
         sub:'Weighted FII 50% · Pro 30% · Client 20% (heuristic)'}),
      e(Tile,{title:'REPORT SESSION',value:report.trade_date||'NOT LOADED',sub:'Historical EOD, not live'}),
      e(Tile,{title:'EXPIRY OBSERVATION WINDOW',
         value:report.expiry_date||'UNVERIFIED',sub:report.cycle_label||'Not an expiry-specific breakdown'}),
      e(Tile,{title:'PARTICIPATION ALIGNMENT',
         value:report.all_aligned?'ALL THREE ALIGN':loaded?'MIXED':'UNAVAILABLE',
         sub:'This is not a forecast or win rate'})),
   e('div',{className:'participant-side'},
    loaded?e(ParticipantRings,{report}):
      e('div',{className:'empty'},'No verified NSE OI + VOL day-pair stored yet. ',
         'The scanner will retry after NSE publishes its end-of-day reports.')),
   loadError?e(Notice,{warning:true},loadError):null,
   e('p',{className:'small muted'},
       'Sync: ',report.refresh?.status||report.status||'NOT AVAILABLE',
       ' · Last attempt: ',when(report.refresh?.checked_at),
       ' · Stored trading days: ',report.history_days??0,
       ' · Expiry window sessions observed: ',report.cycle_sessions??'—'),
   report.refresh?.failed_dates?.length?
      e('p',{className:'small muted'},'Some reports could not be retrieved: ',
        report.refresh.failed_dates.slice(0,3).map(x=>x.day+' ('+x.reason+')').join('; ')):null,
   e(Notice,{warning:true},
      'Interpretation only: futures net and directional option-position proxies can reflect hedges, spreads and multi-leg strategies. ',
      'Repeated daily OI levels are NOT summed; expiry-window changes compare stored snapshots. ',
      'No guaranteed FII-led direction or trading signal.')
 );
}

function Dashboard({data,onRefresh,refreshBusy,refreshState,refreshError}){
 const at=s=>new Date(s).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',dateStyle:'medium',timeStyle:'short'});
 const indices=data.indices||[],sectors=data.sectors||[],trend=x=>x.trend||x;
 const read=indices.filter(x=>Number.isFinite(trend(x).score)),top=evidenceCount(data.phase4);
 return e(React.Fragment,null,
  e('div',{className:'manual-toolbar'},
   e('p',{className:'small muted',role:'status'},data.data_asof?'Index candles to '+at(data.data_asof)+(data.not_live?' · not live, do not use as an entry signal':''):'The NIFTY and SENSEX trend appears after the first completed candles of the session.'),
   e('button',{type:'button',className:'refresh-btn',disabled:refreshBusy,onClick:onRefresh},refreshBusy?'Refreshing Dhan…':'↻ Refresh Market Data')),
  refreshError?e(Notice,{warning:true},refreshError):null,
  refreshState?.status==='NO_DATA'||refreshState?.status==='FAILED'?e(Notice,{warning:true},refreshState.message||'Market data unavailable.'):null,
  read.length?e('div',{className:'trend-meter-grid'},...read.map(x=>e(TrendMeter,{key:x.symbol,title:x.symbol+' TREND',bias:trend(x).bias,score:trend(x).score,sessionPoints:x.session_points,sessionChange:x.session_change,dayPoints:x.day_points,dayChange:x.day_change,asof:x.asof||data.data_asof,historical:!!(x.not_live??data.not_live)}))):null,
  e(MarketFigures,{info:data.phase4}),
  sectors.length?e(Section,{title:'Sectors today'},e('div',{className:'heatmap'},sectors.map((s,i)=>e('div',{className:'heat',key:i,style:{background:s.session_change>=0?'var(--heat-green)':'var(--heat-red)'}},e('b',null,s.sector),e('strong',null,`${s.session_change>0?'+':''}${s.session_change}%`),Number.isFinite(s.relative_strength)?e('small',null,`vs NIFTY ${s.relative_strength}%`):null)))):null,
  top?e(TabEvidence,{info:{tab:'dashboard',opportunities:data.phase4.opportunities,items:data.phase4.items,rows:data.phase4.rows}}):null,
  e(ParticipantTrend),
  e(Tools,{tools:[['Earlier expiries',()=>e(ParticipantTrend,{view:'expiries'})],['Open positions',()=>e(ParticipantPositioning)],
   read.length?['Why this trend',()=>e(Section,{title:'Rules behind the index trend'},read.map((x,i)=>e('div',{className:'bias',key:i},
    e('div',{className:'bias-head'},e('b',null,x.symbol),e(Badge,{type:trend(x).bias==='Uptrend'?'positive':trend(x).bias==='Downtrend'?'negative':''},trend(x).bias),e(Text,{muted:true},'Score '+trend(x).score)),
    e('ul',{className:'reasons'},...(trend(x).reasons||[]).map((v,k)=>e('li',{key:k},v))),
    (trend(x).warnings||[]).length?e('p',{className:'small muted'},trend(x).warnings.join(' · ')):null)))]:null,
   ['Add evidence',()=>e(ContextInput)]]}));
}
function AnalyseChooser({onSelect,busy,show=true}){
 const [choices,setChoices]=useState(null);
 const [error,setError]=useState('');
 const [refresh,setRefresh]=useState(0);
 useEffect(()=>{
  let alive=true;
  api('/api/v1/market-insights/analyse/choices')
   .then(v=>{if(alive)setChoices(v)})
   .catch(err=>{if(alive)setError(err.message)});
  return()=>{alive=false};
 },[refresh]);
 const group=(title,rows)=>e(Section,{title},
  e(Few,{rows:rows||[],first:6},few=>e('div',{className:'analyse-choices'},
   ...few.map((x,i)=>e('button',{key:i,type:'button',disabled:busy,
      className:'mover-button',onClick:()=>onSelect(x.symbol)},
      e('strong',null,x.symbol),
      x.change_pct==null?null:e('span',{className:x.change_pct>0?'gain':'loss'},
          (x.change_pct>0?'+':'')+x.change_pct.toFixed(2)+'%'))))));
 // After a search only the search box stays; the movers come back with their button.
 const lists=choices?e('div',{className:'analyse-selection-grid'},
      group('Indices and Crude Oil',choices.indices),
      group('Top gainers',choices.gainers),
      group('Top losers',choices.losers)):null;
 return e('div',null,
  e('datalist',{id:'analyse-fno-symbol-options'},
    ...(choices?.fno_symbols||[]).map((x,i)=>
      e('option',{key:i,value:x.ticker||x.symbol,label:x.symbol},
        x.symbol))),
  error?e(Notice,{warning:true},'Mover list unavailable: '+error):null,
  choices&&show?e('div',null,lists,
    e('p',{className:'small muted'},choices.stale?'Market closed, prices of ':'Prices of ',when(choices.asof),' ',
     e('button',{type:'button',className:'link-button',onClick:()=>setRefresh(v=>v+1)},'Refresh'))):null);
}
function AnalyseATM({data}){
 const atm=data.smc_atm||data.atm_recommendation||{},contract=atm.contract;
 const levels=atm.entry!=null&&atm.sl!=null&&atm.t1!=null&&atm.t2!=null;
 if(!levels)return e(Section,{title:'Option trade'},e('p',null,e('b',null,'No option trade now. '),atm.reason||'Direction, contract and bid and ask are not all confirmed.'));
 return e(Section,{title:'Option trade · '+(contract?.symbol||price(atm.atm_strike)+' '+(atm.direction||''))},
  e('div',{className:'levels'},...[['Buy '+(atm.direction||''),atm.entry],['Stop-loss',atm.sl,'loss'],['Target 1',atm.t1],['Target 2',atm.t2]].map(([k,v,cls])=>e('div',{key:k},e('label',null,k),e('b',{className:cls},price(v))))),
  e('p',{className:'small muted'},atm.status||'',contract?.expiry?' · expiry '+contract.expiry:'',' · bid ',price(atm.bid),', ask ',price(atm.ask),' · read at ',when(atm.assessment_at)),
  e('p',{className:'small muted'},atm.reason||'',' ',atm.warning||'A worked example from the option chain, not an instruction. No order is placed.'));
}
function AnalyseSMC({data}){
 return e(Section,{title:'Built-in SMC expert model — evidence and blockers'},
    e('p',{className:'small muted'},'Explainable rule-based expert system · not a trained ML model · no calibrated win probability'),
    e('p',null,`State: ${data.smc_model.status} · Confluence: ${data.smc_model.score??'—'}/100`),
    e('ul',null,...(data.smc_model.reasons||[]).map((r,i)=>e('li',{key:i},r))),
    ...(data.smc_model.blockers||[]).map((r,i)=>e(Notice,{key:i,warning:true},r)),
    ...Object.entries(data.smc_model.patterns||{}).map(([side,p])=>e('details',{key:side},e('summary',null,side+' structural evidence'),
      e('p',null,`BOS: ${p.bos} · CHoCH: ${p.choch} · Sweep: ${p.liquidity_sweep} · Displacement: ${p.displacement} · FVG retest: ${p.fvg_retest} · Range: ${p.range_location}`),
      e('p',null,'Confirmed swing high ',price(p.swing_high),' / low ',price(p.swing_low)),
      e('p',null,p.order_block?`Order-block proxy ${price(p.order_block.low)}–${price(p.order_block.high)}; retest not assumed`:'No new order-block proxy'),
      ...p.active_fvgs.map((z,i)=>e('p',{key:i},`Active FVG ${price(z.low)}–${price(z.high)} · Retested: ${z.retested}`)))));
}
function AnalyseFlow({data}){
 return e(Section,{title:'Order-flow evidence · Gann cycles · wave geometry'},
    e('p',{className:'small muted'},'Depth: ',data.market_depth?.status||'UNVERIFIED',
      ' · Bid/ask resting ratio: ',data.market_depth?.bid_ask_ratio??'—'),
    e('p',{className:'small muted'},'Gann support: ',data.gann_wave?.gann?.support??'—',
      ' · resistance: ',data.gann_wave?.gann?.resistance??'—'),
    e('p',{className:'small muted'},'Near 9:15 cycle minutes: ',
      (data.gann_wave?.time_cycle?.near_cycle_minutes||[]).join(', ')||'None',
      ' · confirmed swing pattern: ',data.gann_wave?.wave?.structure||'UNAVAILABLE'),
    e('p',{className:'small muted'},'Not executed trade flow, a validated Elliott count, or a win probability.'));
}
function AnalyseEvidence({data}){
 const a=data.analysis||{},mtf=a.mtf||data.mtf||{},plan=data.entry_plan,m=data.metrics;
 const known=data.bias&&data.bias!=='UNAVAILABLE',atm=data.smc_atm||data.atm_recommendation||{};
 const trend=['5m','15m','60m'].map(k=>k+' '+(mtf[k]?.trend||'—').toLowerCase()).join(' · ');
 return e(React.Fragment,null,
  e('div',{className:'tile-grid compact'},
    known?e(Tile,{title:'DIRECTION',value:data.bias,sub:trend}):null,
    a.score!=null?e(Tile,{title:'RULE SCORE',value:a.score,sub:'of 100, not a probability'}):null,
    m?e(Tile,{title:'SUPPORT · RESISTANCE',value:(m.oi_support??'—')+' · '+(m.oi_resistance??'—'),sub:'Most open puts · most open calls'}):null,
    m?e(Tile,{title:'PUT-CALL RATIO',value:m.pcr,sub:'Max pain '+(m.max_pain??'—')}):null),
  // Neither the share nor its option has a trade: said once, with the reasons.
  !plan&&!(atm.entry!=null&&atm.sl!=null&&atm.t1!=null&&atm.t2!=null)?e(Section,{title:'Trade'},e('p',null,e('b',null,'No trade now. '),'No confirmed breakout on the timeframes together with an acceptable stop',atm.reason?', and no option: '+atm.reason.replace(/^./,c=>c.toLowerCase()):'','.')):
  e(React.Fragment,null,e(Section,{title:'Trade on the share or index'},plan?
    e(React.Fragment,null,e('div',{className:'levels'},...[[plan.direction+' at',plan.entry],['Stop-loss',plan.sl,'loss'],['Target 1',plan.t1],['Target 2',plan.t2]].map(([k,v,cls])=>e('div',{key:k},e('label',null,k),e('b',{className:cls},price(v))))),
      e('p',{className:'small muted'},plan.entry_type,' · risk ',plan.stop_distance_pct,'%')):
    e('p',null,e('b',null,'No trade now. '),'No confirmed breakout on the timeframes together with an acceptable stop.')),
  e(AnalyseATM,{data})));
}
function Analyse({data,onSearch,busy}){
 const [symbol,setSymbol]=useState('NIFTY');const [expiry,setExpiry]=useState('');
 const m=data.metrics,found=evidenceCount(data.phase4);
 return e(React.Fragment,null,e('form',{className:'searchbox',onSubmit:ev=>{ev.preventDefault();onSearch(symbol,expiry);}},
   e('input',{value:symbol,onChange:ev=>setSymbol(ev.target.value.toUpperCase()),
       list:'analyse-fno-symbol-options',
       placeholder:'Enter any mapped F&O stock (e.g. HDFCLIFE) or index',
       maxLength:64,'aria-label':'Instrument symbol'}),
   e('input',{value:expiry,onChange:ev=>setExpiry(ev.target.value),placeholder:'Expiry YYYY-MM-DD (optional)','aria-label':'Expiry date'}),
   e('button',{type:'submit',disabled:busy},busy?'Analysing…':'Analyse')),
  e(AnalyseChooser,{busy,show:!data.symbol,onSelect:x=>{setSymbol(x);setExpiry('');onSearch(x,'')}}),
  data.error?e(Notice,{warning:true},data.error):null,
  data.symbol?e(React.Fragment,null,
   e('p',{className:'small muted',role:'status'},e('b',null,data.symbol),data.live?' · live, refreshed every minute'+(data.refreshed_at?' (last '+new Date(data.refreshed_at).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata'})+')':''):' · market closed, last completed session',data.refresh_error?' · last refresh failed: '+data.refresh_error:''),
   e(AnalyseEvidence,{data}),
   e(Section,{title:`Price chart · BUY and SELL signals · ${data.symbol}`},e(AnalyseChart,{symbol:data.symbol,chartEvidence:data.charts?.[0],plan:data.entry_plan})),
   e(Tools,{key:data.symbol,tools:[
    ['Renko chart',()=>e(Section,{title:`Renko chart · 1 minute · ${data.symbol}`},e(Renko,{symbol:data.symbol,expiry:data.expiry}))],
    m?['Option chain',()=>e(Section,{title:`Option-chain OI · ${data.symbol} · ${data.expiry}`},e(OiLadder,{strikes:m.strikes,spot:data.spot}),
      e('p',{className:'small muted'},`Call OI change ${m.call_change?.toLocaleString('en-IN')} · put OI change ${m.put_change?.toLocaleString('en-IN')} · ${m.iv_percentile_note||''}`))]:null,
    data.smc_model?['Smart Money Concepts',()=>e(AnalyseSMC,{data})]:null,
    ['Gann and wave levels',()=>e(AnalyseFlow,{data})],
    data.plan?['Plan from open interest',()=>e(Section,{title:'Plan from open interest'},e('p',{className:'muted'},data.note),e(Signals,{items:[data.plan]}))]:null,
    found?['Chart evidence',()=>e(TabEvidence,{info:data.phase4}),found]:null]})):null,
  e(PatternInspector,{tab:'Analyse'}));
}
function TrackRecord({data}){
 const stats=data.stats||[],signals=data.signals||[],tests=data.backtests||[],models=data.forward_models||[];
 const grid=(title,heads,rows)=>e(Section,{title},e('div',{className:'tablewrap'},e('table',null,e('thead',null,e('tr',null,...heads.map(x=>e('th',{key:x},x)))),e('tbody',null,...rows.map((r,i)=>e('tr',{key:i},...r.map((v,j)=>e('td',{key:j},v??'—'))))))));
 // Only the records that hold something get a button.
 return e(React.Fragment,null,e(TrackSummary,{info:data.phase4}),e(Tools,{label:'Other records:',tools:[
  stats.length?['Observed outcomes',()=>grid('Observed outcomes',['Strategy','Signals','Open','Wins','Losses','Expired','Observed win rate'],stats.map(s=>[s.strategy,s.total,s.open_count,s.wins,s.losses,s.expired,s.win_rate==null?null:s.win_rate+'%'])),stats.length]:null,
  tests.length?['Validated back-tests',()=>grid('Independently validated back-tests',['Strategy','Samples','Win rate','Profit factor','Average R','Eligible'],tests.map(v=>[v.strategy,v.samples,v.win_rate,v.profit_factor,v.avg_r,v.eligible?'YES':'NO'])),tests.length]:null,
  models.length?['Model paper trades',()=>grid('Model paper trades',['Date','Instrument','Chart','Side','Evaluation','Entry','Stop','Target','Exit','Outcome','Net R'],models.map(r=>[r.day,r.ticker||r.isin,(r.timeframes||['5m']).join(' + '),r.direction,r.phase,price(r.entry),price(r.stop),price(r.target),price(r.exit),r.outcome,r.net_r.toFixed(3)])),models.length]:null,
  signals.length?['Signal journal',()=>grid('Signal journal',['Date','Strategy','Symbol','Direction','Entry','Stop','T1','Outcome'],signals.map(s=>[when(s.signal_at),s.strategy,s.symbol,s.direction,price(s.entry),price(s.sl),price(s.t1),s.status])),signals.length]:null]}));
}
function BTSTClosingStrength({confirmed=false}){
 const [view,setView]=useState({status:'WAITING FOR 14:30',candidates:[]});
 const [error,setError]=useState('');
 useEffect(()=>{
   let alive=true;
   const load=()=>api('/api/v1/market-insights/btst-closing')
    .then(data=>{if(alive){setView(data);setError('');}})
    .catch(err=>{if(alive)setError(err.message);});
   load();
   const id=setInterval(load,20000);
   return()=>{alive=false;clearInterval(id);};
 },[]);
 const picked=confirmed?(view.candidates||[]).filter(x=>x.entry!=null):view.candidates||[];
 const rows=picked.map((x,i)=>{
   const cells=[
     ['Completed 5m price',price(x.observed_close)],
     ['Near session high',x.proximity_to_high_pct==null?'—':x.proximity_to_high_pct+'% below'],
     ['Matched-time RVOL',x.matched_volume?.ratio==null?'—':x.matched_volume.ratio+'×'],
     ['Watch score',x.research_score??'—']
   ].map(([heading,value])=>e('div',{key:heading},
       e('span',{className:'small muted'},heading+' '),e('strong',null,value)));
   const levels=x.entry==null?
     e('p',{className:'small muted'},'No qualified entry or risk levels yet.'):
     e('p',null,'Cash trigger ',price(x.entry),' · Stop ',price(x.sl),
         ' · T1 ',price(x.t1),' · T2 ',price(x.t2));
   const checks=Object.entries(x.checks||{}).map(([k,v])=>
      e('li',{key:k},(v?'PASS':'WAIT')+' — '+k.replaceAll('_',' ')));
   return e('article',{key:x.symbol+i,className:'btst-close-card'},
     e('div',{className:'signal-top'},
       e('h3',null,x.symbol),
       e(Badge,{type:x.entry==null?'warning':'positive'},x.phase||'WATCH')),
     e('p',{className:'small muted'},x.status||'RESEARCH ONLY'),
     x.gap_rank?e('p',{className:'tab-layers'},'Also number '+x.gap_rank+' on today’s gap-up list'):null,
     x.tab_evidence?.layers?.length?e('ul',{className:'tab-layers'},...x.tab_evidence.layers.map((v,k)=>e('li',{key:k,className:v.tone},(v.tone==='against'?'Caution: ':'Supports: ')+v.text))):null,
     e('div',{className:'btst-close-stats'},...cells),
     levels,
     e('p',{className:'small muted'},
       '20-day high ',price(x.previous_20day_high),
       ' · Prior-day high ',price(x.previous_day_high),
       ' · Futures OI ',x.futures_oi?.classification||'UNAVAILABLE',
       ' · Delivery ',x.delivery?.status||'UNAVAILABLE'),
     e('details',null,e('summary',null,'Passed / missing conditions'),
       e('ul',null,...checks),
       e('p',{className:'small muted'},
         'Missing: ',(x.blockers||[]).join(', ')||'None',
         ' · News/GIFT/US feeds: not verified')));
 });
 if(confirmed&&!rows.length)return null;
 return e(Section,{title:confirmed?'Closing strength · confirmed with entry, stop and targets':'Closing strength at 14:30, 15:05 and 15:20'},
   e('p',{className:'small muted'},view.status||'Waiting',view.updated_at?' · '+when(view.updated_at):'',' · Research only. Levels are for the share, not an option; the open can gap past the stop.'),
   error?e(Notice,{warning:true},error):null,
   rows.length?e(Few,{rows,first:confirmed?10:4},few=>e('div',{className:'btst-close-list'},...few)):
     e('div',{className:'empty'},'The first check is at 14:30 on a trading day.'));
}
function FIIHoldingsPanel(){
 const [data,setData]=useState({increased:[],decreased:[],queries:{},query_urls:{},refresh:{}});
 const [symbols,setSymbols]=useState('');const [error,setError]=useState('');
 const [busy,setBusy]=useState(false);const [search,setSearch]=useState('');
 const [side,setSide]=useState('increased');const [minimum,setMinimum]=useState('0');
 const [page,setPage]=useState(0);const [file,setFile]=useState(null);
 const seeded=useRef(false);
 const load=async()=>{
   const value=await api('/api/v1/market-insights/fii-holdings');setData(value);
   if(!seeded.current){setSymbols((value.starter_symbols||[]).join(', '));seeded.current=true;}
 };
 useEffect(()=>{
   let alive=true;
   const poll=()=>api('/api/v1/market-insights/fii-holdings').then(value=>{
     if(!alive)return;setData(value);
     if(!seeded.current){setSymbols((value.starter_symbols||[]).join(', '));seeded.current=true;}
   }).catch(err=>{if(alive)setError(err.message)});
   poll();const id=setInterval(poll,3000);return()=>{alive=false;clearInterval(id);};
 },[]);
 const scan=async()=>{
   setBusy(true);setError('');
   try{await api('/api/v1/market-insights/fii-holdings/refresh',{
     method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({symbols})});await load();}
   catch(err){setError(err.message)}finally{setBusy(false)}
 };
 const importFile=async()=>{
   if(!file)return;setBusy(true);setError('');
   try{const form=new FormData();form.append('file',file);
     await api('/api/v1/market-insights/fii-holdings/import',{method:'POST',body:form});
     setPage(0);await load();
   }catch(err){setError(err.message)}finally{setBusy(false)}
 };
 const running=data.refresh?.status==='RUNNING';
 const rows=(data[side]||[]).filter(x=>Math.abs(x.change_pp)>=Math.max(0,Number(minimum)||0)&&
   ((x.symbol||'')+' '+x.company).toLowerCase().includes(search.toLowerCase()));
 const maxPage=Math.max(0,Math.ceil(rows.length/50)-1),shownPage=Math.min(page,maxPage);
 const shown=rows.slice(shownPage*50,(shownPage+1)*50);
 const pct=n=>Number(n).toFixed(2)+'%';
 return e(Section,{title:'Shares where FIIs raised or cut their holding'},
   e('p',{className:'small muted'},'Change between the last two reported quarters · ',data.coverage?.available??0,' shares read',data.coverage?.finished_at?' · saved '+when(data.coverage.finished_at):'',running?' · scanning '+(data.refresh.completed||0)+' of '+(data.refresh.requested||0):''),
   error?e(Notice,{warning:true},error):null,
   e('div',{className:'fii-controls'},
     e('button',{type:'button','aria-pressed':side==='increased',onClick:()=>{setSide('increased');setPage(0)}},`Increased (${(data.increased||[]).length})`),
     e('button',{type:'button','aria-pressed':side==='decreased',onClick:()=>{setSide('decreased');setPage(0)}},`Decreased (${(data.decreased||[]).length})`),
     e('input',{value:search,placeholder:'Search stock or company','aria-label':'Search holdings',onChange:ev=>{setSearch(ev.target.value);setPage(0)}}),
     e('label',null,'Minimum change (pp) ',e('input',{type:'number',min:0,max:100,step:0.1,value:minimum,onChange:ev=>{setMinimum(ev.target.value);setPage(0)}}))),
   shown.length?e('div',{className:'tablewrap'},e('table',{className:'research-table'},
     e('thead',null,e('tr',null,...['Share','Before','Now','Change (points)','Quarter','Source'].map(h=>e('th',{key:h},h)))),
     e('tbody',null,...shown.map((x,i)=>e('tr',{key:(x.symbol||x.company)+i},
       e('td',null,e('strong',null,x.symbol||x.company)),
       e('td',null,pct(x.previous_pct)),e('td',null,pct(x.current_pct)),
       e('td',{className:x.change_pp>0?'gain':'loss'},(x.change_pp>0?'+':'')+x.change_pp.toFixed(2)),
       e('td',null,x.period_verified?'to '+x.current_quarter:'not given'),
       e('td',{title:'Read '+when(x.retrieved_at)},e('a',{href:x.source_url,target:'_blank',rel:'noopener noreferrer'},/^SCREENER/i.test(x.source||'')?'Screener':x.source),
         x.stale_quarter?e(Badge,{type:'warning'},'OLD REPORT'):null)))))):
     e('p',{className:'empty'},running?'Reading public quarterly holdings…':'No matching saved rows. Run a symbol scan or import a CSV; an empty list does not mean no FII activity.'),
   rows.length>50?e('div',{className:'fii-controls'},
     e('button',{disabled:shownPage===0,onClick:()=>setPage(shownPage-1)},'Previous'),
     e('span',null,`${shownPage*50+1}–${Math.min((shownPage+1)*50,rows.length)} of ${rows.length}`),
     e('button',{disabled:shownPage>=maxPage,onClick:()=>setPage(shownPage+1)},'Next')):null,
   e('details',{open:!(data.increased||[]).length&&!(data.decreased||[]).length},e('summary',null,'Read more shares'),
   e('label',{htmlFor:'fii-symbols'},'NSE symbols to scan (up to 200)'),
   e('textarea',{id:'fii-symbols',rows:3,value:symbols,onChange:event=>setSymbols(event.target.value),className:'fii-symbols'}),
   e('p',{className:'small muted'},'Starts with a 25-stock example basket, not the whole market or a current index list. Edit it to scan your stocks. Results are cached for 24 hours; unavailable stocks are reported below.'),
   e('div',{className:'fii-controls'},
     e('button',{type:'button',onClick:scan,disabled:busy||running},running?'Scanning…':'Scan quarterly FII holdings'),
     (data.deal_symbols||[]).length?e('button',{type:'button',disabled:busy||running,
       onClick:()=>setSymbols(data.deal_symbols.join(', '))},
       `Use downloaded deal stocks (${data.deal_symbols.length} of ${data.deal_symbol_count})`):null,
     e('span',{className:'small muted'},data.refresh.current_symbol||'')),
   data.refresh.error?e(Notice,{warning:true},data.refresh.error):null,
   e('p',{className:'small muted'},'Saved coverage: ',data.coverage?.mode||'No results yet',
     ' · Stocks: ',data.coverage?.available??0,' · Saved at: ',when(data.coverage?.finished_at)),
   (data.refresh.coverage?.failures||[]).length?e('details',null,
     e('summary',null,'Unavailable stocks / source errors (',data.refresh.coverage.failures.length,')'),
     ...data.refresh.coverage.failures.map(x=>e('p',{key:x.symbol,className:'small'},x.symbol,': ',x.error)),
     e('p',{className:'small'},'Not attempted: ',(data.refresh.coverage.not_attempted||[]).join(', ')||'None')):null,
   e('details',{className:'fii-import'},e('summary',null,'Scan a wider market with Screener queries / import CSV'),
     e('p',{className:'small'},'Open either query, sign in to Screener if required, add FII holding and Change in FII holding columns, and export your results. Save as CSV (UTF-8) if the download is Excel. Import a combined file to see both lists together.'),
     ...Object.entries(data.queries||{}).map(([key,q])=>e('div',{key},
       e('a',{href:data.query_urls[key],target:'_blank',rel:'noopener noreferrer'},key==='increased'?'Open increased-holding query':'Open decreased-holding query'),
       e('pre',null,q))),
     e('p',{className:'small'},'Required export columns: Name or Symbol, FII holding, Change in FII holding. Exports without quarter dates are marked “period not supplied”. No company-name-to-ticker guesses are made.'),
     e('a',{href:'/api/v1/market-insights/fii-holdings/template'},'Download dated CSV headers'),
     e('div',{className:'fii-controls'},
       e('input',{type:'file',accept:'.csv,.tsv,text/csv',onChange:ev=>setFile(ev.target.files?.[0]||null),'aria-label':'Holdings CSV'}),
       e('button',{type:'button',disabled:busy||running||!file,onClick:importFile},'Import CSV — replace saved list')))),
   e('p',{className:'small muted'},data.note||'Ownership changes are quarterly research, not daily transactions.'));
}

function FIIStockDealsPanel(){
 const [data,setData]=useState({bought:[],sold:[],status:'WAITING FOR VERIFIED NSE DISCLOSURES'});
 const [error,setError]=useState('');
 const [requesting,setRequesting]=useState(false);
 useEffect(()=>{
   let alive=true;
   const load=()=>api('/api/v1/market-insights/fii-stock-deals')
     .then(value=>{if(alive){setData(value);setError('');}})
     .catch(err=>{if(alive)setError(err.message)});
   load();const id=setInterval(load,20000);
   return()=>{alive=false;clearInterval(id);};
 },[]);
 const refresh=async()=>{
   setRequesting(true);setError('');
   try{
     const result=await api('/api/v1/market-insights/fii-stock-deals/refresh',{method:'POST'});
     if(result.status!=='STARTED')setError(result.status||'Refresh unavailable');
   }catch(err){setError(err.message);}
   finally{setRequesting(false);}
 };
 const group=(heading,items,kind)=>
   e(Section,{title:heading},
     items.length?e('div',{className:'tablewrap'},
       e('table',{className:'research-table'},
          e('thead',null,e('tr',null,
            ...['Report date','Stock','Client','Shares','Reported price','Approx ₹ Cr','Type','Evidence']
             .map(x=>e('th',{key:x},x)))),
          e('tbody',null,...items.map((x,i)=>e('tr',{key:i},
            e('td',null,x.trade_date),
            e('td',null,e('strong',null,x.symbol)),
            e('td',null,x.client),
            e('td',null,(x.quantity||0).toLocaleString('en-IN')),
            e('td',null,price(x.price)),
            e('td',null,x.approx_value_crore??'—'),
            e('td',null,x.deal_type),
            e('td',null,
              e('a',{href:x.source_url,target:'_blank',rel:'noopener noreferrer'},'NSE report'),
              ' · ',
              e('a',{href:x.verification_source,target:'_blank',rel:'noopener noreferrer'},'FPI identity'))))))):
       e('p',{className:'empty'},'No attributable FII/FPI '+kind+' disclosure found in stored reports. This does NOT mean FIIs made no '+kind.toLowerCase()+' trades.'));
 return e('div',null,
   e(Section,{title:'NSE disclosed foreign institutional stock transactions'},
     e('p',{className:'small muted'},'Only verified FII/FPI-name bulk and block deal disclosures; NOT all daily foreign institutional stock buying or selling. Aggregate FII index derivatives OI cannot identify individual stocks.'),
     e('div',{className:'tile-grid'},
       e(Tile,{title:'VERIFIED FII BOUGHT',value:(data.bought||[]).length}),
       e(Tile,{title:'VERIFIED FII SOLD',value:(data.sold||[]).length}),
       e(Tile,{title:'LATEST REPORT',value:data.latest_report_date||'NOT AVAILABLE'}),
       e(Tile,{title:'UNVERIFIED CLIENT DEALS',value:data.unclassified_disclosed_rows??0,
          sub:'Not counted as FII'})),
     e('button',{type:'button',disabled:requesting,onClick:refresh},requesting?'Requesting…':'Refresh official NSE disclosures'),
     e('p',{className:'small muted'},'Source: NSE public bulk/block disclosures · Identity registry matches: ',data.verified_client_names??0,
        ' · Refresh: ',data.refresh?.status||'NOT STARTED'),
     error?e(Notice,{warning:true},error):null,
     !data.verified_client_names?e(Notice,{warning:true},'No verified FPI names are configured. The downloaded deals cannot be labelled as FII transactions. Use the quarterly ownership scan above for stock lists.'):null,
     e(Notice,{warning:true},'FII labels require documented identity confirmation. Unknown clients remain unclassified. Results are historical disclosures only, not complete institutional flow or trade recommendations.')),
   e('div',{className:'fii-deals-columns'},
      group('FII / FPI bought stocks',data.bought||[],'BUY'),
      group('FII / FPI sold stocks',data.sold||[],'SELL')),
   (data.unclassified_examples||[]).length?e(Section,{title:'Other disclosed transactions — FII identity NOT verified'},
     e('details',null,e('summary',null,'View up to 30 unclassified deals (not FII lists)'),
       e('div',{className:'fii-unknown-list'},
         ...(data.unclassified_examples||[]).map((x,i)=>
           e('p',{className:'small',key:i},x.trade_date,' · ',x.symbol,
             ' · ',x.client,' · ',x.side,' · ',x.deal_type))))):null,
   e('p',{className:'small muted'},data.note||'A registered FPI client identity must have an exact sourced match; configure verified_fpi_clients.json in the application data directory.'));
}
// What price and open interest together say about each stock's futures.
function FuturesOI({rows}){
 return e(Section,{title:'Futures open interest'},e(Few,{rows,first:10},few=>e('div',{className:'tablewrap'},e('table',null,e('thead',null,e('tr',null,...['Share','Build-up','Read at'].map(h=>e('th',{key:h},h)))),
  e('tbody',null,...few.map(x=>e('tr',{key:x.symbol},e('td',null,e('b',null,x.symbol)),e('td',null,String(x.regime||'').replaceAll('_',' ').toLowerCase()),e('td',null,when(x.asof)))))))));
}
// What the scans of a tab read and when: only for the question "why is there no signal?"
function ScanStatus({tab,data}){
 const l=data.liquidity||{},k=route[tab],row=(name,v)=>v==null||v===''?null:e('div',{key:name},name+': ',e('b',null,v));
 return e(React.Fragment,null,e(Section,{title:'Last scan'},
   data.restored_note?e('p',{className:'small'},data.restored_note):null,
   e('div',{className:'scan-diagnostics'},row('Status',data.status||'waiting'),row('Last scan',when(data.updated_at,'not yet run')),row('Candidates',data.signals?.length),
    row('Shortlisted by turnover',l.selected_counts?.[k]),row('Shortlist made',l.updated_at?when(l.updated_at):null),row('Shares with a quote',l.quoted),row('Without a quote',l.missing),
    row('Scanned',data.universe_scanned_at_discovery??data.scanned??data.universe),row('With enough candles',data.data_assessed),row('Rules not met',data.rules_not_met),row('Candles too old',data.stale_data),
    row('Data not available',data.unavailable_count),row('Sector not known',data.missing_sector)),
   l.error?e(Notice,{warning:true},l.error):null,data.note?e('p',{className:'small muted'},data.note):null,
   e('p',{className:'small muted'},'The most traded shares are picked at 09:45 and every hour to 15:00 (price ₹20 or more, 1 lakh shares and ₹1 crore traded); the strategies check them every 5 minutes.'),
   tab==='Intraday'?e(UniverseCoverage,{data:l.nifty500}):null),e(ReadinessPanel));
}
function ReadinessPanel(){
 const [state,setState]=useState(null);const [loading,setLoading]=useState(true);
 useEffect(()=>{let live=true;api('/api/v1/market-insights/readiness')
  .then(r=>{if(live)setState(r);}).catch(ex=>{if(live)setState({error:ex.message});})
  .finally(()=>{if(live)setLoading(false);});return()=>{live=false;};},[]);
 return e(Section,{title:'Scanner readiness'},
  loading?e('p',{className:'muted'},'Checking local scan configuration…'):
  state?.error?e(Notice,{warning:true},state.error):
  e('div',null,
   e('div',{className:'scan-diagnostics'},
    e('div',null,'Exchange session now: ',e('b',null,state.market_session_now?'OPEN':'CLOSED / HOLIDAY')),
    e('div',null,'Holiday calendar: ',e('b',null,state.calendar_configured?'NSE’s own list, updated by itself':'Missing')),
    e('div',null,'Dhan credentials: ',e('b',null,state.dhan_credentials_present?'Detected':'Missing')),
    e('div',null,'Cached index sectors: ',e('b',null,state.cached_index_count,' indices / ',state.cached_sector_count,' sectors')),
    e('div',null,'Sector mappings: ',e('b',null,state.mapped_sector_symbols)),
    e('div',null,'Orders: ',e('b',null,'DISABLED'))),
   e('p',{className:'small muted'},'This panel checks infrastructure only. Liquidity discovery runs at 09:45, 10:00 and hourly through 15:00 IST; five-minute stock checks use stored lists.'),
   ...(state.warnings||[]).map((w,j)=>e('p',{className:'small muted',key:j},'• ',w)),
   e('p',{className:'small muted'},'For a read-only Dhan data, option-chain and futures OI test, run CHECK_SCANNER_READINESS.bat from your application folder.')));
}



function PremarketWatch({data={},details=false}){
 const headers=['Symbol','Previous day %','Close','20-day close break','Daily volume ratio','Watch score','Why selected'];
 const group=(title,items)=>e(Section,{title},
  items.length?e('div',{className:'tablewrap'},e('table',{className:'research-table'},
    e('thead',null,e('tr',null,...headers.map(h=>e('th',{key:h},h)))),
    e('tbody',null,...items.map((x,i)=>{
      const v=[x.symbol,x.previous_day_change_pct+'%',price(x.close),
        x.closing_breakout?'UP BREAK':x.closing_breakdown?'DOWN BREAK':'NOT CONFIRMED',
        x.volume_ratio==null?'—':x.volume_ratio+'×',x.score,
        e('details',null,e('summary',null,'Rule evidence'),
           e('ul',null,...(x.reasons||[]).map((reason,j)=>e('li',{key:j},reason))))];
      return e('tr',{key:i},...v.map((value,j)=>e('td',{key:j},value)));
    })))):e('div',{className:'empty'},'No prior-session candidates verified.'));
 const setups=(data.candidates||[]).flatMap(x=>(x.setups||[]).map(p=>({x,p})));
 if(!details)return e(Section,{title:'Shares near a breakout · levels to watch'},
   e('p',{className:'small muted'},(data.rebuilding?'Being rebuilt for the last session':'From the candles of '+(data.previous_session||'the last session')),' · watch levels, not orders. A break is checked live from 09:30.',
     data.coverage_pct!=null&&data.coverage_pct<90?` Only ${data.assessed} of ${data.universe} shares could be read.`:''),
   setups.length?e(Few,{rows:setups},few=>e('div',{className:'tablewrap'},e('table',{className:'research-table'},
       e('thead',null,e('tr',null,...['Share','Setup','Watch above','Watch below','Score'].map(h=>e('th',{key:h},h)))),
       e('tbody',null,...few.map(({x,p},i)=>e('tr',{key:x.symbol+i,title:p.reason},
         e('td',null,e('b',null,x.ticker||x.symbol)),e('td',null,p.strategy+' · '+p.direction),e('td',null,price(p.watch_above)),e('td',null,price(p.watch_below)),e('td',null,p.score))))))):
     e('p',{className:'empty'},data.status&&!data.updated_at?data.status:'No share is near a breakout level today.'));
 return e('div',null,
   e('div',{className:'analyse-selection-grid'},
       group('Biggest gainers of the last session',data.gainers||[]),
       group('Biggest losers of the last session',data.losers||[])),
   data.mixed_data_dates?e(Notice,{warning:true},'Multiple data session dates found; freshness needs checking.'):null,
   e(Section,{title:'What the premarket scan read'},
     e('p',{className:'small'},'Status: ',data.status||'waiting',' · Daily data of ',data.previous_session||'—',' · ',data.assessed??'—',' of ',data.universe??'—',' shares read · ',(data.unavailable_count??0)+(data.insufficient_history??0)+(data.stale_count??0),' without usable data'),
     e(Few,{rows:data.audit||[],first:10},few=>e('div',{className:'tablewrap'},e('table',{className:'research-table'},e('thead',null,e('tr',null,...['Share','Status','Reason'].map(h=>e('th',{key:h},h)))),
       e('tbody',null,...few.map((x,i)=>e('tr',{key:i},e('td',null,x.ticker||x.symbol),e('td',null,x.status),e('td',null,x.reason)))))))));
}
// The six option cells of a setup found on the index: strike, entry, stop and three targets in rupees (server: expiry option_prices).
function optionCells(x){
 const l=x.option_levels;
 if(!l)return [x.spot_entry==null?'—':'index '+x.spot_entry,'—','—','—','—','—'];
 return [l.strike+' '+l.option,...[l.entry,l.stop,...[0,1,2].map(i=>l.targets[i])].map(v=>e('b',null,price(v)))];
}
function OpeningOptionSetups({items=[]}){
 const [index,setIndex]=useState(0);
 const selected=items[Math.min(index,Math.max(0,items.length-1))]||null;
 const names=['Underlying','Strategy','State','Side','CE trigger','PE trigger','Option','Entry ₹','Stop-loss ₹','Target 1 ₹','Target 2 ₹','Target 3 ₹','Option status','Why / latest closes'];
 const rows=items.map((x,i)=>{
   const values=[x.underlying,x.strategy,x.state,x.side||'—',
     x.trigger_ce??'—',x.trigger_pe??'—',...optionCells(x),x.trade_status||'UNVERIFIED',e('div',null,x.reason||'Waiting for scan',e('small',null,' Last closes: ',(x.last_two_closes||[]).join(' / ')||'—'))];
   return e('tr',{key:i},...values.map((v,j)=>e('td',{key:j},v)));
 });
 const table=e('table',{className:'research-table'},
     e('thead',null,e('tr',null,...names.map(n=>e('th',{key:n},n)))),
     e('tbody',null,...rows));
 const chooser=e('select',{value:Math.min(index,Math.max(0,items.length-1)),
      onChange:event=>setIndex(Number(event.target.value))},
      ...items.map((x,i)=>e('option',{key:i,value:i},
         (x.underlying||'Spot')+' · '+x.strategy)));
 return e(React.Fragment,null,
   e(Section,{title:'NEW · First 5m opening range + first red bar Fib'},
     e('p',{className:'small muted'},'First 5m: 0=09:15 low, 1=09:15 high; above 1 CE, below 0 PE. Red bar: exclude 09:15 candle, use first later RED bar, Fib 0=HIGH and 1=LOW; above upper 0.44 CE, below lower 0.56 PE. Two completed 5m closes outside levels required. NO TRADE inside range/band.'),
     items.length?e('div',{className:'tablewrap'},table):
       e('div',{className:'empty'},'Awaiting verified 5-minute spot candles.')),
   selected?e(Section,{title:'5m underlying chart · select instrument and strategy'},
     chooser,
     e('p',{className:'small muted'},'Reference: ',when(selected.reference_at),
       ' · ',selected.orientation||'—',' · ',selected.reason||'—'),
     e('p',{className:'small muted'},'OI: ',selected.oi?.status||'UNAVAILABLE',
       ' · option contract: ',selected.option_contract?
         selected.option_contract.strike+' '+selected.option_contract.side:'NOT VERIFIED',
       ' · quote freshness: NOT VERIFIED'),
     e(PriceChart,{candles:selected.spot_candles||[],fib:selected.fib||null})
   ):null);
}
function FibOptionSetups({items=[]}){
 const [active,setActive]=useState(0);
 const selected=items[Math.max(0,Math.min(active,items.length-1))]||null;
 const heads=['Spot symbol','Strategy','State','Side','0','0.44','0.50','1','Option','Entry ₹','Stop-loss ₹','Target 1 ₹','Target 2 ₹','Target 3 ₹','OI'];
 const rows=items.map((x,i)=>{
   const fib=x.fib||{};
   const values=[x.underlying,x.strategy,x.trade_status||x.state||'WAITING',
      x.side||'—',fib['0']??'—',fib['0.44']??'—',fib['0.5']??'—',fib['1']??'—',
      ...optionCells(x),
      (x.oi?.status||'UNAVAILABLE')+' / '+(x.futures_oi?.status||'UNAVAILABLE')];
   return e('tr',{key:i},...values.map((v,j)=>e('td',{key:j},v)));
 });
 const table=e('table',{className:'research-table'},
   e('thead',null,e('tr',null,...heads.map(k=>e('th',{key:k},k)))),
   e('tbody',null,...rows));
 const explanations=items.map((x,i)=>e('details',{className:'fib-evidence',key:i},
   e('summary',null,(x.underlying||'Underlying')+' · '+x.strategy+' · '+(x.state||'WAITING')),
   e('p',{className:'small muted'},x.reason||'No verified opportunity'),
   e('p',{className:'small muted'},'No-trade zone: ',x.no_trade_zone||'—',
       ' · Reference: ',x.reference?.interval||'—',' · Candle: ',x.reference?.color||'—'),
   e('p',{className:'small muted'},'SMC: ',x.smc?.reason||'Not confirmed'),
   e('p',{className:'small muted'},'Gann support/resistance: ',
      x.gann_wave?.gann?.support??'—',' / ',x.gann_wave?.gann?.resistance??'—',
      ' · wave ',x.gann_wave?.wave?.structure||'UNAVAILABLE'),
   e('p',{className:'small muted'},'Chain OI: ',x.oi?.reason||'Not verified',
       ' · Futures: ',x.futures_oi?.reason||'Not verified'),
   e('p',{className:'small muted'},'Option premium: ',x.premium_status||'UNVERIFIED')));
 return e(React.Fragment,null,
  e(Section,{title:'Additional 09:45 and 12:45 Fib + SMC + OI research'},
    e('p',{className:'small muted'},'Fib levels and entry/stop/targets refer to the spot or cash underlying, NOT option premiums. Requires completed reference candles and 5m confirmations. Missing or contradictory OI blocks verified status.'),
    items.length?e('div',{className:'tablewrap'},table):
      e('div',{className:'empty'},'No Fib reference setups or watch states yet.')),
  selected?e(Section,{title:'Spot / cash 5-minute candlesticks with Fib 0, 0.44, 0.5, 1'},
    e('label',{className:'small muted'},'Reference study: ',
      e('select',{value:Math.max(0,Math.min(active,items.length-1)),
          onChange:ev=>setActive(Number(ev.target.value))},
         ...items.map((x,i)=>e('option',{value:i,key:i},(x.underlying||'Spot')+' · '+x.strategy)))),
    e('p',{className:'small muted'},'Fib lines are drawn on the underlying SPOT/CASH 5m chart; these are not option premium entry or stop prices.'),
    e(PriceChart,{candles:selected.spot_candles||[],fib:selected.fib||null})
   ):null,
  items.length?e(Section,{title:'Fib / SMC evidence and no-trade explanations'},...explanations):null);
}
function IntradayTopTen({items=[]}){
 const headers=['#','Symbol','Side','Rank','Entry trigger','Stop','T1','T2','Stop %','Daily RVOL','15m RVOL'];
 const rows=items.map((x,i)=>{
  const vals=[i+1,x.symbol,x.direction,x.ai_score??'—',price(x.entry),price(x.sl),price(x.t1),price(x.t2),
     x.stop_distance_pct!=null?x.stop_distance_pct+'%':'—',
     x.daily_volume_ratio!=null?x.daily_volume_ratio+'×':'—',
     x.volume_ratio15!=null?x.volume_ratio15+'×':'—'];
  return e('tr',{key:x.symbol+x.direction+i},...vals.map((v,j)=>e('td',{key:j},v)));
 });
 return e(Section,{title:'AI-ready top 10 momentum setups · BUY and SELL'},
  e('p',{className:'small muted'},'Transparent evidence ranking, not a trained ML prediction or win probability. All 11 daily/15m rules and ATR/structure risk checks must pass. Entry is a conditional future trigger; no fill or perfect stop is implied.'),
  items.length?e('div',{className:'tablewrap'},
   e('table',{className:'research-table'},
      e('thead',null,e('tr',null,...headers.map(x=>e('th',{key:x},x)))),
      e('tbody',null,...rows)
   )):e('div',{className:'empty'},'No qualified candidates yet. We never force ten picks.'));
}
function PaperOpportunities({research}){
 const [now,setNow]=useState(Date.now);
 useEffect(()=>{
   if(!research?.items?.length)return;
   const refresh=setInterval(()=>setNow(Date.now()),1000);
   return ()=>clearInterval(refresh);
 },[research]);
 if(!research)return null;
 const items=research.items.filter(r=>Date.parse(r.fill)>now);
 const notes={RULES_ONLY:'Rule-based results are active. Model Health has no promoted model.',
   MODEL_EVIDENCE_UNAVAILABLE:'Model evidence is unavailable. Rule-based results are active.',
   MODEL_REVIEW_REQUIRED:'The paper model needs a freshness review. Rule-based results are active.',
   NO_QUALIFYING_SETUP:'The latest completed scan found no setup with a positive score after costs and uncertainty.'};
 return e(Section,{title:'Model-ranked paper setups'},items.length?
   items.map((r,i)=>{
     const p=r.estimate;
     const pct=v=>(100*v).toLocaleString('en-IN',{maximumFractionDigits:1})+'%';
     const clock=new Date(r.fill).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'});
     return e('div',{key:r.isin,className:'notice'},
       e('strong',null,'#'+(i+1)+' '+r.symbol+' · '+r.direction+' · '+p.score_r.toFixed(3)+' R after uncertainty'),
       e('p',null,(r.instrument?.instrument?r.instrument.instrument+' · ':'')+r.patterns.join(', ')+' · '+r.timeframe+' · rule score '+r.rule_score+' · '+p.regime),
       e('p',null,'Estimated success '+pct(p.probability)+' ('+p.probability_band.map(pct).join(' – ')+') · Expected net '+p.expected_net_r.toFixed(3)+' R · Outcome interval '+p.interval_r.map(x=>x.toFixed(2)).join(' to ')+' R'),
       Number.isFinite(p.projected_friction_r)&&e('p',null,'Projected fees and slippage at this size '+p.projected_friction_r.toFixed(3)+' R · additional cost deducted from rank '+p.additional_friction_r.toFixed(3)+' R'),
       e('p',null,'Paper entry at the first attainable open at '+clock+' IST · stop distance '+price(r.stop_distance)+' · target distance '+price(r.target_distance)+' from the fill'),
       r.indicative_levels&&e('p',null,'Using last close '+price(r.indicative_levels.reference)+' · indicative SL '+price(r.indicative_levels.stop)+' · T1 '+price(r.indicative_levels.target1)+' · T2 extension '+price(r.indicative_levels.target2)+'. The scored exit uses T1.'),
       e('p',null,r.quantity+(r.instrument?.segment==='NSE_FNO'?' contract units':' shares')+' · '+r.size_reason+' · '+p.factors.map(([k,v])=>k+' '+v.toFixed(2)).join(' · ')));
   }):e('p',{className:'muted'},notes[research.status]||'Waiting for the next verified five-minute observation.'));
}
function IntradaySignals({data}){
 const [direction,setDirection]=useState('BUY');
 const isBuy=direction==='BUY';
 const signals=isBuy?(data.buy_signals||[]):(data.sell_signals||[]);
 const preview=isBuy?(data.preview_buy||[]):(data.preview_sell||[]);
 return e(React.Fragment,null,
   e(PaperOpportunities,{research:data.model_opportunities}),
   e(IntradayTopTen,{items:data.ai_top10||[]}),
   e('div',{className:'direction-tabs','role':'tablist','aria-label':'Intraday direction'},
    e('button',{type:'button',role:'tab','aria-selected':isBuy,
      className:'direction-tab '+(isBuy?'is-active buy':''),
      onClick:()=>setDirection('BUY')},
      '↗ Breakout + huge volume — BUY'),
    e('button',{type:'button',role:'tab','aria-selected':!isBuy,
      className:'direction-tab '+(!isBuy?'is-active sell':''),
      onClick:()=>setDirection('SELL')},
      '↘ Breakdown + huge volume — SELL')),
   e(Section,{title:isBuy?'Buy-side breakout candidates':'Sell-side breakdown candidates'},
    e('p',{className:'small muted'},isBuy?
       'Daily bullish momentum: all 8 conditions and 15m EMA20/RSI>60/volume >2× average. Provisional daily candle.':
       'Daily bearish momentum: all 8 conditions and 15m EMA20/RSI<40/volume >2× average. Provisional daily candle.'),
    e(Signals,{items:signals,empty:!data.shortlist_finalized?
      'Awaiting scheduled liquidity shortlist. Liquidity selection is not a trade signal.':
      'No qualifying '+(isBuy?'breakout BUY':'breakdown SELL')+' signals on the locked shortlist.'})),
   data.shortlist_finalized?e(Section,{title:'Stored liquid-stock shortlist — monitored every five minutes'},
       (data.shortlist_symbols||[]).length?
       e('div',{className:'shortlist-chips'},(data.shortlist_symbols||[]).map((name,i)=>
         e('span',{key:i,className:'shortlist-chip'},name))):
       e('p',{className:'small muted'},'No eligible stocks were shortlisted. This is not a trade signal.')):null,
   preview.length?e(Section,{title:isBuy?'Early BUY watchlist — NOT signals':'Early SELL watchlist — NOT signals'},
     e('div',{className:'tablewrap'},e('table',null,
       e('thead',null,e('tr',null,...['Symbol','Rank score','RVOL','Data as of','Status'].map(k=>e('th',{key:k},k)))),
       e('tbody',null,preview.map((x,i)=>e('tr',{key:i},
          e('td',null,x.symbol),e('td',null,x.ranking_score),e('td',null,x.rvol),
          e('td',null,when(x.data_asof)),e('td',null,x.status))))))):null);
}

function SwingOpportunityFinder({data}){
 const [showWatch,setShowWatch]=useState(true);
 const ready=data.opportunity_ready||[];
 const watch=data.opportunity_watch||[];
 function cards(rows,style){
  return rows.map((x,i)=>{
   const gw=x.swing_gann_wave||{};
   const checks=Object.entries(x.checks||{}).map(([k,v])=>
     e('li',{key:k},(v?'PASS':'WAIT')+' · '+k.replaceAll('_',' ')));
   const levels=x.entry==null?
     e('p',{className:'small muted'},'No conditional trade levels until all rules confirm.'):
     e('p',null,'NEXT-SESSION TRIGGER ',price(x.entry),
       ' · SL ',price(x.stop),' · T1 2R ',price(x.target),
       ' · T2 3R ',price(x.target_3r));
   return e('article',{className:'swing-opportunity',key:x.symbol+i},
     e('div',{className:'research-candidate-header'},
       e('strong',null,x.symbol),
       e(Badge,{type:style},x.readiness||'WATCH'),
       e('strong',null,'Score ',x.score??'—',' /100')),
     e('p',null,'Setup: ',x.setup,
       ' · Daily trend: ',x.daily_trend,
       ' · Weekly trend: ',x.weekly_trend),
     e('p',{className:'small muted'},'Daily close ',price(x.close),
       ' · Prior 20d high ',price(x.breakout_level),
       ' · Relative volume ',x.volume_ratio??'—','×',
       ' · RSI14 ',x.rsi14??'—'),
     levels,
     e('p',{className:'small muted'},'EMA21 ',price(x.ema21),
       ' · EMA50 ',price(x.ema50),' · EMA200 ',price(x.ema200),
       ' · Avg traded value ₹',grouped(x.avg_traded_value_lakh),' lakh'),
     e('p',{className:'small muted'},
       'Gann: ',gw.gann?.support??'—',' / ',gw.gann?.resistance??'—',
       ' · Daily/weekly swing: ',gw.wave?.daily_structure||'—',' / ',
          gw.wave?.weekly_structure||'—'),
     e('p',{className:'small muted'},x.fii_evidence_scope||'No verified FII transaction evidence'),
     e('details',null,
       e('summary',null,'Screening conditions and blockers'),
       e('ul',null,...checks),
       e('p',{className:'small muted'},'Not met: ',
         (x.blockers||[]).join(' · ')||'None')));
  });
 }
 return e('div',null,
   e(Section,{title:'NEW · Swing Opportunity Finder (daily + weekly)'},
     e('p',{className:'small muted'},
       'Independent 20-day closing breakouts and EMA21 pullback recovery watches, from completed daily and weekly candles.'),
     e('div',{className:'tile-grid'},
       e(Tile,{title:'READY',value:ready.length}),
       e(Tile,{title:'DEVELOPING WATCH',value:watch.length}),
       e(Tile,{title:'OPPORTUNITIES',value:data.opportunity_count??'—'}),
       e(Tile,{title:'UNIVERSE',value:data.universe??'—',sub:'Mapped '+(data.available_instrument_master??'—')})),
     e(Notice,{warning:true},
       'Research only: no win probability. Triggers are not fills; overnight gaps and circuit risk may bypass stops.'),
     e('label',null,
       e('input',{type:'checkbox',checked:showWatch,
         onChange:event=>setShowWatch(event.target.checked)}),
       ' Show developing watchlist')),
   e(Section,{title:'Conditional READY setups · 2R and 3R'},
     ready.length?e('div',{className:'swing-opportunities'},...cards(ready,'positive')):
       e('div',{className:'empty'},'No completed breakout or pullback currently meets all rule and risk guards.')),
   showWatch?e(Section,{title:'Developing swing watches · no entry levels'},
     watch.length?e('div',{className:'swing-opportunities'},...cards(watch,'warning')):
       e('div',{className:'empty'},'No developing watch candidates in the sampled universe.')):null
 );
}
function SwingGuideLayer({data}){
 const rows=data.guide_layer||[];
 const table=e('table',{className:'research-table'},
   e('thead',null,e('tr',null,
      ...['Stock','PDF setups','Status','NIFTY RS','RS rank','Conditional entry',
         '2×ATR stop','2R target','Vol ratio','Why / exit']
       .map(v=>e('th',{key:v},v)))),
   e('tbody',null,...rows.map((x,i)=>e('tr',{key:x.symbol+i},
      e('td',null,e('strong',null,x.symbol)),
      e('td',null,(x.matched_setups||[]).join(' · ')),
      e('td',null,x.readiness||'WATCH'),
      e('td',null,x.rs_score==null?'UNAVAILABLE':x.rs_score+'%'),
      e('td',null,x.rs_rank_percentile==null?'—':x.rs_rank_percentile+'th percentile'),
      e('td',null,price(x.entry)),
      e('td',null,price(x.stop)),
      e('td',null,price(x.target_2r)),
      e('td',null,x.volume_ratio==null?'—':x.volume_ratio+'×'),
      e('td',null,e('details',null,e('summary',null,'Review evidence'),
        e('p',{className:'small muted'},'Daily data ',when(x.asof),
          ' · ',x.freshness,' · Turnover ₹',grouped(x.average_turnover_cr),' Cr'),
        e('p',{className:'small muted'},'Blockers: ',(x.blockers||[]).join(' · ')||'None'),
        e('p',{className:'small muted'},x.note),
        e('ul',null,...Object.entries(x.exit_rules||{}).map(([k,v])=>
          e('li',{key:k},k+': '+v)))))))));
 return e(Section,{title:'NEW · Swing Trading Guide — four setups + NIFTY relative strength'},
   e('p',{className:'small muted'},'20 EMA pullback · tight-base 20-day breakout · RSI(2) oversold dip · Bollinger volatility squeeze. ',
      'NIFTY-relative 63/126-session returns rank the mapped Dhan sample. Completed daily bars only.'),
   e('p',{className:'small muted'},'Detected ',data.guide_layer_count??0,
      ' · Conditional research ',data.guide_layer_conditional??0,
      ' · Benchmark ',data.guide_benchmark_status||'NOT LOADED',
      ' · ',data.guide_rs_universe||'Sampled mapped symbols only'),
   e(Notice,{warning:true},
     'Conditional BUY-stop levels are next-session research triggers, not fills. ',
     'Earnings/events, ASM/GSM and gaps may invalidate trades. Position sizing and win probability require user risk settings and backtesting.'),
   rows.length?e('div',{className:'tablewrap'},table):
     e('p',{className:'empty'},'No completed-candle PDF strategy matches in the current sampled universe.'));
}
function SwingTrades({data}) {
 const rows=data.signals||[];
 const cols=['Symbol','Strategy','Entry','Stop','Target 2R','Target 3R','Risk:Reward','Volume ratio','Trend strength','Gann support','Gann resistance','D/W Wave','Time cycle'];
 const tbody=e('tbody',null,...rows.map((x,i)=>{
   const gw=x.swing_gann_wave||{},wave=gw.wave||{},cycles=gw.time_cycle||{};
   const values=[x.symbol,x.strategy,price(x.entry),price(x.stop),
     price(x.target),price(x.target_3r),x.risk_reward??'—',
     x.volume_ratio==null?'—':x.volume_ratio+'×',x.trend_strength??'—',
     gw.gann?.support??'—',gw.gann?.resistance??'—',
     (wave.daily_structure||'—')+' / '+(wave.weekly_structure||'—'),
     'D '+((cycles.near_daily_sessions||[]).join(',')||'—')+
       ' · W '+((cycles.near_weekly_bars||[]).join(',')||'—')];
   return e('tr',{key:i},...values.map((v,j)=>e('td',{key:j},v)));
 }));
 const table=e('table',{className:'research-table'},e('thead',null,e('tr',null,...cols.map(k=>e('th',{key:k},k)))),tbody);
 return e('div',null,
  e('p',{className:'small muted'},'Completed daily and weekly candles only. Gann price levels, pivot-based trading-day/week cycles and confirmed swing geometry are additional research evidence, not trade filters, win probabilities or predictive Elliott counts. Original 2R/3R levels are unchanged.'),
  e('p',{className:'small muted'},'Status: ',data.status||'Waiting',' · Updated: ',when(data.updated_at),' · Universe: ',data.universe??'—',
   ' / ',data.available_instrument_master??'—',' available cash stocks'),
  e(Section,{title:'Swing setups · ranked by Risk:Reward and trend strength'},
    rows.length?e('div',{className:'tablewrap'},table):e('div',{className:'empty'},'No qualified swing setup from completed daily candles.')));
}
function MultibaggerResearch({data}) {
 const [minCap,setMinCap]=useState(300);
 const [maxCap,setMaxCap]=useState(20000);
 const [showUnverified,setShowUnverified]=useState(true);
 const scored=(data.candidates||[]).map(x=>{
   const capStatus=x.market_cap_cr==null?'UNVERIFIED':x.market_cap_cr>=minCap&&x.market_cap_cr<=maxCap?'PASS':'FAIL';
   return {...x,capStatus,eligible:!!x.eligible&&capStatus==='PASS'};
 });
 const rows=scored.filter(x=>showUnverified||x.eligible);
 const criterion=x=>e('div',{className:'criterion',key:x.id},
   e('span',null,x.label,' · ',x.source||'Unverified source'),
   e('span',{className:'small muted'},x.status,' · ',x.points??0,' point'));
 const cards=rows.map((x,i)=>{
   const details=e('details',null,
     e('summary',null,'Show score breakdown and eligibility checks'),
     e('h4',null,'Scored technical and fundamental criteria'),
     ...(x.criteria||[]).map(criterion),
     e('h4',null,'Mandatory eligibility guards'),
     ...(x.guards||[]).map(criterion),
     e('p',null,'Market-cap range: ',x.capStatus));
   return e('article',{className:'research-candidate',key:x.symbol+i},
     e('div',{className:'research-candidate-header'},
       e('strong',null,x.symbol),e('strong',null,x.score,' / ',x.score_max,' points'),
       e(Badge,{type:x.eligible?'positive':'warning'},x.eligible?'ELIGIBLE':x.eligibility_status==='BLOCKED'||x.capStatus==='FAIL'?'BLOCKED':'UNVERIFIED')),
     e('p',{className:'small muted'},'Close: ',price(x.last_close),
       ' · Market cap: ',x.market_cap_cr==null?'UNVERIFIED':'₹'+x.market_cap_cr.toLocaleString('en-IN')+' cr',
       ' · Avg traded value: ',x.avg_daily_traded_value_lakh==null?'UNVERIFIED':'₹'+grouped(x.avg_daily_traded_value_lakh)+' lakh',
       ' · As of: ',when(x.asof)),
     details);
 });
 return e('div',null,
   e(Notice,{warning:true},'Long-term research only. Market cap, fundamentals, ASM/GSM and circuit flags must be sourced and dated; missing information blocks eligibility.'),
   e(Section,{title:'Market capitalization filter · ₹ crore'},
     e('div',{className:'cap-controls'},
       e('label',null,'Minimum: ',minCap.toLocaleString('en-IN'),
         e('input',{type:'range',min:0,max:50000,step:100,value:minCap,onChange:v=>setMinCap(Math.min(Number(v.target.value),maxCap))})),
       e('label',null,'Maximum: ',maxCap.toLocaleString('en-IN'),
         e('input',{type:'range',min:0,max:50000,step:100,value:maxCap,onChange:v=>setMaxCap(Math.max(Number(v.target.value),minCap))}))),
     e('label',null,e('input',{type:'checkbox',checked:showUnverified,onChange:v=>setShowUnverified(v.target.checked)}),
       ' Include blocked/unverified candidates for review')),
   e('p',{className:'small muted'},'Status: ',data.status||'Waiting',' · Reviewed: ',scored.length,
     ' · Fully eligible at selected cap: ',scored.filter(x=>x.eligible).length,
     ' · Sampled: ',data.universe??'—',' / ',data.available_instrument_master??'—',
     ' · Updated: ',when(data.updated_at)),
   e(Section,{title:'Multibagger score breakdown'},
     cards.length?e('div',{className:'research-candidates'},...cards):e('div',{className:'empty'},'No candidates to show yet.')));
}
function App(){
 const [exitState,setExitState]=useState('idle');const [exitError,setExitError]=useState('');
 const onExit=async()=>{
  if(exitState!=='idle'||!window.confirm('Exit BharatSignal and stop all background scans? Start it again with START.bat.'))return;
  setExitState('busy');setExitError('');
  try{const c=await api('/api/v1/app/control');if(!c.can_exit)throw Error('Exit needs the updated launcher. Restart the application once after installing this update.');
   await api('/api/v1/app/exit',{method:'POST',headers:{'X-App-Control':c.token}});setExitState('requested');
  }catch(ex){setExitError(ex.message);setExitState('idle');}
 };
 const [active,setActive]=useState(()=>{const t=renamed(new URLSearchParams(location.search).get('tab'));return t&&Object.hasOwn(route,t)?t:'Dashboard';});const [theme,setTheme]=useState(localStorage.getItem('bharat-theme')||'dark');
 const [health,setHealth]=useState({status:'Connecting…',read_only:true});const [data,setData]=useState({});const [busy,setBusy]=useState(false);const [error,setError]=useState('');
 const [refreshBusy,setRefreshBusy]=useState(false);const [refreshError,setRefreshError]=useState('');
 // A printed report holds every part of it, also the closed ones; they close again afterwards.
 useEffect(()=>{let opened=[];const all=()=>{opened=[...document.querySelectorAll('.ta details:not([open]),.fa-report details:not([open])')];opened.forEach(d=>{d.open=true;});},back=()=>{opened.forEach(d=>{d.open=false;});opened=[];};
  window.addEventListener('beforeprint',all);window.addEventListener('afterprint',back);return()=>{window.removeEventListener('beforeprint',all);window.removeEventListener('afterprint',back);};},[]);
 useEffect(()=>{if(location.search)history.replaceState(null,'',location.pathname);},[]);      // a desktop notification opened the page on its tab
 useEffect(()=>{document.documentElement.dataset.theme=theme;localStorage.setItem('bharat-theme',theme);},[theme]);
 useEffect(()=>{if(exitState==='requested')return;let alive=true;const load=async()=>{try{const h=await api('/api/v1/health');if(alive)setHealth(h);}catch{if(alive)setHealth({status:'OFFLINE',read_only:true});}};load();const id=setInterval(load,15000);return()=>{alive=false;clearInterval(id);};},[exitState]);
 useEffect(()=>{if(exitState==='requested'||active==='AI Dash board'||active==='Analyse'||active==='Scanner'||active==='Positional'||active==='Fundamental Analysis'||active==='Technical Analysis'||active==='Institutional Research')return;let alive=true;const load=async()=>{try{const d=await api('/api/v1/market-insights/'+route[active]);if(alive){setData(d);setError('');}}catch(ex){if(alive)setError(ex.message);}};load();const id=setInterval(load,20000);return()=>{alive=false;clearInterval(id);};},[active,exitState]);
 const onRefresh=async()=>{
  if(refreshBusy)return;
  setRefreshBusy(true);setRefreshError('');
  try {
   const result=await api('/api/v1/market-insights/dashboard/refresh',{method:'POST'});
   if(result.status!=='STARTED')throw Error(result.error||'Unable to start refresh');
  } catch(ex) {
   setRefreshError(ex.message||'Dhan refresh failed');setRefreshBusy(false);
  }
 };
 useEffect(()=>{
  if(!refreshBusy||exitState==='requested')return;
  let alive=true;
  const poll=async()=>{
   try {
    const h=await api('/api/v1/health');
    if(!alive)return;
    setHealth(h);
    const state=h.manual_refresh||{};
    if(state.status==='RUNNING'||state.status==='IDLE')return;
    setRefreshBusy(false);
    if(state.status!=='SUCCEEDED')setRefreshError(state.message||state.status||'Refresh failed');
    const d=await api('/api/v1/market-insights/dashboard');
    if(alive&&active==='Dashboard')setData(d);
   } catch(ex){if(alive){setRefreshBusy(false);setRefreshError(ex.message);}}
  };
  poll();const id=setInterval(poll,2500);
  return()=>{alive=false;clearInterval(id);};
 },[refreshBusy,active,exitState]);
 const searchVersion=useRef(0);
 const onSearch=async(symbol,expiry)=>{const v=++searchVersion.current;setBusy(true);setError('');try{const response=await api('/api/v1/market-insights/analyse?symbol='+encodeURIComponent(symbol.trim())+(expiry?'&expiry='+encodeURIComponent(expiry):''));if(v===searchVersion.current){lastSearch.current={symbol:symbol.trim(),expiry};setData(response);}}catch(ex){if(v===searchVersion.current){setData({});setError(ex.message);}}finally{if(v===searchVersion.current)setBusy(false);}};
 // A chart that was analysed keeps updating while its market is open, without the busy state and without new track-record entries.
 const lastSearch=useRef(null);
 useEffect(()=>{
  if(active!=='Analyse'||!data.symbol||!data.live)return;
  let alive=true;
  const id=setInterval(async()=>{
   const q=lastSearch.current,v=searchVersion.current;if(!q)return;
   try{const r=await api('/api/v1/market-insights/analyse?symbol='+encodeURIComponent(q.symbol)+(q.expiry?'&expiry='+encodeURIComponent(q.expiry):'')+'&refresh=1');
    if(alive&&v===searchVersion.current&&r.symbol)setData({...r,refreshed_at:Date.now()});}
   catch(ex){if(alive&&v===searchVersion.current)setData(d=>({...d,refresh_error:ex.message}));}
  },60000);
  return()=>{alive=false;clearInterval(id);};
 },[active,data.symbol,data.live]);
 const select=label=>{if(label===active)return;searchVersion.current++;setBusy(false);setActive(route[label]?label:'Dashboard');setError('');setData({});};
 const openFundamental=symbol=>{sessionStorage.setItem('fa-symbol',symbol);select('Fundamental Analysis');};
 useEffect(()=>{const go=ev=>{const {tab,symbol}=ev.detail||{};if(!route[tab])return;if(symbol)sessionStorage.setItem(tab==='Technical Analysis'?'ta-symbol':tab==='Institutional Research'?'ir-symbol':'fa-symbol',symbol);select(tab);};window.addEventListener('open-tab',go);return()=>window.removeEventListener('open-tab',go);});
 // One main list a tab. Every other list, with its own test result, is a button and loads when it is opened (the user, 31 Dec 2026).
 const p=health.data_layer?.profile||{},q=health.data_layer?.quota||{},dataProblem=!!(p.error||q.quota_warning||q.last_error)||active==='Model Health';
 const evidence=()=>{const n=evidenceCount(data.phase4);return n?['Setup evidence',()=>e(TabEvidence,{info:data.phase4}),n]:null;};
 const regimes=data.phase4?.oi_regimes||[];
 const oi=()=>regimes.length?['Futures open interest',()=>e(FuturesOI,{rows:regimes}),regimes.length]:null;
 const scan=()=>['Scan status',()=>e(ScanStatus,{tab:active,data})];
 const smart=()=>['Smart money',()=>e(SmartMoneyPanel,{tab:SMART_TABS[active]})];
 // Results of the last scan say so when they were restored from an earlier run.
 const scanned=content=>e(React.Fragment,null,data.restored_note?e('p',{className:'small muted'},data.restored_note):null,content);
 const count=(...lists)=>lists.reduce((n,x)=>n+(x?.length||0),0);
 const PAGES={
  'Dashboard':()=>e(Dashboard,{data,onRefresh,refreshBusy,refreshState:health.manual_refresh,refreshError}),
  'AI Dash board':()=>e(React.Suspense,{fallback:e('p',null,'Opening AI Dash board…')},e(AiDashboard)),
  'Track Record':()=>e(TrackRecord,{data}),
  'Model Health':()=>e(ModelHealth,{data}),
  'Scanner':()=>e(ScannerPanel,{onAnalyse:symbol=>{select('Analyse');onSearch(symbol);}}),
  'Analyse':()=>e(Analyse,{data,onSearch,busy}),
  'Fundamental Analysis':()=>e(FundamentalAnalysis),
  'Technical Analysis':()=>e(TechnicalAnalysis),
  'Institutional Research':()=>e(InstitutionalResearch),
  // Every tool is opened for the index chosen at the top, Crude Oil included.
  'Index Options':()=>e(IndexDesk,{tools:[['Strike reading',n=>e(StrikeOI,{name:n})],['Smart money',n=>e(Buildup,{name:n})],['Seven checks',n=>e(EntryCheck,{name:n})],['Expiry tool',n=>e(Expiry,{tab:'index',name:n})],
     ['Breakout and retest',n=>e(OptionRetest,{tab:'index',only:n})],['ATM premium',n=>{const rows=(data.premium_rows||[]).filter(x=>plainName(x.underlying)===n);return e(React.Fragment,null,e(EntryCheck,{name:n,levelsOnly:true}),rows.length?e(IndexPremium,{rows}):null);}],['Order flow',n=>e(IndexOrderFlowPanel,{name:n})]]}),
  'Premarket analysis':()=>e(React.Fragment,null,e(NextDay),e(PremarketWatch,{data}),
    e(Tools,{tools:[['Pre-open list 09:08',()=>e(PreOpenImbalance,{tab:'pre-market'})],['Live breaks from 09:30',()=>e(PremarketFollowthrough)],evidence(),['Last session’s movers',()=>e(PremarketWatch,{data,details:true})]]})),
  'Intraday':()=>e(React.Fragment,null,e(StrongStocks,{tab:'intraday'}),
    e(Tools,{tools:[['25% stretch',()=>e(Stretch0930)],['Institutions 09:30',()=>e(OpeningTop5)],['Pre-open list',()=>e(PreOpenImbalance,{tab:'intraday'})],['Sectors',()=>e(SectorFlow)],
     ['Breakout signals',()=>scanned(e(IntradaySignals,{data})),count(data.buy_signals,data.sell_signals)],smart(),evidence(),scan()]})),
  'BTST':()=>e(React.Fragment,null,e(BTSTClosingStrength,{confirmed:true}),e(GapFinder),
    e(Tools,{tools:[['Closing strength',()=>e(BTSTClosingStrength)],['Rule candidates',()=>scanned(e(Section,{title:'Rule-based candidates'},e(Signals,{items:data.signals||[],empty:data.status||'No qualifying signals.'}))),count(data.signals)],evidence(),scan()]})),
  'Swing Trades':()=>e(React.Fragment,null,e(MyRules,{tab:'swing'}),
    e(Tools,{tools:[['Strong stocks',()=>e(StrongStocks,{tab:'swing'})],['Weekly watchlist',()=>e(WeeklyWatch)],['Inside candle',()=>e(OwnSetups,{tab:'swing',setup:'inside'})],['9-21 EMA pullback',()=>e(OwnSetups,{tab:'swing',setup:'pullback'})],['Triple EMA',()=>e(TripleEma)],['Swing setups',()=>e(SwingSetups)],['25% stretch, one week',()=>e(StretchSwing)],['Breakout and pullback',()=>scanned(e(SwingOpportunityFinder,{data})),count(data.opportunity_ready)],
     ['Four guide setups',()=>scanned(e(SwingGuideLayer,{data})),count(data.guide_layer)],['Ranked by reward',()=>scanned(e(SwingTrades,{data})),count(data.signals)],smart(),evidence(),scan()]})),
  'Positional':()=>e(React.Fragment,null,e(MyRules,{tab:'positional'}),
    e(Tools,{tools:[['Strong stocks',()=>e(StrongStocks,{tab:'positional'})],['Growing faster (TTM sales)',()=>e(GrowthSwing)],['Bollinger squeeze',()=>e(OwnSetups,{tab:'positional',setup:'squeeze'})],['Positional scan',()=>e(PositionalPanel)],['Scorecard',()=>e(ScorecardShortlist,{style:'positional',onOpen:openFundamental})],smart()]})),
  'Multibagger':()=>e(React.Fragment,null,e(MyRules,{tab:'multibagger'}),
    e(Tools,{tools:[['Best growth companies',()=>e(StrongStocks,{tab:'multibagger'})],['Quality and growth (QGLP)',()=>e(QGLPPanel)],['Scorecard',()=>e(ScorecardShortlist,{style:'multibagger',onOpen:openFundamental})],['Score breakdown',()=>scanned(e(MultibaggerResearch,{data})),count(data.candidates)],smart(),evidence()]})),
  'F&O Stocks':()=>e(React.Fragment,null,e(OpenPaper),e(FnoMovers),
    e(Tools,{tools:[['Paper trade',()=>e(FnoPaper)],['Expiry tool',share=>e(Expiry,{tab:'stocks',start:share})],['25% stretch',()=>e(Stretch0930,{tab:'fno'})],['Institutions 09:30',()=>e(OpeningTop5,{tab:'fno'})],['Pre-open list',()=>e(PreOpenImbalance,{tab:'fno'})],
     ['Breakout and retest',()=>e(OptionRetest,{tab:'stocks'})],['Top 8 options',()=>scanned(e(React.Fragment,null,e(PaperOpportunities,{research:data.model_opportunities}),e(Section,{title:'Top 8 qualifying F&O stock options'},
       e('p',{className:'small muted'},'Premiums are worked examples until the quote time and expiry are checked. No trade is placed.'),
       ...(data.signals||[]).map(x=>e('p',{key:x.underlying,className:'small'},`#${x.selection_rank??'—'} ${x.underlying} · Rule quality ${x.selection_score??'—'}/100 · Spread ${x.option_spread_pct??'—'}% · `,(x.selection_reasons||[]).join(' · '))),
       e(Signals,{items:data.signals||[],empty:data.status||'No qualifying signals.'})))),count(data.signals)],smart(),oi(),evidence(),scan()]})),
  'FII Stock Deals':()=>{const named=count(data.bought,data.sold);return e(React.Fragment,null,named?e(FIIStockDealsPanel):null,e(FIIHoldingsPanel),named?null:e(Tools,{tools:[['NSE bulk and block deals',()=>e(FIIStockDealsPanel)]]}));}};
 const page=()=>e(React.Fragment,{key:active},(PAGES[active]||PAGES.Dashboard)());
 if(exitState==='requested')return e('main',{className:'content'},e('section',{className:'panel',style:{padding:32}},e('h1',null,'Exit requested'),e('p',null,'BharatSignal is shutting down its local server and background scans. You can close this browser tab.'),e('p',null,'To open it again, double-click START.bat. Your settings and saved data are retained.')));
 return e('div',{className:'shell'},
  e('aside',{className:'sidebar'},e('div',{className:'brand'},e('div',{className:'brand-icon'},'B'),e('div',null,e('strong',null,'BHARATSIGNAL'),e('small',null,'FUSION · PRO'))),
   e('nav',{'aria-label':'Tabs'},NAV_GROUPS.map(([group,labels])=>e('div',{className:'nav-group',key:group},e('div',{className:'nav-caption'},group),
    labels.map(label=>e('button',{className:'nav-item '+(active===label?'selected':''),key:label,'aria-current':active===label?'page':undefined,onClick:()=>select(label)},e('span',{className:'nav-icon','aria-hidden':'true'},ICON[label]),label))))),
   e('div',{className:'sidebar-bottom'},e('span',{className:'dot '+(health.status==='CONNECTED'?'green':'amber')}),e('span',null,health.status||'Waiting'),e('p',null,'Local only · Read-only'))),
  e('div',{className:'workspace'},
   e('header',{className:'topbar'},e('div',{className:'topbar-title'},e('small',{className:'muted'},(NAV_GROUPS.find(g=>g[1].includes(active))||['Market insights'])[0]),e('h1',null,active)),
    e('div',{className:'top-actions'},e(HelpButton,{tab:active}),e(NotificationCenter,{onOpen:select}),e(Badge,{type:health.token?.expired?'negative':health.status==='CONNECTED'?'positive':'warning'},'DHAN · '+(health.token?.expired?'TOKEN EXPIRED':health.status||'…')),e('button',{className:'theme-btn',onClick:()=>setTheme(theme==='dark'?'light':'dark')},theme==='dark'?'☀ Light':'☾ Dark'),e('button',{className:'theme-btn',onClick:onExit,disabled:exitState==='busy',title:'Stop the local app and background scans'},exitState==='busy'?'Exiting…':'Exit'))),
   e('main',{className:'content'},
    health.token?.expired?e('div',{className:'notice warning token-banner',role:'alert'},e('b',null,'Dhan token expired'),health.token.expires_at?' at '+when(health.token.expires_at):'',
      '. Live prices, scans and the 09:40 list are paused. Generate a new access token in Dhan Web, paste it into .env as DHAN_ACCESS_TOKEN and restart the app.'):
     health.token?.expires_soon?e('div',{className:'notice warning token-banner'},'The Dhan token expires at '+when(health.token.expires_at)+'. Renew it in Dhan Web before then.'):null,
    health.holidays&&!health.holidays.known?e('div',{className:'notice warning token-banner',role:'alert'},e('b',null,'NSE’s '+health.holidays.year+' holiday list is not here yet'),'. The scheduled scans wait for it; the app asks NSE again every hour.'):null,
    dataProblem&&active!=='Index Options'?e('div',{className:'utility-bar'},e(DataHealth,{data:health.data_layer,holidays:health.holidays})):null,
    exitError?e(Notice,{warning:true},exitError):null,
    error?e(Notice,{warning:true},error):null,
    data.phase4?.square_off_review?e(Notice,{warning:true},'15:00 cash square-off: check any open positions.'):null,
    page(),
    e('div',{className:'footer'},e('p',null,RISK)))));
}

createRoot(document.getElementById('root')).render(e(App));

