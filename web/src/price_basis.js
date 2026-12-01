import React, {useEffect, useRef, useState} from 'react';

const h = React.createElement;
const rupees = new Intl.NumberFormat('en-IN', {style: 'currency', currency: 'INR'});
const labels = {
  SESSION_CHECKS_NEEDED: 'Session checks needed',
  REVIEW_REQUIRED: 'Price history needs review',
  EXCHANGE_RANGES_MATCH: 'Exchange ranges match',
  RAW_RANGES_ACROSS_ACTION: 'Prices match the unadjusted exchange ranges across a share change',
  SPLIT_BONUS_ADJUSTED_RANGES_MATCH: 'Prices match the split or bonus adjustment',
  EXCHANGE_RANGE_MATCH: 'Matches exchange',
  ADJUSTED_RANGE_MATCH: 'Matches adjusted range',
  COVERAGE_REVIEW: 'Partial or uncertain session',
  WITHIN_RANGE_ONLY: 'Inside bounds, exact basis uncertain',
  PRICE_RANGE_CONFLICT: 'Price range conflict'
};
const charges = {brokerage:'Brokerage', exchange:'Exchange', sebi:'SEBI', ipft:'IPFT', stt:'STT',
                 stamp:'Stamp duty', gst:'GST', total:'Total'};
const money = value => rupees.format(value);

function table(headings, rows) {
  return h('div', {className:'table-wrap'}, h('table', null,
    h('thead', null, h('tr', null, ...headings.map(s => h('th', {key:s, scope:'col'}, s)))),
    h('tbody', null, ...rows.map(([key, ...cells]) => h('tr', {key},
      ...cells.map((s, i) => h('td', {key:i}, s)))))));
}

export function PriceBasis({report, receipts, request}) {
  const [review, setReview] = useState(null);
  const [pending, setPending] = useState(true);
  const [savedInputsChanged, setSavedInputsChanged] = useState(false);
  const [message, setMessage] = useState('');
  const active = useRef(false);
  const path = 'report/' + report.report_id + '/price-basis';
  useEffect(() => {
    let current = true;
    active.current = true;
    request(path).then(data => { if (current) { setReview(data.review); setSavedInputsChanged(data.session_checks_changed); } })
      .catch(error => { if (current) setMessage(error.message); })
      .finally(() => { if (current) setPending(false); });
    return () => { current = false; active.current = false; };
  }, [path, request]);
  async function check() {
    if (pending) return;
    setPending(true);
    setMessage('Checking NSE corporate actions across the research dates…');
    try {
      const data = await request(path, {});
      if (active.current) { setReview(data); setSavedInputsChanged(false); setMessage(''); }
    } catch (error) { if (active.current) setMessage(error.message); }
    finally { if (active.current) setPending(false); }
  }
  const changed = savedInputsChanged || (review?.receipt_id && receipts.some(r => review.input_receipts[r.session_date] !== r.receipt_id));
  const events = review?.action_window?.events;
  return h('section', null,
    h('h4', null, 'Price adjustment review'),
    h('p', null, 'Compare the saved five-minute price ranges with the exchange and check for corporate actions between research sessions.'),
    h('button', {type:'button', disabled:pending, onClick:check}, 'Review price adjustments'),
    h('p', {role:'status'}, message),
    review && h('div', null,
      h('strong', null, labels[review.status] || review.status),
      h('p', null, review.from_date + ' to ' + review.session_date),
      changed && h('p', {role:'status'}, 'A session check has changed. Re-run the price review.'),
      ...review.issues.map((issue, i) => h('p', {key:i}, issue)),
      events && h('p', null, events.length ? 'NSE ex-date filings in this window: '+events.length : 'NSE returned no ex-date filings in this window.'),
      ...(events || []).map((event, i) => h('p', {key:'e'+i}, event.ex_date+' · '+event.purpose)),
      review.sessions.length > 0 && table(['Date', 'Saved low–high', 'NSE low–high', 'New shares per old share', 'Result'],
        review.sessions.map(r => [r.date, r.date, money(r.saved_low)+'–'+money(r.saved_high),
          money(r.exchange_low)+'–'+money(r.exchange_high), r.share_factor,
          (labels[r.status] || r.status)+(r.volume_conflict ? ' · volume conflict' : '')])),
      review.receipt_id && h('a', {href:'/api/v1/market-insights/research/'+path,
        download:'price-review-'+report.report_id.slice(0,8)+'.json'}, 'Download price review'),
      h('p', null, 'This checks historical session ranges. Individual fills, announcement times and dividend-adjusted returns require separate evidence.')));
}

export function CostPreview({reportId, day, request}) {
  const [buy, setBuy] = useState(''), [sell, setSell] = useState(''), [quantity, setQuantity] = useState('1');
  const [estimate, setEstimate] = useState(null), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const active = useRef(true);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  function input(label, value, change, step) {
    return h('label', null, label+' ', h('input', {type:'number', value, min:step, step, max:10000000,
      required:true, disabled:busy, onChange:e => { change(e.target.value); setEstimate(null); setError(''); }}));
  }
  async function calculate(e) {
    e.preventDefault();
    if (busy) return;
    setBusy(true); setError(''); setEstimate(null);
    try {
      const result = await request('report/'+reportId+'/cost-preview', {day, buy, sell, quantity:Number(quantity)});
      if (active.current) setEstimate(result);
    } catch (err) { if (active.current) setError(err.message); }
    finally { if (active.current) setBusy(false); }
  }
  return h('section', null,
    h('h4', null, 'Intraday cost estimate'),
    h('p', null, 'Use hypothetical buy and sell prices for one ordinary NSE equity round trip on '+day+'. The estimate assumes two self-placed orders at the standard Dhan tariff. Slippage and broker-assisted exits are excluded.'),
    h('form', {onSubmit:calculate, className:'pattern-controls'},
      input('Buy price (₹)', buy, setBuy, '0.01'), input('Sell price (₹)', sell, setSell, '0.01'),
      input('Shares', quantity, setQuantity, '1'),
      h('button', {type:'submit', disabled:busy}, 'Estimate charges')),
    error && h('p', {role:'alert'}, error),
    estimate && h('div', {'aria-live':'polite'},
      h('p', null, 'Gross '+money(estimate.gross)+' · Estimated charges '+money(estimate.total)+' · After charges '+money(estimate.after_charges)),
      h('details', null, h('summary', null, 'Charge breakdown and sources'),
        table(['Charge','Buy','Sell'], Object.entries(charges).map(([key, name]) =>
          [key, name, money(estimate.buy[key]), money(estimate.sell[key])])),
        ...Object.entries(estimate.sources).map(([label, url]) => h('p', {key:url},
          h('a', {href:url, target:'_blank', rel:'noreferrer'}, label))))));
}
