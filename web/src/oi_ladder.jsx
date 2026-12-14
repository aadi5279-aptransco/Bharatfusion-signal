import React,{useState} from 'react';

const whole=v=>Number.isFinite(v)?v.toLocaleString('en-IN',{maximumFractionDigits:2}):'—';
const short=v=>!Number.isFinite(v)?'—':v>=1e7?(v/1e7).toFixed(2)+' cr':v>=1e5?(v/1e5).toFixed(2)+' lakh':v>=1e3?(v/1e3).toFixed(1)+'k':String(Math.round(v));
const change=v=>!Number.isFinite(v)||!v?'no change':(v>0?'+':'−')+short(Math.abs(v));
const WIDTHS=[['10','10 strikes each side'],['20','20 strikes each side'],['all','All strikes']];

// Strikes run down the page like prices, calls to the left and puts to the right.
export default function OiLadder({strikes=[],spot}) {
  const [width,setWidth]=useState('10'),[at,setAt]=useState(null);
  const rows=[...strikes].filter(s=>Number.isFinite(s.strike)).sort((a,b)=>b.strike-a.strike);
  if(!rows.length) return <p className="empty">No open interest was sent for this expiry.</p>;
  const price=Number.isFinite(spot)?spot:rows[Math.floor(rows.length/2)].strike;
  const middle=rows.reduce((best,s,i)=>Math.abs(s.strike-price)<Math.abs(rows[best].strike-price)?i:best,0);
  const some=width==='all'?rows:rows.slice(Math.max(0,middle-Number(width)),middle+Number(width)+1);
  const top=Math.max(1,...some.flatMap(s=>[s.ce_oi||0,s.pe_oi||0]));
  const most=key=>some.reduce((best,s)=>(s[key]||0)>(best[key]||0)?s:best,some[0]);
  const call=most('ce_oi'),put=most('pe_oi'),after=some.findIndex(s=>s.strike<price);
  const shown=at!=null&&some.find(s=>s.strike===at)||null;
  const side=(s,key,step,name,best)=><span className={'oi-side '+name}>
    <i style={{width:100*(s[key]||0)/top+'%'}}/>{s===best&&s[key]>0&&<small>{short(s[key])}</small>}</span>;
  return <div className="oi-ladder">
    <div className="oi-tools"><label>Strikes shown<select value={width} onChange={e=>setWidth(e.target.value)}>{WIDTHS.map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
      <p role="status">{shown?<><b>{whole(shown.strike)}</b> · Call OI <b>{short(shown.ce_oi)}</b> ({change(shown.ce_change)} today) · Put OI <b>{short(shown.pe_oi)}</b> ({change(shown.pe_change)} today)</>:'Point at a strike to see its numbers.'}</p></div>
    <div className="oi-head" aria-hidden="true"><span><i className="oi-key call"/>Call OI</span><b>Strike</b><span><i className="oi-key put"/>Put OI</span></div>
    <div className="oi-rows" onPointerLeave={()=>setAt(null)}>{some.map((s,i)=><React.Fragment key={s.strike}>
      {i===after&&<div className="oi-price"><span>{'Price '+whole(price)}</span></div>}
      <div className={'oi-row'+(s.strike===rows[middle].strike?' atm':'')+(s.strike===at?' on':'')} tabIndex={0} onPointerEnter={()=>setAt(s.strike)} onFocus={()=>setAt(s.strike)} onBlur={()=>setAt(null)}
        aria-label={whole(s.strike)+': call open interest '+short(s.ce_oi)+', put open interest '+short(s.pe_oi)}>
        {side(s,'ce_oi','ce_change','call',call)}<b>{whole(s.strike)}</b>{side(s,'pe_oi','pe_change','put',put)}</div></React.Fragment>)}</div>
    <p className="small muted">Most calls at {whole(call.strike)}, where sellers expect price to stay below. Most puts at {whole(put.strike)}, where they expect it to stay above. Sellers can be wrong, and large holders also hedge.</p>
    <details><summary>Numbers as a table</summary><div className="tablewrap"><table aria-label="Open interest by strike"><thead><tr>{['Call change today','Call OI','Strike','Put OI','Put change today'].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{some.map(s=><tr key={s.strike}><td>{change(s.ce_change)}</td><td>{whole(s.ce_oi)}</td><td><b>{whole(s.strike)}</b></td><td>{whole(s.pe_oi)}</td><td>{change(s.pe_change)}</td></tr>)}</tbody></table></div></details>
  </div>;
}
