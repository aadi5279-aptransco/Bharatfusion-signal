import {grouped,when} from './format.js';
import TabEvidence from './tab_evidence.js';
import ModelHealth from './model_health.js';
import PatternInspector from './patterns.js';
import DataHealth from './data_health';
import IndexPremium from './index_premium';
import UniverseCoverage from './universe';
import React, {useEffect,useMemo,useRef,useState} from 'react';
import StrongStocks,{MoreLists} from './strong_stocks.jsx';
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
import IndexScanStatus from './index_scan_status.js';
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
import StretchSwing from './stretch_swing.jsx';
import FundamentalAnalysis from './fundamental.jsx';
import TechnicalAnalysis from './technical.jsx';
import InstitutionalResearch from './research.jsx';
import {FnoPaper} from './paper_trades.jsx';
import StrikeOI from './strike_oi.jsx';
import Expiry from './expiry.jsx';
import Buildup from './buildup.jsx';
import EntryCheck from './entry_check.jsx';
import FnoMovers from './fno_movers.jsx';
import HelpButton from './help.jsx';
import ScorecardShortlist from './scorecard.jsx';
import ParticipantTrend from './participant_trend.jsx';
// The short list of strong shares leads these tabs; everything else on them is folded below it (the user, 30 Dec 2026).
const STRONG_TABS={'Intraday':'intraday','Swing Trades':'swing','Positional':'positional','Multibagger':'multibagger'};
const SMART_TABS={'Intraday':'intraday','F&O Stocks':'fno','Swing Trades':'swing','Positional':'positional','Multibagger':'multibagger'};
const AiDashboard=React.lazy(()=>import('./ai_dashboard.jsx'));
const e=React.createElement;
const RISK='Rule-based analytics, not investment advice. Entries and targets are not guaranteed. Trading carries risk of loss. No orders are placed.';
const tabs=[['Dashboard','▦'],['AI Dash board','◈'],['Scanner','▤'],['Positional','◈'],['Analyse','⌕'],['Pre-Market 8 AM','☼'],['Intraday','↗'],['BTST','◷'],['FII Stock Deals','⇄'],['Index Options','⌁'],['F&O Stocks','≋'],['Swing Trades','↝'],['Multibagger','✦'],['Fundamental Analysis','§'],['Technical Analysis','⟋'],['Institutional Research','◎'],['Track Record','▤'],['Model Health','◉']];
const NAV_GROUPS=[['Overview',['Dashboard','AI Dash board','Track Record','Model Health']],
 ['Trade ideas',['Pre-Market 8 AM','Intraday','BTST','Swing Trades','Positional','Multibagger']],
 ['Derivatives',['Index Options','F&O Stocks']],
 ['Research',['Scanner','Analyse','Fundamental Analysis','Technical Analysis','FII Stock Deals']],
 ['Institutional Research',['Institutional Research']]];
const ICON=Object.fromEntries(tabs);
const route={'Institutional Research':'research','Fundamental Analysis':'fundamental','Technical Analysis':'technical','AI Dash board':'ai-dashboard','Model Health':'model-health','Scanner':'scanner','Positional':'positional','Dashboard':'dashboard','Analyse':'analyse','Pre-Market 8 AM':'pre-market','Intraday':'intraday','BTST':'btst','FII Stock Deals':'fii-stock-deals','Index Options':'index-options','F&O Stocks':'fo-stocks','Swing Trades':'swing-trades','Multibagger':'multibagger','Track Record':'track-record'};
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
 return e(Section,{title:'Participant positioning · NSE FII / Pro / Retail',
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
         'The scanner will retry after NSE publishes its end-of-day reports.'),
    e(ParticipantTrend)),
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
 const asof=data.data_asof?new Date(data.data_asof).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',dateStyle:'medium',timeStyle:'short'}):'Not available';
 const refreshed=data.updated_at?new Date(data.updated_at).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',dateStyle:'medium',timeStyle:'short'}):'Never';
 const lastSession=data.session_date||'Unknown';
 const mode=data.not_live?'Historical — NOT LIVE':data.data_asof?'Completed session candles':'Not loaded';

 const indices=data.indices||[],sectors=data.sectors||[];
 const find=(v)=>indices.find(x=>(x.symbol||'').toUpperCase().replace(/[^A-Z0-9]/g,'').includes(v));
 const nifty=find('NIFTY'),sensex=find('SENSEX');
 return e(React.Fragment,null,
  e('div',{className:'manual-toolbar'},
   e('div',null,e('strong',null,'Dhan market data'),e('p',{className:'muted small'},'Last completed candle: ',asof,' IST · Session: ',lastSession,' · Fetched: ',refreshed),
      e('p',{className:'muted small'},'Mode: ',mode,' · Manual refresh fetches completed candles only, even after market close.')),
   e('button',{type:'button',className:'refresh-btn',disabled:refreshBusy,onClick:onRefresh},refreshBusy?'Refreshing Dhan…':'↻ Refresh Market Data')),
  refreshError?e(Notice,{warning:true},refreshError):null,
  refreshState?.status==='NO_DATA'||refreshState?.status==='FAILED'?e(Notice,{warning:true},refreshState.message||'Market data unavailable.'):null,
  data.not_live&&data.data_asof?e(Notice,{warning:true},'HISTORICAL SNAPSHOT — NOT LIVE. Bias and changes refer to the completed session dated '+lastSession+'. Do not use these as live entry signals.'):null,
  e('div',{className:'trend-meter-grid'},...(indices.length?indices:[{symbol:'NIFTY 50'},{symbol:'SENSEX'}]).map(x=>e(TrendMeter,{key:x.symbol,title:x.symbol+' TREND',bias:(x.trend||x).bias,score:(x.trend||x).score,sessionPoints:x.session_points,sessionChange:x.session_change,dayPoints:x.day_points,dayChange:x.day_change,prevClose:x.prev_close,asof:x.asof||data.data_asof,historical:!!(x.not_live??data.not_live)}))),
  e('div',{className:'tile-grid trend-meter-summary'},e(Tile,{title:'SECTORS AVAILABLE',value:sectors.length,sub:'Dhan sector indices'}),e(Tile,{title:'MARKET DATA',value:data.status||'No connection',sub:when(data.updated_at,'Not updated')})),
  e(ParticipantPositioning),
  e('div',{className:'split'},
   e(Section,{title:'Index bias & underlying rules'},indices.length?indices.map((x,i)=>e('div',{className:'bias',key:i},
    e('div',{className:'bias-head'},e('b',null,x.symbol),e(Badge,{type:(x.trend||x).bias==='Uptrend'?'positive':(x.trend||x).bias==='Downtrend'?'negative':''},(x.trend||x).bias),e(Text,{muted:true},`Score ${(x.trend||x).score??'N/A'}`)),
    e('ul',{className:'reasons'},...((x.trend||x).reasons||[]).map((r,k)=>e('li',{key:k},r))),
    ((x.trend||x).warnings||[]).length?e('p',{className:'small muted'},(x.trend||x).warnings.join(' · ')):null)):e('p',{className:'muted'},'Connect Dhan and provide current completed index candles to calculate bias.')),
   e(Section,{title:'Sector momentum heatmap'},sectors.length?e('div',{className:'heatmap'},sectors.map((s,i)=>e('div',{className:'heat',key:i,style:{background:s.session_change>=0?'var(--heat-green)':'var(--heat-red)'}},e('b',null,s.sector),e('strong',null,`${s.session_change>0?'+':''}${s.session_change}%`),e('small',null,`vs NIFTY ${s.relative_strength??'—'}%`),Number.isFinite(s.day_change)?e('small',null,`Day ${s.day_change>0?'+':''}${s.day_change}% incl. gap`):null))):e('div',{className:'empty'},'Sector data unavailable. Rankings will appear only when Dhan provides verified sector candles.'))));
}
function AnalyseChooser({onSelect,busy}){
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
  e('div',{className:'analyse-choices'},
   ...(rows||[]).map((x,i)=>e('button',{key:i,type:'button',disabled:busy,
      className:'mover-button',onClick:()=>onSelect(x.symbol)},
      e('strong',null,x.symbol),
      x.change_pct==null?null:e('span',{className:x.change_pct>0?'gain':'loss'},
          (x.change_pct>0?'+':'')+x.change_pct.toFixed(2)+'%')))));
 return e('div',null,
  e('button',{type:'button',onClick:()=>setRefresh(v=>v+1)},'Refresh top movers'),
  e('datalist',{id:'analyse-fno-symbol-options'},
    ...(choices?.fno_symbols||[]).map((x,i)=>
      e('option',{key:i,value:x.ticker||x.symbol,label:x.symbol},
        x.symbol))),
  error?e(Notice,{warning:true},'Mover list unavailable: '+error):null,
  choices?e('div',null,
    e('p',{className:'small muted'},'Dhan quote coverage ',choices.coverage,'/',choices.universe,
       ' · ',when(choices.asof),' · ',choices.stale?'Market closed / stale snapshot':'Trading session'),
    e('div',{className:'analyse-selection-grid'},
      group('Indices and Crude Oil',choices.indices),
      group('Top 20 gainers',choices.gainers),
      group('Top 20 losers',choices.losers))):null,
  e('p',{className:'small muted'},
    'Manual F&O stock: type the Dhan stock name or exchange ticker in the search box below. Start typing to see mapped symbols.'));
}
function AnalyseATM({data}){
 const atm=data.smc_atm||data.atm_recommendation||{},contract=atm.contract;
 const levels=atm.entry!=null&&atm.sl!=null&&atm.t1!=null&&atm.t2!=null;
 return e(Section,{title:'SMC expert model · ATM option research'},
  e('div',{className:'tile-grid'},
    e(Tile,{title:'ATM STRIKE',value:atm.atm_strike==null?'—':price(atm.atm_strike),
      sub:contract?.expiry?'Expiry '+contract.expiry:'Expiry '+(data.expiry||'not verified')}),
    e(Tile,{title:'DIRECTION',value:atm.direction||'NO TRADE',
      sub:atm.signal_source||'Awaiting completed price confirmation'}),
    e(Tile,{title:'OPTION CONTRACT',value:contract?.symbol||'UNAVAILABLE',
      sub:contract?.security_id?'Dhan ID '+contract.security_id:'No verified Dhan contract ID'}),
    e(Tile,{title:'TRADE STATE',value:atm.status||'UNAVAILABLE',
      sub:'Quote age not verified · No broker order'})),
  e('p',{className:'small muted'},atm.reason||'No ATM assessment',
      ' · Spot: ',price(atm.spot),' · ATM distance: ',
      atm.atm_distance_pct==null?'—':atm.atm_distance_pct+'%'),
  e('p',{className:'small muted'},'Dhan best bid ',price(atm.bid),' · Best ask ',
      price(atm.ask),' · Spread ',atm.spread_pct==null?'—':atm.spread_pct+'%',
      ' · Assessment at ',when(atm.assessment_at),
      ' (assessment time does NOT verify exchange quote freshness)'),
  levels?e('div',{className:'tile-grid'},
    e(Tile,{title:'ILLUSTRATIVE BUY ENTRY',value:price(atm.entry),sub:'Best ask from chain, NOT executable'}),
    e(Tile,{title:'ILLUSTRATIVE STOP',value:price(atm.sl),sub:'Option premium, not spot level'}),
    e(Tile,{title:'TARGET 1 · 1.5R',value:price(atm.t1)}),
    e(Tile,{title:'TARGET 2 · 2.5R',value:price(atm.t2)})):
    e('p',{className:'small muted'},'No premium entry, stop or targets until direction, listed ATM leg, contract ID and bid/ask quality are checked.'),
  e(Notice,{warning:true},atm.warning||'Research only: live contract quote timestamp and risk are not verified.'),
  e('p',{className:'small muted'},
    'Displayed ATM prices are hypothetical scenarios, not a trade instruction or calibrated success probability.'));
}
function AnalyseEvidence({data}){
 const a=data.analysis||{},mtf=a.mtf||{},plan=data.entry_plan;
 return e('div',null,
  e(AnalyseATM,{data}),
  data.smc_model?e(Section,{title:'Built-in SMC expert model — evidence and blockers'},
    e('p',{className:'small muted'},'Explainable rule-based expert system · not a trained ML model · no calibrated win probability'),
    e('p',null,`State: ${data.smc_model.status} · Confluence: ${data.smc_model.score??'—'}/100`),
    e('ul',null,...(data.smc_model.reasons||[]).map((r,i)=>e('li',{key:i},r))),
    ...(data.smc_model.blockers||[]).map((r,i)=>e(Notice,{key:i,warning:true},r)),
    ...Object.entries(data.smc_model.patterns||{}).map(([side,p])=>e('details',{key:side},e('summary',null,side+' structural evidence'),
      e('p',null,`BOS: ${p.bos} · CHoCH: ${p.choch} · Sweep: ${p.liquidity_sweep} · Displacement: ${p.displacement} · FVG retest: ${p.fvg_retest} · Range: ${p.range_location}`),
      e('p',null,'Confirmed swing high ',price(p.swing_high),' / low ',price(p.swing_low)),
      e('p',null,p.order_block?`Order-block proxy ${price(p.order_block.low)}–${price(p.order_block.high)}; retest not assumed`:'No new order-block proxy'),
      ...p.active_fvgs.map((z,i)=>e('p',{key:i},`Active FVG ${price(z.low)}–${price(z.high)} · Retested: ${z.retested}`))))) :null,
  e('div',{className:'tile-grid'},
    e(Tile,{title:'DIRECTION',value:data.bias||'UNAVAILABLE'}),
    e(Tile,{title:'SETUP SCORE',value:a.score??'—',sub:'Heuristic, not probability'}),
    e(Tile,{title:'WIN PROBABILITY',value:'UNAVAILABLE',sub:'No calibrated walk-forward model'}),
    e(Tile,{title:'CHAIN STATUS',value:data.chain_status||'UNAVAILABLE'})),
  e(Section,{title:'Multi-timeframe bias and risk plan'},
    ...['5m','15m','60m'].map(k=>e('p',{key:k,className:'small muted'},
      k,' · ',mtf[k]?.trend||'UNAVAILABLE',' · RSI ',mtf[k]?.rsi14??'—',
      ' · ',mtf[k]?.asof||'—')),
    plan?e('div',null,
      e('p',null,'Underlying ',plan.direction,
        ' · Entry ',price(plan.entry),' · SL ',price(plan.sl),
        ' · T1 ',price(plan.t1),' · T2 ',price(plan.t2)),
      e('p',{className:'small muted'},plan.entry_type,' · Risk ',plan.stop_distance_pct,'%')):
      e('p',{className:'small muted'},'NO TRADE: no verified multi-timeframe breakout and acceptable stop.')),
  e(Section,{title:'Order-flow evidence · Gann cycles · wave geometry'},
    e('p',{className:'small muted'},'Depth: ',data.market_depth?.status||'UNVERIFIED',
      ' · Bid/ask resting ratio: ',data.market_depth?.bid_ask_ratio??'—'),
    e('p',{className:'small muted'},'Gann support: ',data.gann_wave?.gann?.support??'—',
      ' · resistance: ',data.gann_wave?.gann?.resistance??'—'),
    e('p',{className:'small muted'},'Near 9:15 cycle minutes: ',
      (data.gann_wave?.time_cycle?.near_cycle_minutes||[]).join(', ')||'None',
      ' · confirmed swing pattern: ',data.gann_wave?.wave?.structure||'UNAVAILABLE'),
    e('p',{className:'small muted'},'Not executed trade flow, a validated Elliott count, or a win probability.')));
}
function Analyse({data,onSearch,busy}){
 const [symbol,setSymbol]=useState('NIFTY');const [expiry,setExpiry]=useState('');
 const m=data.metrics;
 return e(React.Fragment,null,e(AnalyseChooser,{busy,onSelect:x=>{setSymbol(x);setExpiry('');onSearch(x,'')}}),e('form',{className:'searchbox',onSubmit:ev=>{ev.preventDefault();onSearch(symbol,expiry);}},
   e('input',{value:symbol,onChange:ev=>setSymbol(ev.target.value.toUpperCase()),
       list:'analyse-fno-symbol-options',
       placeholder:'Enter any mapped F&O stock (e.g. HDFCLIFE) or index',
       maxLength:64,'aria-label':'Instrument symbol'}),
   e('input',{value:expiry,onChange:ev=>setExpiry(ev.target.value),placeholder:'Expiry YYYY-MM-DD (optional)','aria-label':'Expiry date'}),
   e('button',{type:'submit',disabled:busy},busy?'Analysing…':'Analyse stock / ATM option')),
  data.error?e(Notice,{warning:true},data.error):null,
  data.symbol?e('p',{className:'small muted',role:'status'},data.live?'Live: the charts update by themselves while the market is open; the analysis below refreshes every minute'+(data.refreshed_at?' (last '+new Date(data.refreshed_at).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata'})+')':'')+'.':'Market closed: showing the last completed session.',data.refresh_error?' Last refresh failed: '+data.refresh_error:''):null,
  data.symbol?e(AnalyseEvidence,{data}):null,
  data.symbol?e(Section,{title:`Renko chart · 1 minute · ${data.symbol}`},e(Renko,{symbol:data.symbol,expiry:data.expiry})):null,
  data.symbol&&!m?e(Section,{title:`Price chart · BUY and SELL signals · ${data.symbol}`},e(AnalyseChart,{symbol:data.symbol,chartEvidence:data.charts?.[0],plan:data.entry_plan})):null,
  m?e(React.Fragment,null,
    e('div',{className:'tile-grid'},e(Tile,{title:'OPEN-INTEREST PCR',value:m.pcr}),e(Tile,{title:'MAX PAIN',value:m.max_pain}),e(Tile,{title:'OI SUPPORT',value:m.oi_support}),e(Tile,{title:'OI RESISTANCE',value:m.oi_resistance})),
    e(Section,{title:'Multi-timeframe trend and flow proxies'},
      e('p',{className:'small muted'},'5m trend: ',data.mtf?.['5m']?.trend||'UNAVAILABLE',
        ' · 15m trend: ',data.mtf?.['15m']?.trend||'UNAVAILABLE',
        ' · 60m trend: ',data.mtf?.['60m']?.trend||'UNAVAILABLE'),
      e('p',{className:'small muted'},'Last price candle: ',data.price_asof||'Unknown',
        ' · Dhan depth: ',data.market_depth?.status||'UNAVAILABLE',
        data.market_depth?.bid_ask_ratio!=null?' · Resting bid/ask ratio '+data.market_depth.bid_ask_ratio:''),
      e('p',{className:'small muted'},'OI changes and order-book quantities are positioning/liquidity proxies, not evidence of executed order flow.')),
    e(Section,{title:`Price chart · BUY and SELL signals · ${data.symbol}`},e(AnalyseChart,{symbol:data.symbol,chartEvidence:data.charts?.[0],plan:data.entry_plan})),
    e('div',{className:'split'},e(Section,{title:`Option-chain OI · ${data.symbol} · ${data.expiry}`},e(OiLadder,{strikes:m.strikes,spot:data.spot})),
     e(Section,{title:'Legacy OI-gated premium scenario'},e('p',null,`Rule-based tilt: ${data.bias||'Undetermined'}`),e('p',{className:'muted'},data.note),e('p',null,`Call OI Δ: ${m.call_change?.toLocaleString('en-IN')} · Put OI Δ: ${m.put_change?.toLocaleString('en-IN')}`),e(Notice,{warning:true},m.iv_percentile_note),e(Signals,{items:data.plan?[data.plan]:[],empty:'No validated entry/target/stop plan for this option chain.'}))))
   :data.symbol?e(Notice,null,'Optional option-chain unavailable. Underlying price research remains shown above.'):
     e(Notice,null,'Choose a mapped index or mover, or search a Dhan instrument. Quotes are retrieved only on request.'));
}
function TrackRecord({data}){
 const stats=data.stats||[],signals=data.signals||[];
 return e(React.Fragment,null,e(Notice,null,'Win rates exclude unresolved/open signals. Research candidates are not claimed as real executed trades.'),
  e(Section,{title:'Observed outcomes'},stats.length?e('div',{className:'tablewrap'},e('table',null,e('thead',null,e('tr',null,...['Strategy','Signals','Open','Wins','Losses','Expired','Observed win rate'].map(x=>e('th',{key:x},x)))),e('tbody',null,stats.map((s,i)=>e('tr',{key:i},...[s.strategy,s.total,s.open_count,s.wins,s.losses,s.expired,s.win_rate==null?'—':s.win_rate+'%'].map((v,j)=>e('td',{key:j},v??0))))))):e('div',{className:'empty'},'No outcomes recorded yet.')),
  e(Section,{title:'Historical validation (eligible only after independent walk-forward)'},
    (data.backtests||[]).length?e('div',{className:'tablewrap'},e('table',null,e('thead',null,e('tr',null,...['Strategy','Samples','Win rate','Profit factor','Average R','Eligible'].map(x=>e('th',{key:x},x)))),
      e('tbody',null,(data.backtests||[]).map((v,i)=>e('tr',{key:i},...[v.strategy,v.samples,v.win_rate??'—',v.profit_factor??'—',v.avg_r??'—',v.eligible?'YES':'NO'].map((x,j)=>e('td',{key:j},x))))))):e('p',{className:'muted'},'No independently validated strategy backtests. Trading remains disabled.')),
  (data.forward_models||[]).length>0&&e(Section,{title:'Phase 3 paper outcomes'},e('div',{className:'tablewrap'},e('table',null,
    e('thead',null,e('tr',null,...['Date','Instrument','Chart','Side','Evaluation','Entry','Stop','Target','Exit','Outcome','Net R'].map(x=>e('th',{key:x},x)))),
    e('tbody',null,...data.forward_models.map((r,i)=>e('tr',{key:i},...[r.day,r.ticker||r.isin,(r.timeframes||['5m']).join(' + '),r.direction||'—',r.phase,price(r.entry),price(r.stop),price(r.target),price(r.exit),r.outcome,r.net_r.toFixed(3)].map((x,j)=>e('td',{key:j},x)))))))),
  e(Section,{title:'Signal journal'},signals.length?e('div',{className:'tablewrap'},e('table',null,e('thead',null,e('tr',null,...['Date','Strategy','Symbol','Direction','Entry','Stop','T1','Outcome'].map(x=>e('th',{key:x},x)))),e('tbody',null,signals.map((s,i)=>e('tr',{key:i},...[when(s.signal_at),s.strategy,s.symbol,s.direction,price(s.entry),price(s.sl),price(s.t1),s.status].map((v,j)=>e('td',{key:j},v))))))):e('div',{className:'empty'},'Journal is empty. Real observed outcomes will appear here.')));
}
function BTSTClosingStrength(){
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
 const rows=(view.candidates||[]).map((x,i)=>{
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
 return e(React.Fragment,null,
   e(Section,{title:'NEW · BTST Closing Strength (14:30 / 15:05 / 15:20)'},
      e('p',{className:'small muted'},
        'Independent of strict BTST. Previous completed daily trend and same-clock historical volume. ',
        '15:05 is NOT the official auction/closing price.'),
      e('p',{className:'small muted'},
        'Status: ',view.status||'WAITING',
        ' · Phase: ',view.phase||'—',
        ' · Inspected: ',view.inspected??'—',
        ' · Confirmed: ',view.confirmed?.length??0,
        ' · Missing volume history: ',view.missing_matched_volume??'—'),
      error?e(Notice,{warning:true},error):null,
      e(Notice,{warning:true},
        'Research only. Any entry, stop, T1/T2 are CASH stock levels. ',
        'Overnight gaps, news and actual closing auction prices can differ; no orders.')),
   e(Section,{title:'Ranked pre-close research watchlist'},
     rows.length?e('div',{className:'btst-close-list'},...rows):
       e('div',{className:'empty'},'Awaiting 14:30 scan or verified cash candles.')));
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
 return e(Section,{title:'FII ownership — stocks with increased or decreased holdings'},
   e('p',{className:'muted'},'Compare the last two reported quarters. These lists do not need an FPI client-name registry.'),
   e('div',{className:'tile-grid'},
     e(Tile,{title:'HOLDING INCREASED',value:(data.increased||[]).length,sub:'Stocks in the saved comparison'}),
     e(Tile,{title:'HOLDING DECREASED',value:(data.decreased||[]).length,sub:'Stocks in the saved comparison'}),
     e(Tile,{title:'UNCHANGED',value:data.unchanged_count||0}),
     e(Tile,{title:'SCAN PROGRESS',value:`${data.refresh.completed||0} / ${data.refresh.requested||0}`,sub:data.refresh.status||'NOT SCANNED'})),
   e('label',{htmlFor:'fii-symbols'},'NSE symbols to scan (up to 200)'),
   e('textarea',{id:'fii-symbols',rows:3,value:symbols,onChange:event=>setSymbols(event.target.value),className:'fii-symbols'}),
   e('p',{className:'small muted'},'Starts with a 25-stock example basket, not the whole market or a current index list. Edit it to scan your stocks. Results are cached for 24 hours; unavailable stocks are reported below.'),
   e('div',{className:'fii-controls'},
     e('button',{type:'button',onClick:scan,disabled:busy||running},running?'Scanning…':'Scan quarterly FII holdings'),
     (data.deal_symbols||[]).length?e('button',{type:'button',disabled:busy||running,
       onClick:()=>setSymbols(data.deal_symbols.join(', '))},
       `Use downloaded deal stocks (${data.deal_symbols.length} of ${data.deal_symbol_count})`):null,
     e('span',{className:'small muted'},data.refresh.current_symbol||'')),
   error?e(Notice,{warning:true},error):null,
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
       e('button',{type:'button',disabled:busy||running||!file,onClick:importFile},'Import CSV — replace saved list'))),
   e('div',{className:'fii-controls'},
     e('button',{type:'button','aria-pressed':side==='increased',onClick:()=>{setSide('increased');setPage(0)}},'Increased holdings'),
     e('button',{type:'button','aria-pressed':side==='decreased',onClick:()=>{setSide('decreased');setPage(0)}},'Decreased holdings'),
     e('input',{value:search,placeholder:'Search stock or company','aria-label':'Search holdings',onChange:ev=>{setSearch(ev.target.value);setPage(0)}}),
     e('label',null,'Minimum change (pp) ',e('input',{type:'number',min:0,max:100,step:0.1,value:minimum,onChange:ev=>{setMinimum(ev.target.value);setPage(0)}}))),
   shown.length?e('div',{className:'tablewrap'},e('table',{className:'research-table'},
     e('thead',null,e('tr',null,...['Stock / company','Previous holding','Latest holding','Change (pp)','Reporting quarters','Source / freshness'].map(h=>e('th',{key:h},h)))),
     e('tbody',null,...shown.map((x,i)=>e('tr',{key:(x.symbol||x.company)+i},
       e('td',null,e('strong',null,x.symbol||x.company)),
       e('td',null,pct(x.previous_pct)),e('td',null,pct(x.current_pct)),
       e('td',{className:x.change_pp>0?'gain':'loss'},(x.change_pp>0?'+':'')+x.change_pp.toFixed(2)),
       e('td',null,x.period_verified?`${x.previous_quarter} → ${x.current_quarter}`:'Period not supplied — provider change'),
       e('td',null,e('a',{href:x.source_url,target:'_blank',rel:'noopener noreferrer'},x.source),
         e('div',{className:'small muted'},'Fetched/imported: ',when(x.retrieved_at)),
         x.stale_quarter?e(Badge,{type:'warning'},'REPORT OLDER THAN 180 DAYS'):null)))))):
     e('p',{className:'empty'},running?'Reading public quarterly holdings…':'No matching saved rows. Run a symbol scan or import a CSV; an empty list does not mean no FII activity.'),
   rows.length>50?e('div',{className:'fii-controls'},
     e('button',{disabled:shownPage===0,onClick:()=>setPage(shownPage-1)},'Previous'),
     e('span',null,`${shownPage*50+1}–${Math.min((shownPage+1)*50,rows.length)} of ${rows.length}`),
     e('button',{disabled:shownPage>=maxPage,onClick:()=>setPage(shownPage+1)},'Next')):null,
   e(Notice,null,data.note||'Ownership changes are quarterly research, not daily transactions.'));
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
   e(FIIHoldingsPanel),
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
function ReadinessPanel(){
 const [state,setState]=useState(null);const [loading,setLoading]=useState(true);
 useEffect(()=>{let live=true;api('/api/v1/market-insights/readiness')
  .then(r=>{if(live)setState(r);}).catch(ex=>{if(live)setState({error:ex.message});})
  .finally(()=>{if(live)setLoading(false);});return()=>{live=false;};},[]);
 return e(Section,{title:'Scanner readiness',fold:true,hint:loading?'checking…':state?.error?'unavailable':(state?.market_session_now?'market open':'market closed')+' · diagnostic only'},
  loading?e('p',{className:'muted'},'Checking local scan configuration…'):
  state?.error?e(Notice,{warning:true},state.error):
  e('div',null,
   e('div',{className:'scan-diagnostics'},
    e('div',null,'Exchange session now: ',e('b',null,state.market_session_now?'OPEN':'CLOSED / HOLIDAY')),
    e('div',null,'Holiday calendar: ',e('b',null,state.calendar_configured?'Configured':'Missing')),
    e('div',null,'Dhan credentials: ',e('b',null,state.dhan_credentials_present?'Detected':'Missing')),
    e('div',null,'Cached index sectors: ',e('b',null,state.cached_index_count,' indices / ',state.cached_sector_count,' sectors')),
    e('div',null,'Sector mappings: ',e('b',null,state.mapped_sector_symbols)),
    e('div',null,'Orders: ',e('b',null,'DISABLED'))),
   e('p',{className:'small muted'},'This panel checks infrastructure only. Liquidity discovery runs at 09:45, 10:00 and hourly through 15:00 IST; five-minute stock checks use stored lists.'),
   ...(state.warnings||[]).map((w,j)=>e('p',{className:'small muted',key:j},'• ',w)),
   e('p',{className:'small muted'},'For a read-only Dhan data, option-chain and futures OI test, run CHECK_SCANNER_READINESS.bat from your application folder.')));
}



function PremarketWatch({data={}}){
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
 return e('div',null,
   e(Notice,{warning:true},'Saved watchlist uses the latest COMPLETED trading session and can be prepared after hours, overnight or on weekends. Dated candidates are analysed below from 09:30 on the next trading day; they are not entries by themselves.'),
   e('div',{className:'tile-grid'},
      e(Tile,{title:'WATCHLIST STATE',value:data.rebuilding?'REBUILDING FOR THE LAST SESSION':(data.status||'WAITING')}),
      e(Tile,{title:'DAILY DATA DATE',value:data.previous_session||'—'}),
      e(Tile,{title:'COVERAGE',value:data.assessed??'—',sub:'Sampled '+(data.universe??'—')+' of '+(data.available_instrument_master??'—')}),
      e(Tile,{title:'DATA ERRORS',value:(data.unavailable_count??0)+(data.insufficient_history??0)+(data.stale_count??0)})),
   data.coverage_pct!=null&&data.coverage_pct<90?e(Notice,{warning:true},`Partial daily-data coverage: ${data.assessed}/${data.universe} (${data.coverage_pct}%). Missing stocks are not negative signals. Review scan diagnostics below.`):null,
   e(Section,{title:'Breakout / breakdown setup candidates — awaiting live confirmation'},
     e('p',{className:'small muted'},'Liquid stocks with compression near a 20-day level, volume-confirmed breaks, or NR7 / inside-day compression. Watch levels are reference boundaries, not entry orders. Scores are heuristic ranks, not probabilities.'),
     (data.candidates||[]).length?e('div',{className:'tablewrap'},e('table',{className:'research-table'},
       e('thead',null,e('tr',null,...['Stock','Setup','Watch above','Watch below','Score','Evidence'].map(h=>e('th',{key:h},h)))),
       e('tbody',null,...data.candidates.flatMap(x=>(x.setups||[]).map((p,i)=>e('tr',{key:x.symbol+i},
         e('td',null,x.ticker||x.symbol,e('small',null,x.symbol)),e('td',null,p.strategy+' · '+p.direction),e('td',null,price(p.watch_above)),e('td',null,price(p.watch_below)),e('td',null,p.score),e('td',null,p.reason+'; average turnover ₹'+grouped(x.setup_metrics?.average_turnover_cr)+' crore')))))))
       :e('p',{className:'muted'},'No qualifying setup in verified data. Prior-day movers below are a separate list.')),
   e('details',null,e('summary',null,'Per-stock scan diagnostics ('+(data.audit||[]).length+')'),
     e('div',{className:'tablewrap'},e('table',{className:'research-table'},e('thead',null,e('tr',null,...['Stock','Status','Reason'].map(h=>e('th',{key:h},h)))),
       e('tbody',null,...(data.audit||[]).map((x,i)=>e('tr',{key:i},e('td',null,x.ticker||x.symbol),e('td',null,x.status),e('td',null,x.reason))))))),
   data.mixed_data_dates?e(Notice,{warning:true},'Multiple data session dates found; freshness needs checking.'):null,
   e('div',{className:'analyse-selection-grid'},
       group('Prior-day positive momentum ranks',data.gainers||[]),
       group('Prior-day negative momentum ranks',data.losers||[])),
   e('p',{className:'small muted'},data.note||'Starts at 8:00 AM on an eligible session when app is running and broker history is accessible.'));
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
  e(TripleEma),
  e(SwingOpportunityFinder,{data}),
  e(SwingGuideLayer,{data}),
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
  if(exitState!=='idle'||!window.confirm('Exit BharatSignal and stop all background scans? Start it again with START_INSIGHTS.bat.'))return;
  setExitState('busy');setExitError('');
  try{const c=await api('/api/v1/app/control');if(!c.can_exit)throw Error('Exit needs the updated launcher. Restart the application once after installing this update.');
   await api('/api/v1/app/exit',{method:'POST',headers:{'X-App-Control':c.token}});setExitState('requested');
  }catch(ex){setExitError(ex.message);setExitState('idle');}
 };
 const [active,setActive]=useState('Dashboard');const [theme,setTheme]=useState(localStorage.getItem('bharat-theme')||'dark');
 const [health,setHealth]=useState({status:'Connecting…',read_only:true});const [data,setData]=useState({});const [busy,setBusy]=useState(false);const [error,setError]=useState('');
 const [refreshBusy,setRefreshBusy]=useState(false);const [refreshError,setRefreshError]=useState('');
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
 if(exitState==='requested')return e('main',{className:'content'},e('section',{className:'panel',style:{padding:32}},e('h1',null,'Exit requested'),e('p',null,'BharatSignal is shutting down its local server and background scans. You can close this browser tab.'),e('p',null,'To open it again, double-click START_INSIGHTS.bat. Your settings and saved data are retained.')));
 return e('div',{className:'shell'},
  e('aside',{className:'sidebar'},e('div',{className:'brand'},e('div',{className:'brand-icon'},'B'),e('div',null,e('strong',null,'BHARATSIGNAL'),e('small',null,'FUSION · PRO'))),
   e('nav',{'aria-label':'Tabs'},NAV_GROUPS.map(([group,labels])=>e('div',{className:'nav-group',key:group},e('div',{className:'nav-caption'},group),
    labels.map(label=>e('button',{className:'nav-item '+(active===label?'selected':''),key:label,'aria-current':active===label?'page':undefined,onClick:()=>select(label)},e('span',{className:'nav-icon','aria-hidden':'true'},ICON[label]),label))))),
   e('div',{className:'sidebar-bottom'},e('span',{className:'dot '+(health.status==='CONNECTED'?'green':'amber')}),e('span',null,health.status||'Waiting'),e('p',null,'Local only · Read-only'))),
  e('div',{className:'workspace'},
   e('header',{className:'topbar'},e('div',{className:'topbar-title'},e('small',{className:'muted'},(NAV_GROUPS.find(g=>g[1].includes(active))||['Market insights'])[0]),e('h1',null,active)),
    e('div',{className:'top-actions'},e(HelpButton,{tab:active}),e(Badge,{type:'positive'},'NO ORDER PLACEMENT'),e(Badge,{type:health.token?.expired?'negative':health.status==='CONNECTED'?'positive':'warning'},'DHAN · '+(health.token?.expired?'TOKEN EXPIRED':health.status||'…')),e('button',{className:'theme-btn',onClick:()=>setTheme(theme==='dark'?'light':'dark')},theme==='dark'?'☀ Light':'☾ Dark'),e('button',{className:'theme-btn',onClick:onExit,disabled:exitState==='busy',title:'Stop the local app and background scans'},exitState==='busy'?'Exiting…':'Logout / Exit'))),
   e('main',{className:'content'},
    health.token?.expired?e('div',{className:'notice warning token-banner',role:'alert'},e('b',null,'Dhan token expired'),health.token.expires_at?' at '+when(health.token.expires_at):'',
      '. Live prices, scans and the 09:40 list are paused. Generate a new access token in Dhan Web, paste it into .env as DHAN_ACCESS_TOKEN and restart the app.'):
     health.token?.expires_soon?e('div',{className:'notice warning token-banner'},'The Dhan token expires at '+when(health.token.expires_at)+'. Renew it in Dhan Web before then.'):null,
    e('div',{className:'utility-bar'},e(NotificationCenter,{onOpen:select}),e(DataHealth,{data:health.data_layer}),
     ['AI Dash board','Fundamental Analysis','Technical Analysis','Institutional Research'].includes(active)?null:e(PatternInspector,{tab:active}),e('p',{className:'utility-risk'},RISK)),
    exitError?e(Notice,{warning:true},exitError):null,data&&data.restored_note&&!['Analyse','AI Dash board','Scanner','Positional','Fundamental Analysis','Technical Analysis','Institutional Research'].includes(active)?e(Notice,null,data.restored_note):null,
    error?e(Notice,{warning:true},error):null,
    STRONG_TABS[active]?e(StrongStocks,{key:'strong-'+active,tab:STRONG_TABS[active]}):null,
    e(STRONG_TABS[active]?MoreLists:React.Fragment,STRONG_TABS[active]?{key:'more-'+active,tab:active}:{key:'all'},
    active==='Pre-Market 8 AM'?e(PreOpenImbalance,{tab:'pre-market'}):null,
    active==='Intraday'?e(PreOpenImbalance,{tab:'intraday'}):null,
    active==='Intraday'?e(Stretch0930):null,
    active==='Intraday'?e(OpeningTop5):null,
    active==='Intraday'?e(SectorFlow):null,
    active==='F&O Stocks'?e(FnoMovers):null,
    active==='F&O Stocks'?e(PreOpenImbalance,{tab:'fno'}):null,
    active==='F&O Stocks'?e(Stretch0930,{tab:'fno'}):null,
    active==='F&O Stocks'?e(OpeningTop5,{tab:'fno'}):null,
    active==='F&O Stocks'?e(FnoPaper):null,
    active==='Index Options'?e(EntryCheck):null,
    active==='Index Options'?e(Buildup):null,
    active==='Index Options'?e(StrikeOI):null,
    ['Index Options','F&O Stocks'].includes(active)?e(Expiry,{key:'expiry-'+active,tab:active==='Index Options'?'index':'stocks'}):null,
    ['Index Options','F&O Stocks'].includes(active)?e(OptionRetest,{key:active,tab:active==='Index Options'?'index':'stocks'}):null,
    !['Positional','Scanner','Model Health','AI Dash board','Fundamental Analysis','Technical Analysis','Institutional Research'].includes(active)&&e(TabEvidence,{info:data.phase4}),
    active==='Fundamental Analysis'?e(FundamentalAnalysis):null,
    active==='Institutional Research'?e(InstitutionalResearch):null,
    active==='Technical Analysis'?e(TechnicalAnalysis):null,
    ['Intraday','F&O Stocks','Swing Trades'].includes(active)?e(Section,{title:'Scheduled liquidity shortlist',fold:true,hint:(data.liquidity?.status||'Waiting for 09:45')+' · selected '+(data.liquidity?.selected_counts?.[route[active]]??0)},
     e('p',null,'Broad discovery: 09:45, 10:00, 11:00, 12:00, 13:00, 14:00, 15:00 IST. Strategy checks: every 5 minutes on stored selections only.'),
     e('p',{className:'small muted'},'Status: ',data.liquidity?.status||'Waiting for 09:45',' · Last successful refresh: ',when(data.liquidity?.updated_at),
       ' · Mapped: ',data.liquidity?.universe??'—',' · Valid quotes: ',data.liquidity?.quoted??'—',' · Missing: ',data.liquidity?.missing??'—',
       ' · Selected: ',data.liquidity?.selected_counts?.[route[active]]??0),
     active==='Intraday'?e(UniverseCoverage,{data:data.liquidity?.nifty500}):null,
     active==='Intraday'?e('p',null,'NIFTY 500 valid quotes: ',data.liquidity?.intraday_quoted??'—',' · Missing quotes: ',data.liquidity?.intraday_missing??'—'):null,
     data.liquidity?.error?e(Notice,{warning:true},data.liquidity.error):null,
     e('p',{className:'small muted'},'Liquidity = session volume × last price (turnover proxy). Price ≥ ₹20; session volume ≥ 1 lakh; turnover proxy ≥ ₹1 crore. Intraday selects only mapped NIFTY 500 equities. Top stocks by turnover are capped by INSIGHTS_MAX_SYMBOLS (strategy shortlist size, not constituent coverage). Swing strategies retain completed daily/weekly candle rules.')):null,
    active==='Model Health'?e(ModelHealth,{data}):null,
    active==='AI Dash board'?e(React.Suspense,{fallback:e('p',null,'Opening AI Dash board…')},e(AiDashboard)):null,
    active==='Dashboard'?e(Dashboard,{data,onRefresh,refreshBusy,refreshState:health.manual_refresh,refreshError}):null,
    active==='Analyse'?e(Analyse,{data,onSearch,busy}):null,
    active==='Positional'?e(React.Fragment,null,e(PositionalPanel),e(ScorecardShortlist,{style:'positional',onOpen:openFundamental})):null,
    ['F&O Stocks','Index Options'].includes(active)?e(PaperOpportunities,{research:data.model_opportunities}):null,
    active==='Index Options'?e(React.Fragment,null,e(IndexScanStatus,{data}),e(IndexOrderFlowPanel)):null,
    active==='Scanner'?e(ScannerPanel,{onAnalyse:symbol=>{select('Analyse');onSearch(symbol);}}):null,
    active==='Pre-Market 8 AM'?e(React.Fragment,null,e(PremarketWatch,{data}),e(PremarketFollowthrough)):null,
    active==='FII Stock Deals'?e(FIIStockDealsPanel):null,
    active==='Swing Trades'?e(React.Fragment,null,e(SwingTrades,{data}),e(SwingSetups),e(StretchSwing)):null,
    active==='Multibagger'?e(React.Fragment,null,e(QGLPPanel),e(ScorecardShortlist,{style:'multibagger',onOpen:openFundamental}),e(MultibaggerResearch,{data})):null,
    ['Intraday','BTST','Index Options','F&O Stocks'].includes(active)?e(React.Fragment,null,
     e(ReadinessPanel),
     active==='BTST'?e(React.Fragment,null,e(GapFinder),e(BTSTClosingStrength)):null,
     e('div',{className:'tile-grid'},e(Tile,{title:'MODULE',value:active,sub:active==='Intraday'?'09:45 + hourly liquidity refresh · 5m strategy checks':active==='BTST'?'Scheduled 15:00 IST':'Opening 09:30 · every 5m · research'}),
       e(Tile,{title:active==='F&O Stocks'?'QUALIFIED STOCKS / 8':active==='Index Options'?'SPOT WATCHES + LEGACY':'CANDIDATES',
           value:(data.signals||[]).length+(active==='Index Options'?(data.opening_ready||0):0),
           sub:active==='Intraday'?`BUY ${data.qualified_buy||0} · SELL ${data.qualified_sell||0}`:
             active==='F&O Stocks'?'Up to 8 unique stocks · rule score, not win rate':active==='Index Options'?`Directional watches ${data.opening_ready||0} · ATM premium setups ${(data.signals||[]).length}`:''}),e(Tile,{title:'STATUS',value:data.status||'Waiting'}),e(Tile,{title:'LAST SCAN',value:when(data.updated_at,'Not yet run')})),
     data.scanned!=null?e('p',{className:'small muted'},
       'Deep universe: ',data.universe_scanned_at_discovery??data.scanned,' · Broad quote coverage: ',data.breadth_quotes??'—',
       ' · Discovery method: ',data.discovery_mode??'—',' · Locked shortlist: ',data.shortlisted??data.shortlist_size??'—',
       ' · Eligible candle sets: ',data.data_assessed??'—',
       ' · Sector missing/stale: ',data.missing_sector??'—',
       ' · Market data unavailable: ',data.unavailable_count??'—',
       ' · Candles too old: ',data.stale_data??'—',
       ' · Discovery candles assessed: ',data.discovery_data_assessed??'—',
       ' · Discovery missing bars: ',data.discovery_stale??'—',
       ' · Discovery invalid structure: ',data.discovery_missing_structure??'—',
       ' · Discovery errors: ',data.discovery_errors??'—',
       ' · Rules not met: ',data.rules_not_met??'—'):null,
     data.note?e(Notice,{warning:true},data.note):null,
     ['Index Options','F&O Stocks'].includes(active)?e(Notice,{warning:true},
       'Option premiums are hypothetical until quote timestamps, expiry and historical performance are independently verified. No trades are placed or recorded as executed.'):null,
     active==='Intraday'?e(IntradaySignals,{data}):
     e(React.Fragment,null,
       active==='Index Options'?e(React.Fragment,null,
       e(IndexPremium,{rows:data.premium_rows||[]}),
       e('details',null,e('summary',null,'Underlying chart evidence — index levels, not option entry prices'),
       e(OpeningOptionSetups,{items:data.opening_setups||[]}),
       e(FibOptionSetups,{items:data.fib_setups||[]}))):null,
       e(Section,{title:active==='F&O Stocks'?'Top 8 qualifying F&O stock options':'Existing rule-based research candidates'},
          active==='F&O Stocks'?e('div',null,...(data.signals||[]).map(p=>e('p',{key:p.underlying,className:'small'},`#${p.selection_rank??'—'} ${p.underlying} · Rule quality ${p.selection_score??'—'}/100 · Spread ${p.option_spread_pct??'—'}% · `,(p.selection_reasons||[]).join(' · ')))):null,
          active==='Index Options'?null:e(Signals,{items:data.signals||[],empty:data.status||'No qualifying signals. Missing inputs are never filled with invented values.'})))) :null,
    SMART_TABS[active]?e(SmartMoneyPanel,{key:'smart-'+active,tab:SMART_TABS[active]}):null),
    active==='Track Record'?e(TrackRecord,{data}):null,
    e('div',{className:'footer'},'Powered by local Python Flask API · Dhan-sourced analytics only · No broker orders · Data and backtests may be incomplete'))));
}

createRoot(document.getElementById('root')).render(e(App));

