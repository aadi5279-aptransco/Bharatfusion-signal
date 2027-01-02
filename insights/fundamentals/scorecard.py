"""One scorecard per company and the views of seven well-known investors, from a fundamental report.

Our own version of a multi-pillar stock score: five pillars from the published statements, Dhan prices and shareholding,
each 0-100 on fixed, written thresholds (no universe-wide ranking is possible: the statements source limits bulk
reading), weighted by investing style. The investor views are checklists of each investor's publicly documented
criteria, applied to the same numbers; every check shows its value, so nothing is a black box.

Written on 16 December 2026 and NOT back-tested: statements as they were known at past dates are not available for
the whole market. The positional and multibagger lists keep their tested order; this is a second opinion.
"""
from __future__ import annotations

from insights.fundamentals.analysis import _f

STYLES = {
    'positional': dict(technicals=.35, growth=.25, quality=.15, ownership=.15, valuation=.10),
    'multibagger': dict(quality=.30, growth=.30, valuation=.20, ownership=.10, technicals=.10),
    'balanced': dict(quality=.25, growth=.25, valuation=.20, technicals=.15, ownership=.15),
}
NAMES = dict(quality='Business quality', growth='Growth', valuation='Valuation', technicals='Technicals', ownership='Ownership')


def points(x, bad, good):
    """0 at `bad`, 100 at `good`, straight line between (either direction)."""
    if not _f(x):
        return None
    t = (x-bad)/(good-bad)
    return round(100*min(1., max(0., t)))


def _avg(parts):
    """Weighted average of the parts that could be measured; (score, [driver rows])."""
    got = [(w, p) for name, x, p, w in parts if p is not None]
    rows = [dict(name=name, value=x, points=p) for name, x, p, w in parts]
    if not got or sum(w for w, _ in got) < .4*sum(w for *_, w in parts):
        return None, rows
    return round(sum(w*p for w, p in got)/sum(w for w, _ in got)), rows


def _ret(r, years, who):
    x = (r.get('returns') or {}).get(years) or (r.get('returns') or {}).get(str(years)) or {}
    return (x.get(who) or {}).get('total')


def facts(r):
    m, v, sh, rk = r['metrics'], r['valuation'], r.get('shareholding') or {}, r.get('risk_stats') or {}
    q = r.get('quarter') or {}
    c1, n1 = _ret(r, 1, 'company'), _ret(r, 1, 'nifty')
    close = rk.get('close') or r.get('price')
    return dict(
        financial=bool(m.get('financial')), roce5=m.get('roce_avg5'), roe5=m.get('roe_avg5'), roe=m.get('roe'), opm5=m.get('opm_avg5'),
        de=m.get('debt_equity'), cover=m.get('interest_cover'), cash=m.get('cash_conversion'), piotroski=m.get('piotroski'),
        sales5=m.get('sales_cagr5') if _f(m.get('sales_cagr5')) else m.get('sales_cagr3'), sales3=m.get('sales_cagr3'), sales10=m.get('sales_cagr10'),
        profit5=m.get('profit_cagr5') if _f(m.get('profit_cagr5')) else m.get('profit_cagr3'), profit3=m.get('profit_cagr3'),
        eps5=m.get('eps_cagr5') if _f(m.get('eps_cagr5')) else m.get('eps_cagr3'), eps3=m.get('eps_cagr3'),
        q_sales=q.get('sales'), q_profit=q.get('profit'), payout=m.get('payout'),
        losses10=sum(1 for h in (m.get('history') or [])[-10:] if _f(h.get('profit')) and h['profit'] <= 0),
        years=len([h for h in (m.get('history') or [])[-10:] if _f(h.get('profit'))]),
        pe=v.get('pe'), pb=v.get('pb'), peg=v.get('peg'), peer_pe=v.get('peer_pe'), upside=v.get('upside'),
        implied=v.get('implied_growth'), past=v.get('growth'),
        above200=round(100*(close/rk['dma200']-1), 1) if _f(close) and _f(rk.get('dma200')) else None,
        off_high=round(100*(close/rk['high52']-1), 1) if _f(close) and _f(rk.get('high52')) else None,
        off_low=round(100*(close/rk['low52']-1), 1) if _f(close) and _f(rk.get('low52')) else None,
        vs_nifty=round(c1-n1, 1) if _f(c1) and _f(n1) else None,
        promoters=sh.get('promoters'), promoters_ch=sh.get('promoters_change4q'),
        inst=round((sh.get('fii') or 0)+(sh.get('dii') or 0), 1) if _f(sh.get('fii')) or _f(sh.get('dii')) else None,
        inst_ch=round((sh.get('fii_change4q') or 0)+(sh.get('dii_change4q') or 0), 2) if _f(sh.get('fii_change4q')) or _f(sh.get('dii_change4q')) else None,
        holders_ch=sh.get('holders_change4q'),
        mcap=(r.get('top') or {}).get('Market Cap'),
    )


def pillars(f):
    out = {}
    fin = f['financial']
    out['quality'] = _avg([
        ('Return on equity, 5-yr avg %' if fin else 'ROCE, 5-yr avg %', f['roe5'] if fin else f['roce5'], points(f['roe5'] if fin else f['roce5'], 8, 25), 3),
        ('Cash flow ÷ profit, 5 yrs', f['cash'], None if fin else points(f['cash'], .4, 1.), 2),
        ('Debt ÷ equity', f['de'], None if fin else points(f['de'], 1.5, .1), 2),
        ('Interest cover', f['cover'], None if fin else points(f['cover'], 1.5, 10), 1),
        ('Piotroski (of 8)', f['piotroski'], points(f['piotroski'], 2, 7), 2),
        ('Operating margin, 5-yr avg %', f['opm5'], None if fin else points(f['opm5'], 5, 25), 1)])
    out['growth'] = _avg([
        ('Sales growth, 5 yrs %/yr', f['sales5'], points(f['sales5'], 0, 20), 2), ('Profit growth, 5 yrs %/yr', f['profit5'], points(f['profit5'], 0, 25), 2),
        ('Profit growth, 3 yrs %/yr', f['profit3'], points(f['profit3'], 0, 25), 2), ('EPS growth, 5 yrs %/yr', f['eps5'], points(f['eps5'], 0, 25), 1),
        ('Latest quarter sales vs a year ago %', f['q_sales'], points(f['q_sales'], -5, 25), 1),
        ('Latest quarter profit vs a year ago %', f['q_profit'], points(f['q_profit'], -10, 35), 2)])
    rel = round(f['pe']/f['peer_pe'], 2) if _f(f['pe']) and _f(f['peer_pe']) and f['peer_pe'] > 0 else None
    gap = round(f['implied']-f['past'], 1) if _f(f['implied']) and _f(f['past']) else None
    out['valuation'] = _avg([
        ('Fair value vs price %', f['upside'], points(f['upside'], -40, 30), 3), ('PEG', f['peg'], points(f['peg'], 3, .8), 2),
        ('P/E ÷ peers\' P/E', rel, points(rel, 2, .7), 2), ('Growth the price assumes minus past growth (points)', gap, points(gap, 10, -5), 1)])
    out['technicals'] = _avg([
        ('% above the 200-day average', f['above200'], points(f['above200'], -15, 10), 2), ('% from the 52-week high', f['off_high'], points(f['off_high'], -40, -3), 2),
        ('% above the 52-week low', f['off_low'], points(f['off_low'], 5, 60), 1), ('1-year return minus NIFTY 50 (points)', f['vs_nifty'], points(f['vs_nifty'], -20, 25), 3)])
    out['ownership'] = _avg([
        ('FII + DII change, 4 quarters (points)', f['inst_ch'], points(f['inst_ch'], -3, 3), 3), ('Promoter change, 4 quarters (points)', f['promoters_ch'], points(f['promoters_ch'], -3, 1), 2),
        ('Promoter holding %', f['promoters'], points(f['promoters'], 25, 60), 1), ('Shareholder count change, 4 quarters %', f['holders_ch'], points(f['holders_ch'], 40, -5), 1)])
    return out


def overall(p, style):
    w = STYLES[style]
    got = [(w[k], p[k][0]) for k in w if p.get(k) and p[k][0] is not None]
    if sum(x for x, _ in got) < .6:
        return None
    return round(sum(x*s for x, s in got)/sum(x for x, _ in got))


def label(s):
    return '—' if s is None else 'Strong' if s >= 70 else 'Good' if s >= 55 else 'Average' if s >= 40 else 'Weak'


def _check(text, value, ok):
    return dict(check=text, value=value, passed=None if ok is None else bool(ok))


def _cmp(x, fn):
    return fn(x) if _f(x) else None


def personas(f):
    fin = f['financial']
    L = []

    def add(name, style, checks, need):
        known = [c for c in checks if c['passed'] is not None]
        passed = sum(c['passed'] for c in known)
        verdict = 'Not enough data' if len(known) < max(2, len(checks)-2) else 'Fits' if passed >= need else 'Partly fits' if passed >= -(-len(checks)//2) else 'Does not fit'
        L.append(dict(name=name, style=style, checks=checks, passed=passed, of=len(checks), verdict=verdict))

    add('Warren Buffett', 'A durable, high-return business at a sensible price', [
        _check('Return on capital 15%+ for 5 years', f['roe5'] if fin else f['roce5'], _cmp(f['roe5'] if fin else f['roce5'], lambda x: x >= 15)),
        _check('Little debt (debt ÷ equity at most 0.5)', f['de'], None if fin else _cmp(f['de'], lambda x: x <= .5)),
        _check('Profit grew 10%+ a year for 5 years', f['profit5'], _cmp(f['profit5'], lambda x: x >= 10)),
        _check('Profits turn into cash (0.8+)', f['cash'], None if fin else _cmp(f['cash'], lambda x: x >= .8)),
        _check('No loss year in the last 10', f['losses10'], f['losses10'] == 0 if f['years'] >= 5 else None),
        _check('Price at or below fair value', f['upside'], _cmp(f['upside'], lambda x: x >= 0))], 5)
    add('Peter Lynch', 'Growth at a reasonable price', [
        _check('PEG at most 1', f['peg'], _cmp(f['peg'], lambda x: 0 < x <= 1)),
        _check('EPS growth 15-35% a year', f['eps5'], _cmp(f['eps5'], lambda x: 15 <= x <= 35)),
        _check('Low debt (debt ÷ equity at most 0.5)', f['de'], None if fin else _cmp(f['de'], lambda x: x <= .5)),
        _check('P/E below the peers\' median', f['pe'], _cmp(f['pe'], lambda x: _f(f['peer_pe']) and x < f['peer_pe'])),
        _check('Not crowded by institutions (FII + DII under 35%)', f['inst'], _cmp(f['inst'], lambda x: x < 35))], 4)
    add('Benjamin Graham', 'Defensive value with a margin of safety', [
        _check('P/E at most 15', f['pe'], _cmp(f['pe'], lambda x: 0 < x <= 15)),
        _check('P/E × P/B at most 22.5', round(f['pe']*f['pb'], 1) if _f(f['pe']) and _f(f['pb']) else None,
               f['pe']*f['pb'] <= 22.5 if _f(f['pe']) and _f(f['pb']) and f['pe'] > 0 else None),
        _check('Profit in each of the last 10 years', f['losses10'], f['losses10'] == 0 if f['years'] >= 8 else None),
        _check('Pays a dividend', f['payout'], _cmp(f['payout'], lambda x: x > 0)),
        _check('Debt at most equity', f['de'], None if fin else _cmp(f['de'], lambda x: x <= 1))], 4)
    add('Joel Greenblatt', 'Magic formula: a good business at a cheap price', [
        _check('Return on capital 20%+', f['roce5'], None if fin else _cmp(f['roce5'], lambda x: x >= 20)),
        _check('Earnings yield 6%+ (P/E at most 16.7)', f['pe'], None if fin else _cmp(f['pe'], lambda x: 0 < x <= 100/6))], 2)
    add("William O'Neil", 'CAN SLIM growth leaders', [
        _check('C: latest quarter profit up 25%+', f['q_profit'], _cmp(f['q_profit'], lambda x: x >= 25)),
        _check('A: EPS up 20%+ a year for 3 years', f['eps3'], _cmp(f['eps3'], lambda x: x >= 20)),
        _check('N: within 15% of the 52-week high', f['off_high'], _cmp(f['off_high'], lambda x: x >= -15)),
        _check('L: beat the NIFTY 50 by 10+ points in a year', f['vs_nifty'], _cmp(f['vs_nifty'], lambda x: x >= 10)),
        _check('I: institutions added in the last 4 quarters', f['inst_ch'], _cmp(f['inst_ch'], lambda x: x > 0))], 4)
    add('Mark Minervini', 'Stage 2 trend leaders with rising earnings', [
        _check('Above the 200-day average', f['above200'], _cmp(f['above200'], lambda x: x > 0)),
        _check('Within 25% of the 52-week high', f['off_high'], _cmp(f['off_high'], lambda x: x >= -25)),
        _check('At least 30% above the 52-week low', f['off_low'], _cmp(f['off_low'], lambda x: x >= 30)),
        _check('Stronger than the NIFTY 50 over a year', f['vs_nifty'], _cmp(f['vs_nifty'], lambda x: x > 0)),
        _check('Latest quarter profit up on a year ago', f['q_profit'], _cmp(f['q_profit'], lambda x: x > 0))], 5)
    add('Raamdeo Agrawal', 'QGLP: quality, growth, longevity, price', [
        _check('Q: return on capital 20%+ for 5 years', f['roe5'] if fin else f['roce5'], _cmp(f['roe5'] if fin else f['roce5'], lambda x: x >= 20)),
        _check('G: profit growth 15%+ a year for 5 years', f['profit5'], _cmp(f['profit5'], lambda x: x >= 15)),
        _check('L: sales grew 10%+ a year for 10 years', f['sales10'], _cmp(f['sales10'], lambda x: x >= 10)),
        _check('P: PEG at most 1.5', f['peg'], _cmp(f['peg'], lambda x: 0 < x <= 1.5))], 3)
    return L


def scorecard(r):
    f = facts(r)
    p = pillars(f)
    styles = {s: overall(p, s) for s in STYLES}
    views = personas(f)
    return dict(pillars={k: dict(name=NAMES[k], score=v[0], label=label(v[0]), drivers=v[1]) for k, v in p.items()},
                overall={s: dict(score=x, label=label(x)) for s, x in styles.items()}, weights=STYLES, personas=views,
                fits=[x['name'] for x in views if x['verdict'] == 'Fits'], method=__doc__.strip())
