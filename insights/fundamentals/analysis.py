"""Buy-side fundamental analysis of one NSE company, laid out as the user's report format:
Introduction (returns and ratings), Steps 1-6, Conclusion, Monitoring and Review.

Methods (all from the published statements and Dhan prices; nothing is invented):
  quality     ROCE, ROE, sales and profit growth, debt, interest cover, cash conversion and a Piotroski score (8 of the
              9 signals: the current ratio is not published on the page), weighted into 0-100
  valuation   two-stage free-cash-flow DCF at a CAPM cost of capital (WACC with the company's own beta and borrowing
              cost); for banks and finance companies a justified price-to-book (ROE - g) / (Ke - g) instead; PEG fair value;
              fair value at the peers' median P/E; a reverse DCF giving the growth the price already assumes
  intrinsic   the median of the available fair values
  ratings     company: BUY when the intrinsic value is 15% or more above the price and quality is 60 or more; SELL when it
              is 20% or more below, or quality is under 40 with no upside; otherwise HOLD. Industry: from the peers'
              1-year return against the NIFTY 50 and their latest quarterly sales and profit growth.
  return      model estimate for the next year: first-stage growth + dividend yield + a third of the valuation gap

These rules are research rules written on 16 December 2026; they are not back-tested (point-in-time statements of past
years are not available), so every saved report is kept to check its rating against the price later.
"""
from __future__ import annotations

import math
from statistics import median

RF, ERP, TERMINAL, KE_FLOOR = 6.5, 5.5, 5.0, 11.0      # 10-year G-sec, equity premium used for Indian shares.


def _f(x):
    return x is not None and isinstance(x, (int, float)) and math.isfinite(x)


def last(xs, k=1):
    """The k-th last finite value."""
    v = [x for x in (xs or []) if _f(x)]
    return v[-k] if len(v) >= k else None


def cagr(a, b, years):
    if not (_f(a) and _f(b)) or a <= 0 or b <= 0 or years <= 0:
        return None
    return round(100*((b/a)**(1/years)-1), 1)


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def pct(x, digits=1):
    return '—' if not _f(x) else f'{x:+.{digits}f}%'


def num(x, digits=1):
    return '—' if not _f(x) else f'{x:,.{digits}f}'


def rupees(x):
    return '—' if not _f(x) else f'₹{x:,.2f}' if abs(x) < 1000 else f'₹{x:,.0f}'


def quarterly(table, *names):
    """Every quarter of one row, oldest first (the annual helper below keeps one month a year)."""
    cols = table.get('columns') or []
    for n in names:
        for key, v in (table.get('rows') or {}).items():
            if key == n or key.startswith(n+' '):
                return [v[i] if i < len(v) else None for i, c in enumerate(cols) if c != 'TTM']
    return []


class Statements:
    """Year-aligned rows of one table: annual columns only (no TTM, no half-year balance sheet)."""
    def __init__(self, table):
        cols = table.get('columns') or []
        months = [c.split()[0] for c in cols if c != 'TTM' and len(c.split()) == 2]
        main = max(set(months), key=months.count) if months else None
        self.keep = [i for i, c in enumerate(cols) if c != 'TTM' and c.split()[0] == main]
        self.years = [cols[i] for i in self.keep]
        self.ttm = cols.index('TTM') if 'TTM' in cols else None
        self.rows = table.get('rows') or {}

    def __call__(self, *names):
        for n in names:
            for key, v in self.rows.items():
                if key == n or key.startswith(n+' '):
                    return [v[i] if i < len(v) else None for i in self.keep]
        return []

    def ttm_of(self, *names):
        if self.ttm is None:
            return None
        for n in names:
            v = self.rows.get(n)
            if v is not None and self.ttm < len(v):
                return v[self.ttm]
        return None


def financial(st):
    rows = set(st.get('profit_loss', {}).get('rows') or {}) | set(st.get('balance_sheet', {}).get('rows') or {})
    return 'Financing Profit' in rows or 'Deposits' in rows or ('Revenue' in rows and 'Sales' not in rows)


def metrics(st):
    pl, bs, cf, ra = (Statements(st.get(k, {})) for k in ('profit_loss', 'balance_sheet', 'cash_flow', 'ratios'))
    sales, op, np_, eps = pl('Sales', 'Revenue'), pl('Operating Profit', 'Financing Profit'), pl('Net Profit'), pl('EPS in Rs')
    opm, interest, pbt, tax, payout = pl('OPM %', 'Financing Margin %'), pl('Interest'), pl('Profit before tax'), pl('Tax %'), pl('Dividend Payout %')
    equity = [(a or 0)+(b or 0) if _f(a) or _f(b) else None for a, b in zip(bs('Equity Capital'), bs('Reserves'))]
    debt, assets, invest = bs('Borrowings', 'Borrowing'), bs('Total Assets'), bs('Investments')
    cfo, fcf, roce = cf('Cash from Operating Activity'), cf('Free Cash Flow'), ra('ROCE %')
    n = len(pl.years)
    out = dict(years=pl.years, financial=financial(st))

    def growth(xs, k):
        return cagr(xs[-1-k], xs[-1], k) if len(xs) > k else None
    for k in (3, 5, 10):
        out[f'sales_cagr{k}'] = growth(sales, k)
        out[f'profit_cagr{k}'] = growth(np_, k)
        out[f'eps_cagr{k}'] = growth(eps, k)
    out['sales'], out['profit'] = last(sales), last(np_)
    out['sales_ttm'], out['profit_ttm'] = pl.ttm_of('Sales', 'Revenue'), pl.ttm_of('Net Profit')
    out['eps_ttm'] = pl.ttm_of('EPS in Rs') or last(eps)
    out['opm'], out['opm_3y_ago'] = last(opm), (opm[-4] if len(opm) >= 4 else None)
    out['opm_avg5'] = round(sum(x for x in opm[-5:] if _f(x))/max(1, len([x for x in opm[-5:] if _f(x)])), 1) if opm else None
    roe = [100*p/((e+e0)/2) for p, e, e0 in zip(np_[1:], equity[1:], equity[:-1]) if _f(p) and _f(e) and _f(e0) and e+e0 > 0]
    out['roe'], out['roe_avg5'] = (round(roe[-1], 1) if roe else None), (round(sum(roe[-5:])/len(roe[-5:]), 1) if roe else None)
    out['roce'], out['roce_avg5'] = last(roce), (round(sum(x for x in roce[-5:] if _f(x))/max(1, len([x for x in roce[-5:] if _f(x)])), 1) if roce else None)
    e, d = last(equity), last(debt)
    out['equity'], out['debt'], out['investments'] = e, d, last(invest)
    out['debt_equity'] = round(d/e, 2) if _f(d) and _f(e) and e > 0 else None
    i, p = last(interest), last(pbt)
    out['interest'] = i
    out['interest_cover'] = round((p+i)/i, 1) if _f(i) and _f(p) and i > 0 else None
    out['tax'] = last(tax)
    out['payout'] = last(payout)
    pairs = [(c, q) for c, q in zip(cfo[-5:], np_[-5:]) if _f(c) and _f(q)]
    out['cash_conversion'] = round(sum(c for c, _ in pairs)/sum(q for _, q in pairs), 2) if pairs and sum(q for _, q in pairs) > 0 else None
    out['fcf'] = [x for x in fcf[-3:] if _f(x)]
    out['fcf_base'] = round(sum(out['fcf'])/len(out['fcf']), 1) if out['fcf'] else None
    debtor = ra('Debtor Days')
    out['debtor_days'], out['debtor_days_3y_ago'] = last(debtor), (debtor[-4] if len(debtor) >= 4 and _f(debtor[-4]) else None)
    out['wc_days'] = last(ra('Working Capital Days'))
    out['piotroski'], out['piotroski_detail'] = piotroski(np_, cfo, assets, debt, eps, opm, sales)
    out['history'] = [dict(year=y, sales=a, op=b, opm=c, profit=d_, eps=f, roce=g, cfo=h, fcf=k, debt=m)
                      for y, a, b, c, d_, f, g, h, k, m in zip(pl.years, sales, op, opm, np_, eps,
                                                               _align(ra, roce, pl), _align(cf, cfo, pl), _align(cf, fcf, pl), _align(bs, debt, pl))][-10:]
    return out


def _align(src, xs, pl):
    """Values of another table by the profit and loss years."""
    m = dict(zip(src.years, xs))
    return [m.get(y) for y in pl.years]


def piotroski(np_, cfo, assets, debt, eps, opm, sales):
    """Eight Piotroski signals on the last two years; (score, [(signal, passed)])."""
    try:
        a1, a0 = assets[-1], assets[-2]
        sig = [('Profit positive', np_[-1] > 0), ('Operating cash flow positive', cfo[-1] > 0),
               ('Return on assets rose', np_[-1]/a1 > np_[-2]/a0), ('Cash flow above profit', cfo[-1] > np_[-1]),
               ('Debt to assets fell', (debt[-1] or 0)/a1 <= (debt[-2] or 0)/a0),
               ('No new shares (profit per share kept pace)', np_[-1]/eps[-1] <= 1.02*np_[-2]/eps[-2] if eps[-1] and eps[-2] else False),
               ('Operating margin rose', opm[-1] >= opm[-2]), ('Asset turnover rose', sales[-1]/a1 >= sales[-2]/a0)]
        return sum(int(bool(ok)) for _, ok in sig), [dict(signal=s, passed=bool(ok)) for s, ok in sig]
    except (TypeError, IndexError, ZeroDivisionError):
        return None, []


def shareholding(st):
    cols = st.get('shareholding', {}).get('columns') or []
    rows = st.get('shareholding', {}).get('rows') or {}
    out = dict(quarter=cols[-1] if cols else None)
    for key, name in (('promoters', 'Promoters'), ('fii', 'FIIs'), ('dii', 'DIIs'), ('public', 'Public'), ('holders', 'No. of Shareholders')):
        v = [x for x in rows.get(name, []) if _f(x)]
        out[key] = v[-1] if v else None
        out[key+'_change4q'] = round(v[-1]-v[-5], 2) if len(v) >= 5 and key != 'holders' else None
        if key == 'holders' and len(v) >= 5 and v[-5]:
            out['holders_change4q'] = round(100*(v[-1]/v[-5]-1), 1)
    return out


def wacc(m, beta, mcap):
    """(cost of equity %, WACC %, notes) with the CAPM and the company's own borrowing cost."""
    b = clamp(beta if _f(beta) else 1., .6, 1.6)
    ke = max(KE_FLOOR, RF+b*ERP)
    d = m.get('debt') or 0
    kd = round(clamp(100*m['interest']/d, 6, 14), 1) if d > 0 and _f(m.get('interest')) else None
    tax = clamp((m.get('tax') or 25)/100, 0, .4)
    w = ke if not d or not _f(mcap) else (mcap*ke+d*(kd or 9.)*(1-tax))/(mcap+d)
    return round(ke, 2), round(w, 2), dict(beta=round(b, 2), rf=RF, erp=ERP, kd=kd, tax=round(100*tax))


def dcf_value(fcf0, g1, rate, gt=TERMINAL, years=5):
    """Present value (same units as fcf0) of 5 years at g1, 5 years fading to gt, then gt for ever."""
    r, g1, gt = rate/100, g1/100, gt/100
    if r <= gt:
        return None
    v, f = 0., fcf0
    for t in range(1, 2*years+1):
        g = g1 if t <= years else g1+(gt-g1)*(t-years)/years
        f *= 1+g
        v += f/(1+r)**t
    return v+f*(1+gt)/(r-gt)/(1+r)**(2*years)


def valuation(m, top, peers, beta, price, assumptions=None):
    a = dict(assumptions or {})
    out = dict(methods=[], notes=[])
    mcap = top.get('Market Cap')
    shares = mcap/top['Current Price'] if _f(mcap) and _f(top.get('Current Price')) and top['Current Price'] > 0 else None
    out['shares_cr'] = round(shares, 3) if shares else None
    eps = m.get('eps_ttm')
    pe = price/eps if _f(eps) and eps > 0 else None
    out['pe'] = round(pe, 1) if pe else None
    bvps = m['equity']/shares if shares and _f(m.get('equity')) else None
    out['pb'] = round(price/bvps, 2) if bvps and bvps > 0 else None
    out['dividend_yield'] = top.get('Dividend Yield')
    growth = [x for x in (m.get('sales_cagr5'), m.get('profit_cagr5')) if _f(x)] or [x for x in (m.get('sales_cagr3'), m.get('profit_cagr3')) if _f(x)]
    g1 = a.get('growth', round(clamp(sum(growth)/len(growth), 0, 25), 1) if growth else 8.)
    gt = a.get('terminal', TERMINAL)
    ke, w, how = wacc(m, beta, mcap)
    ke = a.get('cost_of_equity', ke)
    w = a.get('discount', w)
    out.update(growth=g1, terminal=gt, cost_of_equity=ke, discount=w, capm=how)
    if m.get('financial'):
        roe = a.get('roe', m.get('roe_avg5') or m.get('roe'))
        if _f(roe) and bvps:
            g = min(roe*(1-(m.get('payout') or 20)/100), 10., ke-3)
            pb = (min(roe, 25)-g)/(ke-g)
            v = pb*bvps
            out['methods'].append(dict(name='Justified price-to-book', value=round(v, 2),
                                       how=f'(ROE {roe:.1f}% − growth {g:.1f}%) ÷ (cost of equity {ke:.1f}% − growth {g:.1f}%) = {pb:.2f} × book value {rupees(bvps)}'))
        out['notes'].append('Bank or finance company: a cash-flow DCF does not apply (deposits and loans are its raw material), so the justified price-to-book model is used.')
    else:
        base = m.get('fcf_base')
        if _f(base) and base > 0 and shares:
            ev = dcf_value(base, g1, w, gt)
            if ev:
                equity = ev-(m.get('debt') or 0)+(m.get('investments') or 0)
                v = equity/shares
                out['methods'].append(dict(name='Discounted free cash flow', value=round(v, 2),
                                           how=f'Free cash flow ₹{base:,.0f} Cr (3-year average) growing {g1:.1f}% for 5 years, fading to {gt:.1f}%; '
                                               f'discounted at {w:.1f}% (cost of equity {ke:.1f}% = {RF}% + beta {how["beta"]} × {ERP}%); '
                                               f'minus debt, plus investments, ÷ {shares:,.2f} Cr shares'))
                lo, hi = -20., 60.
                for _ in range(60):
                    mid = (lo+hi)/2
                    val = dcf_value(base, mid, w, gt)
                    if val is None:
                        break
                    if (val-(m.get('debt') or 0)+(m.get('investments') or 0))/shares > price:
                        hi = mid
                    else:
                        lo = mid
                out['implied_growth'] = round((lo+hi)/2, 1)
        else:
            out['notes'].append('Free cash flow was negative or missing over the last three years, so no cash-flow DCF is made.')
    eg = a.get('eps_growth', m.get('eps_cagr5') if _f(m.get('eps_cagr5')) else m.get('eps_cagr3'))
    if pe and _f(eg) and eg > 0:
        out['peg'] = round(pe/eg, 2)
        v = eps*clamp(eg, 8, 30)
        out['methods'].append(dict(name='PEG fair value', value=round(v, 2), how=f'EPS {rupees(eps)} × fair P/E equal to EPS growth {eg:.1f}% (held between 8 and 30)'))
    pes = [p['pe'] for p in peers if _f(p.get('pe')) and 0 < p['pe'] < 150]
    if pes and _f(eps) and eps > 0:
        mp = median(pes) if 'peer_pe_pct' not in a else percentile(pes, a['peer_pe_pct'])
        out['peer_pe'] = round(mp, 1)
        out['methods'].append(dict(name='Peers\' median P/E', value=round(eps*mp, 2), how=f'EPS {rupees(eps)} × peers\' median P/E {mp:.1f} ({len(pes)} peers)'))
    vals = [x['value'] for x in out['methods'] if _f(x['value']) and x['value'] > 0]
    if vals:
        out['intrinsic'] = round(median(vals), 2)
        out['upside'] = round(100*(out['intrinsic']/price-1), 1)
    return out


def percentile(xs, q):
    """The q-th percentile (0-100) with linear interpolation, as numpy does by default."""
    v = sorted(xs)
    if len(v) == 1:
        return v[0]
    k = (len(v)-1)*q/100
    lo = int(k)
    return v[lo]+(v[min(lo+1, len(v)-1)]-v[lo])*(k-lo)


CORE_METRICS = ('sales_cagr5', 'profit_cagr5', 'eps_cagr5', 'opm', 'roe', 'roce', 'debt_equity', 'interest_cover', 'cash_conversion',
                'fcf_base', 'piotroski', 'eps_ttm')


# Scenarios (written 19 Dec 2026, Phase 7): the base is the model as made; bull and bear move each input by a stated step.
WEIGHTS = dict(bear=25, base=50, bull=25)        # % chance given to each case: an assumption, not a measured probability
STEP_MIN = 3.                                    # growth moves by a third of itself, at least this many points
BULL_RATE, BEAR_RATE = -.5, 1.                   # points off / on the discount rate and the cost of equity
ROE_STEP = 2.                                    # banks: points on / off the return on equity


def scenarios(m, top, peers, beta, price, assumptions, base):
    """Bear, base and bull fair values, their inputs, and the probability-weighted value. `base` is valuation() as made."""
    if not base.get('methods') or not _f(price):
        return None
    a = dict(assumptions or {})
    g = base['growth']
    step = round(max(STEP_MIN, abs(g)/3), 1)
    eg = m.get('eps_cagr5') if _f(m.get('eps_cagr5')) else m.get('eps_cagr3')
    roe = m.get('roe_avg5') or m.get('roe')
    out = dict(step=step, weights=WEIGHTS, cases={})
    for case, sign in (('bear', -1), ('base', 0), ('bull', 1)):
        if case == 'base':
            v = base
        else:
            rate = BULL_RATE if sign > 0 else BEAR_RATE
            # the same 0-25% limits as the base model's growth; a growth the user typed is never cut
            x = dict(a, growth=round(clamp(g+sign*step, min(0., g), max(25., g)), 1), discount=round(base['discount']+rate, 2),
                     cost_of_equity=round(base['cost_of_equity']+rate, 2), peer_pe_pct=75 if sign > 0 else 25)
            if _f(eg):
                x['eps_growth'] = round(eg+sign*step, 1)
            if m.get('financial') and _f(roe):
                x['roe'] = round(roe+sign*ROE_STEP, 1)
            v = valuation(m, top, peers, beta, price, x)
        iv = v.get('intrinsic')
        out['cases'][case] = dict(growth=v.get('growth'), discount=v.get('discount'), cost_of_equity=v.get('cost_of_equity'),
                                  intrinsic=iv, upside=round(100*(iv/price-1), 1) if _f(iv) else None,
                                  methods=[dict(name=x['name'], value=x['value']) for x in v.get('methods', [])])
    vals = {k: c['intrinsic'] for k, c in out['cases'].items()}
    if all(_f(x) for x in vals.values()):
        w = round(sum(vals[k]*WEIGHTS[k] for k in vals)/100, 2)
        out.update(weighted=w, weighted_upside=round(100*(w/price-1), 1))
    return out


# Conviction (written 19 Dec 2026, Phase 7): how firmly the evidence supports the rating. A rule score, not a probability,
# not back-tested; every report keeps it in the journal so it can be checked against what the price did.
CONVICTION_LEVELS = ((70, 'HIGH'), (45, 'MEDIUM'), (0, 'LOW'))
HIGH_NEEDS_SPREAD = 1.6      # HIGH also needs the valuation methods within this ratio (added 19 Dec after the first real report)


def conviction(rating, val, sc, q, industry, rk, available, total):
    parts = []

    def add(name, points, of, why):
        parts.append(dict(name=name, points=points, of=of, why=why))
    vals = [x['value'] for x in val.get('methods', []) if _f(x['value']) and x['value'] > 0]
    if len(vals) >= 2:
        spread = max(vals)/min(vals)
        add('Methods agree', 20 if spread <= 1.3 else 10 if spread <= 1.6 else 0, 20,
            f'the highest fair value is {spread:.2f} times the lowest ({len(vals)} methods)')
    else:
        add('Methods agree', 5 if vals else 0, 20, f'{len(vals)} valuation method(s) only')
    cases = (sc or {}).get('cases') or {}
    bear, bull = (cases.get('bear') or {}).get('upside'), (cases.get('bull') or {}).get('upside')
    if rating == 'BUY':
        pts = 25 if _f(bear) and bear >= 0 else 12 if _f(sc.get('weighted_upside') if sc else None) and sc['weighted_upside'] >= 15 else 0
        add('Scenarios back it', pts, 25, f'bear case {pct(bear)}, probability-weighted {pct((sc or {}).get("weighted_upside"))} from the price')
    elif rating == 'SELL':
        pts = 25 if _f(bull) and bull <= 0 else 12 if _f((sc or {}).get('weighted_upside')) and sc['weighted_upside'] <= -15 else 0
        add('Scenarios back it', pts, 25, f'bull case {pct(bull)}, probability-weighted {pct((sc or {}).get("weighted_upside"))} from the price')
    else:
        inside = _f(bear) and _f(bull) and bear <= 0 <= bull
        add('Scenarios back it', 15 if inside else 5, 25, f'the price is {"between" if inside else "outside"} the bear ({pct(bear)}) and bull ({pct(bull)}) cases')
    if q is None:
        add('Quality', 0, 20, 'no quality score')
    elif rating == 'SELL':
        add('Quality', 20 if q < 40 else 10 if q < 55 else 0, 20, f'quality {q}/100 (low quality supports a SELL)')
    else:
        add('Quality', 20 if q >= 70 else 12 if q >= 55 else 0, 20, f'quality {q}/100')
    share = available/total if total else 0
    add('Data complete', 15 if share >= .95 else 8 if share >= .85 else 0, 15, f'{available} of {total} figures could be worked out')
    opposite = {('BUY', 'SELL'), ('SELL', 'BUY')}
    add('Industry agrees', 10 if industry == rating else 0 if (rating, industry) in opposite else 5, 10, f'industry trend {industry}')
    close, dma = rk.get('close'), rk.get('dma200')
    if _f(close) and _f(dma):
        agree = (close >= dma) if rating == 'BUY' else (close < dma) if rating == 'SELL' else True
        add('Price trend agrees', 10 if agree else 0, 10, f'price {"above" if close >= dma else "below"} its 200-day average')
    else:
        add('Price trend agrees', 0, 10, 'no price trend')
    score = sum(p['points'] for p in parts)
    level = next(name for floor, name in CONVICTION_LEVELS if score >= floor)
    capped = None
    if level == 'HIGH' and not (len(vals) >= 2 and max(vals)/min(vals) <= HIGH_NEEDS_SPREAD):
        level, capped = 'MEDIUM', f'HIGH needs the valuation methods within {HIGH_NEEDS_SPREAD} times of each other'
    return dict(score=score, level=level, parts=parts, capped=capped,
                note='A rule score out of 100 of how firmly the evidence supports the rating; not a probability, not back-tested.')


def quality(m):
    fin = m.get('financial')
    parts = [('Return on capital', m.get('roe_avg5') if fin else m.get('roce_avg5'), 8, 25, 20),
             ('Return on equity', m.get('roe'), 8, 20, 10),
             ('Sales growth (5 years)', m.get('sales_cagr5') if _f(m.get('sales_cagr5')) else m.get('sales_cagr3'), 0, 15, 15),
             ('Profit growth (5 years)', m.get('profit_cagr5') if _f(m.get('profit_cagr5')) else m.get('profit_cagr3'), 0, 18, 15),
             ('Low debt', None if fin or not _f(m.get('debt_equity')) else 1-m['debt_equity'], 0, 1, 10),
             ('Interest cover', None if fin else m.get('interest_cover'), 1.5, 8, 5),
             ('Cash conversion', None if fin else m.get('cash_conversion'), .5, 1., 15),
             ('Piotroski score', m.get('piotroski'), 0, 8, 10)]
    got, weight, detail = 0., 0., []
    for name, v, lo, hi, w in parts:
        if not _f(v):
            continue
        s = clamp((v-lo)/(hi-lo), 0, 1)
        got += s*w
        weight += w
        detail.append(dict(name=name, value=v, points=round(s*w, 1), of=w))
    return (round(100*got/weight) if weight else None), detail


def industry_rating(returns, peers):
    i1, n1 = returns.get(1, {}).get('industry', {}).get('total'), returns.get(1, {}).get('nifty', {}).get('total')
    sg = [p['sales_q_growth'] for p in peers if _f(p.get('sales_q_growth'))]
    pg = [p['profit_q_growth'] for p in peers if _f(p.get('profit_q_growth'))]
    points, why = 0, []
    if _f(i1) and _f(n1):
        if i1 > n1:
            points += 1
            why.append(f'peers returned {pct(i1)} in a year against the NIFTY 50\'s {pct(n1)}')
        elif i1 < n1-5:
            points -= 1
            why.append(f'peers lagged the NIFTY 50 ({pct(i1)} against {pct(n1)} in a year)')
    if pg:
        mp = median(pg)
        points += 1 if mp >= 10 else -1 if mp < 0 else 0
        why.append(f'peers\' median latest-quarter profit growth {pct(mp, 0)}')
    if sg:
        ms = median(sg)
        points += 1 if ms >= 10 else -1 if ms < 3 else 0
        why.append(f'median quarterly sales growth {pct(ms, 0)}')
    rating = 'BUY' if points >= 2 else 'SELL' if points <= -2 else 'HOLD'
    return rating, why


def company_rating(val, q):
    up = val.get('upside')
    if not _f(up) or q is None:
        return 'HOLD', 'Not enough data for a fair value or quality score: held at HOLD.'
    if up >= 15 and q >= 60:
        return 'BUY', f'Fair value {pct(up)} above the price with quality {q}/100.'
    if up <= -20 or (q < 40 and up < 0):
        return 'SELL', f'Fair value {pct(up)} from the price with quality {q}/100.'
    return 'HOLD', f'Fair value {pct(up)} from the price with quality {q}/100: neither a 15% margin of safety with quality 60+, nor 20% overvalued.'


def expected_return(val):
    if not _f(val.get('upside')):
        return None
    return round(clamp(val['growth']+(val.get('dividend_yield') or 0)+val['upside']/3, -40, 60), 1)


class Said(list):
    """Sentences, each with the figures it uses (keys of insights/fundamentals/provenance.Ledger) in .refs."""
    def __init__(self):
        super().__init__()
        self.refs = []

    def add(self, text, *refs):
        self.append(text)
        self.refs.append(list(refs))


def risks(m, sh, val, rk, peers_pe):
    risk, strong = Said(), Said()
    de, ic, cc = m.get('debt_equity'), m.get('interest_cover'), m.get('cash_conversion')
    if not m.get('financial'):
        if _f(de) and de > 1:
            risk.add(f'High debt: debt is {de:.2f} times equity.', 'm:debt_equity')
        if _f(ic) and ic < 3:
            risk.add(f'Weak interest cover: profit before interest covers interest only {ic:.1f} times.', 'm:interest_cover')
        if _f(cc) and cc < .7:
            risk.add(f'Profits are not turning into cash: operating cash flow was {cc:.2f} times net profit over 5 years.', 'm:cash_conversion')
        if _f(de) and de < .1:
            strong.add('Almost no debt, so higher interest rates barely touch it.', 'm:debt_equity')
        if _f(ic) and ic > 10:
            strong.add(f'Interest is covered {ic:.0f} times.', 'm:interest_cover')
        if _f(cc) and cc >= .9:
            strong.add(f'Profits convert to cash ({cc:.2f} times net profit over 5 years).', 'm:cash_conversion')
    dd, dd0 = m.get('debtor_days'), m.get('debtor_days_3y_ago')
    if _f(dd) and _f(dd0) and dd0 > 0 and dd > 1.2*dd0:
        risk.add(f'Customers pay more slowly: debtor days rose from {dd0:.0f} to {dd:.0f} in 3 years.', 'm:debtor_days_3y_ago', 'm:debtor_days')
    o, o0 = m.get('opm'), m.get('opm_3y_ago')
    if not m.get('financial') and _f(o) and _f(o0) and o < o0-3:
        risk.add(f'Margins are shrinking: operating margin fell from {o0:.0f}% to {o:.0f}% in 3 years.', 'm:opm_3y_ago', 'm:opm')
    if _f(m.get('profit_cagr3')) and m['profit_cagr3'] < 0:
        risk.add(f'Profit has fallen {m["profit_cagr3"]:.1f}% a year over 3 years.', 'm:profit_cagr3')
    if _f(m.get('roce_avg5')) and m['roce_avg5'] >= 20:
        strong.add(f'High return on capital: ROCE averaged {m["roce_avg5"]:.0f}% over 5 years, a sign of a durable advantage.', 'm:roce_avg5')
    pe = val.get('pe')
    if _f(pe) and _f(peers_pe) and pe > 1.5*peers_pe:
        risk.add(f'Valuation risk: P/E {pe:.1f} is well above the peers\' median {peers_pe:.1f}; disappointment would hurt the price.', 'v:pe', 'v:peer_pe')
    for key, who in (('promoters', 'Promoters'), ('fii', 'Foreign institutions')):
        ch = sh.get(key+'_change4q')
        if _f(ch) and ch <= -2:
            risk.add(f'{who} cut their holding by {abs(ch):.1f} points in a year.', f'sh:{key}_change4q')
        elif _f(ch) and ch >= 2:
            strong.add(f'{who} raised their holding by {ch:.1f} points in a year.', f'sh:{key}_change4q')
    if _f(sh.get('dii_change4q')) and sh['dii_change4q'] >= 2:
        strong.add(f'Domestic institutions raised their holding by {sh["dii_change4q"]:.1f} points in a year. Index funds can be a part of it: see the hold check.', 'sh:dii_change4q')
    if _f(rk.get('beta')) and rk['beta'] > 1.3:
        risk.add(f'Moves more than the market: beta {rk["beta"]:.2f} against the NIFTY 50.', 'rk:beta')
    if _f(rk.get('max_drawdown')) and rk['max_drawdown'] < -50:
        risk.add(f'Deep falls before: the price fell {abs(rk["max_drawdown"]):.0f}% from a peak within 5 years.', 'rk:max_drawdown')
    if _f(rk.get('close')) and _f(rk.get('dma200')) and rk['close'] < rk['dma200']:
        risk.add('The price is below its 200-day average: the market trend in the share is down for now.', 'rk:close', 'rk:dma200')
    return risk, strong


def report(st, prices, assumptions=None, now=None):
    """The full report. prices: dict(returns=..., risk=..., notes=[...], close=float|None)."""
    m = metrics(st)
    sh = shareholding(st)
    top = st.get('top') or {}
    rk = prices.get('risk') or {}
    price = rk.get('close') or top.get('Current Price')
    peers = [p for p in st.get('peers') or [] if p.get('symbol') != st['symbol']]
    val = valuation(m, top, peers, rk.get('beta'), price, assumptions) if _f(price) else dict(methods=[], notes=['No price.'])
    q, qdetail = quality(m)
    ind, ind_why = industry_rating(prices.get('returns') or {}, peers)
    rating, why = company_rating(val, q)
    exp = expected_return(val) if val.get('methods') else None
    risk, strong = risks(m, sh, val, rk, val.get('peer_pe'))
    mon = monitoring(m, val, sh, rk)
    sc = scenarios(m, top, peers, rk.get('beta'), price, assumptions, val) if val.get('methods') else None
    core = [m.get(k) for k in CORE_METRICS] + [val.get(k) for k in ('pe', 'intrinsic')] + [sh.get(k) for k in ('promoters', 'fii', 'dii')] + \
        [((prices.get('returns') or {}).get(y) or {}).get('company', {}).get('total') for y in (1, 5)] + [rk.get('close'), rk.get('dma200')]
    conv = conviction(rating, val, sc, q, ind, rk, sum(1 for x in core if _f(x)), len(core))
    mine = next((p for p in st.get('peers') or [] if p.get('symbol') == st['symbol']), None)
    group = [p for p in st.get('peers') or [] if _f(p.get('sales_q'))]
    sales_qs, profit_qs = quarterly(st.get('quarters', {}), 'Sales', 'Revenue'), quarterly(st.get('quarters', {}), 'Net Profit')

    def yoy(v):
        return round(100*(v[-1]/v[-5]-1), 1) if len(v) >= 5 and _f(v[-1]) and _f(v[-5]) and v[-5] > 0 else None
    sales_q = (sales_qs or [None])[-1]
    share = round(100*sales_q/(sales_q+sum(p['sales_q'] for p in group if p.get('symbol') != st['symbol'])), 1) \
        if _f(sales_q) and group else None
    bigger = sum(1 for p in peers if _f(p.get('mcap')) and _f(top.get('Market Cap')) and p['mcap'] > top['Market Cap'])
    return dict(symbol=st['symbol'], name=st.get('name'), about=st.get('about'), sector=st.get('sector'), industry=st.get('industry'),
                peer_group=st.get('peer_group'), price=price, top=top, metrics=m, shareholding=sh, valuation=val, quality=q,
                quality_detail=qdetail, industry_rating=ind, industry_why=ind_why, rating=rating, rating_why=why,
                expected_return=exp, risks=risk, strengths=strong, peers=peers[:10], peer_share=share, rank=bigger+1,
                returns=prices.get('returns'), risk_stats=rk, notes=(prices.get('notes') or [])+val.get('notes', []),
                growth_published=st.get('growth'), self_row=mine, quarter=dict(sales=yoy(sales_qs), profit=yoy(profit_qs)), asof=str(now.date()) if now else None,
                monitoring=mon, monitoring_refs=mon.refs, risk_refs=risk.refs, strength_refs=strong.refs, scenarios=sc, conviction=conv,
                columns=dict(quarters=st.get('quarters', {}).get('columns') or [], shareholding=(st.get('shareholding') or {}).get('columns') or []),
                retrieved=st.get('retrieved'))


def monitoring(m, val, sh, rk):
    out = Said()
    out.add('Re-run this report after every quarterly result (the page updates within days of the filing) and when the price moves 10%.',
            'rule:rerun_move')
    iv = val.get('intrinsic')
    if _f(iv):
        out.add(f'Buy zone: below {rupees(iv/1.15)} (15% under the fair value {rupees(iv)}). Over-valued above {rupees(iv*1.2)}: the rating turns SELL there.',
                'v:buy_below', 'rule:buy_margin', 'v:intrinsic', 'v:sell_above')
    if _f(m.get('opm')):
        out.add(f'Margin: operating margin {m["opm"]:.0f}% now; a fall of 3 points or more is a warning.', 'm:opm', 'rule:margin_warning')
    if _f(val.get('implied_growth')):
        out.add(f'Growth the price assumes: {val["implied_growth"]:.1f}% a year of free-cash-flow growth for 5 years; '
                f'compare each year\'s actual growth with it.', 'v:implied_growth')
    if _f(sh.get('fii')):
        out.add(f'Ownership: foreign institutions {sh["fii"]:.1f}%, domestic {sh.get("dii") or 0:.1f}%, promoters {sh.get("promoters") or 0:.1f}% '
                f'({sh.get("quarter")}); a 2-point fall in a year is a warning.', 'sh:fii', 'sh:dii', 'sh:promoters', 'rule:holding_warning')
    if _f(rk.get('dma200')):
        out.add(f'Trend: 200-day average {rupees(rk["dma200"])}; a close below it means the market is not yet agreeing with the value case.',
                'rk:dma200')
    out.add('The saved report keeps its date, price and rating, so the rating can be checked against what the price did.')
    return out
