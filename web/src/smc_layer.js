// Smart Money Concepts and traps over a candle or Renko chart (server: insights/chart_layers.py). Order blocks and gaps are shaded from the candle
// where they formed, breaks of structure are short dashed lines from the swing to the break, and sweeps and traps are marks on their candles.
import {LineSeries} from 'lightweight-charts';
import {drawBoxes} from './zones.js';

const AMBER='#be8937',UP='#159879',DOWN='#dd5265';
const quiet=()=>null;                                   // the lines never stretch the price scale

// `at(time)` gives the chart's own time for a moment, or null when it is off the chart (Renko bricks have their own places).
// `few`: only the main breaks and the newest marks, for the Renko chart, whose bricks pack hours into a few columns.
export function drawSMC(chart,series,smc,at,{few=false}={}){
  if(!smc)return [];
  const box=(z,rgb,name)=>({side:z.side,low:z.low,high:z.high,start:at(z.start),label:name+(z.tested?' (used)':''),fill:`rgba(${rgb},.13)`,edge:`rgba(${rgb},.6)`});
  const P='151,113,194',A='190,137,55';
  drawBoxes(series,[...(smc.blocks||[]).map(z=>box(z,P,z.name)),...(smc.gaps||[]).map(z=>box(z,A,'FVG'))]);
  const marks=[];
  for(const e of few?(smc.events||[]).filter(e=>e.scope==='main').slice(-3):smc.events||[]){
    const a=at(e.since),b=at(e.time);
    if(b==null)continue;
    if(a!=null&&a<b)chart.addSeries(LineSeries,{color:e.up?UP:DOWN,lineWidth:1,lineStyle:2,lastValueVisible:false,priceLineVisible:false,crosshairMarkerVisible:false,autoscaleInfoProvider:quiet}).setData([{time:a,value:e.level},{time:b,value:e.level}]);
    marks.push({time:b,position:e.up?'belowBar':'aboveBar',shape:'circle',color:e.up?UP:DOWN,text:e.kind,size:e.scope==='main'?1:.6});
  }
  for(const s of few?(smc.sweeps||[]).slice(-1):smc.sweeps||[]){const t=at(s.time);if(t!=null)marks.push({time:t,position:s.side==='BSL'?'aboveBar':'belowBar',shape:'square',color:AMBER,text:s.hunt?'Stop hunt':'Sweep',size:.7});}
  if(smc.range)series.createPriceLine({price:smc.range.middle,color:'#8892a6',lineWidth:1,lineStyle:3,axisLabelVisible:false,title:'Premium above, discount below'});
  for(const x of [smc.strong,smc.weak])if(x)series.createPriceLine({price:x.price,color:x===smc.strong?UP:AMBER,lineWidth:1,lineStyle:1,axisLabelVisible:false,title:x.name});
  return marks;
}

export function trapMarks(traps,at){
  return (traps?.rows||[]).flatMap(t=>{const time=at(t.time);return time==null?[]:[{time,position:t.kind==='Bull trap'?'aboveBar':'belowBar',shape:t.kind==='Bull trap'?'arrowDown':'arrowUp',color:t.kind==='Bull trap'?'#e0633c':'#3c8fe0',text:t.kind,size:t.grade==='Strong'?1.4:1}];});
}

// One line under the chart: what the structure says and the nearest areas, in words.
export function smcText(smc){
  if(!smc)return 'Too few candles for Smart Money Concepts on this timeframe.';
  const n=v=>Number(v).toLocaleString('en-IN',{maximumFractionDigits:2}),last=(smc.events||[]).at(-1),near=(xs,side)=>(xs||[]).find(z=>z.side===side);
  const buy=near(smc.blocks,'BUY')||near(smc.gaps,'BUY'),sell=near(smc.blocks,'SELL')||near(smc.gaps,'SELL');
  return [`Structure ${smc.trend.toLowerCase()}`,last&&`last break ${last.kind} ${last.up?'up':'down'} at ${n(last.level)}`,smc.range&&`price in ${smc.range.zone.toLowerCase()}`,buy&&`${buy.name} below ${n(buy.low)} to ${n(buy.high)}`,sell&&`${sell.name} above ${n(sell.low)} to ${n(sell.high)}`].filter(Boolean).join(' · ');
}
