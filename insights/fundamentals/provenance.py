"""Where every figure of the fundamental report comes from (fundamental engine, Phase 6).

Each figure the report shows is one record: its value, unit, period, source (with the page link), the date it was
retrieved, and its type:
  actual      published by the company (the statements on the company page) or traded (Dhan's daily prices)
  calculated  arithmetic on actual figures (a growth rate, an average, a ratio, a median of the peers)
  estimated   the valuation model's output (fair values, implied growth, the next-year estimate)
  assumption  a number the model needs and the app sets (the risk-free rate, the equity premium, terminal growth)
  rule        a threshold of the app's own written rules (a 15% margin of safety, a quality of 60)

The report text takes every figure from here (Ledger.n), so each block carries the list of figures it uses ('refs'),
and the report ends with all of them in one table. A figure that cannot be worked out is shown as '—' and is still
listed with the reason, never guessed.
"""
from __future__ import annotations

from statistics import median

from insights.fundamentals.analysis import ERP, KE_FLOOR, RF, TERMINAL, _f, num, pct, rupees

APP_RULES = 'BharatSignal research rule (insights/fundamentals/analysis.py, written 16 Dec 2026, not back-tested)'
MODEL = 'BharatSignal valuation model (insights/fundamentals/analysis.py)'
CALC = 'Calculated by BharatSignal from the figures named'
DHAN = 'Dhan daily prices through BharatSignal (read-only), adjusted for splits and bonuses'

RULES = {
    'buy_margin': (15, 'Margin of safety for a BUY: fair value at least this % above the price', '%'),
    'buy_quality': (60, 'Quality needed for a BUY (out of 100)', 'points'),
    'sell_margin': (20, 'SELL when the fair value is at least this % below the price', '%'),
    'sell_quality': (40, 'SELL when quality is under this and there is no upside', 'points'),
    'margin_warning': (3, 'A fall in operating margin of this many points is a warning', 'points'),
    'holding_warning': (2, 'A fall in a holder group of this many points in a year is a warning', 'points'),
    'rerun_move': (10, 'Re-run the report when the price moves this %', '%'),
    'overvalued': (20, 'Over-valued above the fair value by this %', '%'),
    'growth_cap_low': (0, 'First-stage growth is held at or above this %', '%'),
    'growth_cap_high': (25, 'First-stage growth is held at or below this %', '%'),
    'scenario_step': (3, 'Bull and bear growth move by a third of the base growth, at least this many points', 'points'),
    'bull_rate': (0.5, 'Bull case: discount rate and cost of equity lower by', 'points'),
    'bear_rate': (1, 'Bear case: discount rate and cost of equity higher by', 'points'),
    'roe_step': (2, 'Banks: return on equity higher (bull) or lower (bear) by', 'points'),
    'peer_pe_bull': (75, 'Bull case: peers\' P/E at this percentile', 'percentile'),
    'peer_pe_bear': (25, 'Bear case: peers\' P/E at this percentile', 'percentile'),
    'conviction_high': (70, 'HIGH conviction from this score', 'points'),
    'conviction_medium': (45, 'MEDIUM conviction from this score (LOW below)', 'points'),
    'conviction_spread': (1.6, 'HIGH conviction also needs the valuation methods within this ratio of each other', 'times'),
}

# metric -> (label, unit, type, period kind, how it is worked out)
METRICS = {
    'sales': ('Sales (latest year)', '₹ crore', 'actual', 'year', 'Profit and loss statement'),
    'profit': ('Net profit (latest year)', '₹ crore', 'actual', 'year', 'Profit and loss statement'),
    'sales_ttm': ('Sales, last 12 months', '₹ crore', 'actual', 'ttm', 'Profit and loss statement (TTM column)'),
    'profit_ttm': ('Net profit, last 12 months', '₹ crore', 'actual', 'ttm', 'Profit and loss statement (TTM column)'),
    'eps_ttm': ('Earnings per share, last 12 months', '₹', 'actual', 'ttm', 'Profit and loss statement (TTM column, else the latest year)'),
    'opm': ('Operating margin (latest year)', '%', 'actual', 'year', 'Profit and loss statement (OPM %)'),
    'opm_avg5': ('Operating margin, 5-year average', '%', 'calculated', 'avg5', 'Average of the last 5 years\' OPM %'),
    'roe': ('Return on equity (latest year)', '%', 'calculated', 'year', 'Net profit ÷ average of opening and closing equity (equity capital + reserves)'),
    'roe_avg5': ('Return on equity, 5-year average', '%', 'calculated', 'avg5', 'Average of the last 5 years\' ROE'),
    'roce': ('Return on capital employed (latest year)', '%', 'actual', 'year', 'Ratios table (ROCE %)'),
    'roce_avg5': ('Return on capital employed, 5-year average', '%', 'calculated', 'avg5', 'Average of the last 5 years\' ROCE %'),
    'debt': ('Borrowings (latest year)', '₹ crore', 'actual', 'year', 'Balance sheet'),
    'equity': ('Equity (latest year)', '₹ crore', 'calculated', 'year', 'Equity capital + reserves, balance sheet'),
    'debt_equity': ('Debt to equity', 'times', 'calculated', 'year', 'Borrowings ÷ equity'),
    'interest_cover': ('Interest cover', 'times', 'calculated', 'year', '(Profit before tax + interest) ÷ interest'),
    'payout': ('Dividend payout (latest year)', '%', 'actual', 'year', 'Profit and loss statement (Dividend Payout %)'),
    'cash_conversion': ('Cash conversion, 5 years', 'times', 'calculated', 'sum5', 'Operating cash flow ÷ net profit, summed over 5 years'),
    'fcf_base': ('Free cash flow, 3-year average', '₹ crore', 'calculated', 'avg3', 'Average of the last 3 years\' free cash flow (cash flow statement)'),
    'piotroski': ('Piotroski score (8 signals)', 'of 8', 'calculated', 'year', 'Profitability, leverage and efficiency signals from the statements'),
    'sales_cagr3': ('Sales growth a year, 3 years', '%', 'calculated', 'cagr3', 'Compound annual growth of sales'),
    'sales_cagr5': ('Sales growth a year, 5 years', '%', 'calculated', 'cagr5', 'Compound annual growth of sales'),
    'profit_cagr3': ('Profit growth a year, 3 years', '%', 'calculated', 'cagr3', 'Compound annual growth of net profit'),
    'profit_cagr5': ('Profit growth a year, 5 years', '%', 'calculated', 'cagr5', 'Compound annual growth of net profit'),
    'eps_cagr5': ('EPS growth a year, 5 years', '%', 'calculated', 'cagr5', 'Compound annual growth of EPS'),
    'eps_cagr3': ('EPS growth a year, 3 years', '%', 'calculated', 'cagr3', 'Compound annual growth of EPS'),
    'opm_3y_ago': ('Operating margin 3 years earlier', '%', 'actual', 'year3ago', 'Profit and loss statement (OPM %)'),
    'debtor_days': ('Debtor days (latest year)', 'days', 'actual', 'year', 'Ratios table (Debtor Days)'),
    'debtor_days_3y_ago': ('Debtor days 3 years earlier', 'days', 'actual', 'year3ago', 'Ratios table (Debtor Days)'),
}

# valuation key -> (label, unit, type, how)
VALUATION = {
    'pe': ('Price to earnings', 'times', 'calculated', 'Price ÷ EPS of the last 12 months'),
    'pb': ('Price to book', 'times', 'calculated', 'Price ÷ book value a share (equity ÷ shares)'),
    'peg': ('PEG ratio', 'times', 'calculated', 'P/E ÷ 5-year EPS growth'),
    'peer_pe': ('Peers\' median P/E', 'times', 'calculated', 'Median P/E of the listed peers (0 to 150)'),
    'intrinsic': ('Fair value a share', '₹', 'estimated', 'Median of the valuation methods'),
    'upside': ('Fair value against the price', '%', 'estimated', 'Fair value ÷ price − 1'),
    'implied_growth': ('Growth the price assumes', '% a year', 'estimated', 'Reverse DCF: the free-cash-flow growth that makes the DCF value equal to the price'),
    'growth': ('First-stage growth used', '% a year', 'estimated', 'Average of 5-year sales and profit growth, held between 0 and 25% (or set by you)'),
    'terminal': ('Terminal growth used', '% a year', 'assumption', 'Set by the app (or by you)'),
    'cost_of_equity': ('Cost of equity', '%', 'estimated', f'CAPM: risk-free {RF}% + beta × equity premium {ERP}%, at least {KE_FLOOR}%'),
    'discount': ('Discount rate (WACC)', '%', 'estimated', 'Cost of equity and after-tax borrowing cost, weighted by market value and debt'),
    'shares_cr': ('Shares outstanding', 'crore', 'calculated', 'Market value ÷ price, as published'),
    'buy_below': ('Buy zone below', '₹', 'estimated', 'Fair value ÷ 1.15 (the 15% margin of safety)'),
    'beta_used': ('Beta used in the cost of equity', 'times', 'estimated', 'Measured beta held between 0.6 and 1.6 (1.0 when it could not be measured)'),
    'sell_above': ('Over-valued above', '₹', 'estimated', 'Fair value × 1.2'),
}

HOLDERS = {'promoters': 'Promoters', 'fii': 'Foreign institutions', 'dii': 'Domestic institutions', 'public': 'Public'}
RISK = {'close': ('Last close', '₹', 'actual'), 'high52': ('52-week high (close)', '₹', 'actual'),
        'low52': ('52-week low (close)', '₹', 'actual'), 'dma200': ('200-day average', '₹', 'calculated'),
        'beta': ('Beta against the NIFTY 50', 'times', 'calculated'), 'max_drawdown': ('Worst fall from a peak, 5 years', '%', 'calculated'),
        'volatility': ('Volatility, 1 year', '% a year', 'calculated'),
        'from_high52': ('Price against the 52-week high', '%', 'calculated'), 'from_low52': ('Price against the 52-week low', '%', 'calculated')}


def _fmt(v, fmt, digits):
    if fmt == 'pct':
        return pct(v, digits)
    if fmt == 'rupees':
        return rupees(v)
    if fmt == 'int':
        return '—' if not _f(v) else f'{int(round(v))}'
    if fmt == 'raw':
        return '—' if v is None else str(v)
    return num(v, digits)


class Ledger:
    """The figures of one report. n(key) gives a figure's text and notes it for the block being built; take() hands the
    block its list of figures. probe=True returns a marker instead of the value (the tests use it to prove that every
    number of the report text comes through here)."""

    def __init__(self, r, probe=False):
        self.r, self.probe = r, probe
        self.records, self.order, self.cur = {}, [], []
        src = r.get('source') or ''
        self.page = dict(url=src, retrieved=r.get('retrieved') or r.get('asof'),
                         basis='standalone' if src and 'consolidated' not in src else 'consolidated')
        self.years = (r.get('metrics') or {}).get('years') or []
        cols = r.get('columns') or {}
        self.qcols = [c for c in cols.get('quarters') or [] if c != 'TTM']
        self.shcols = cols.get('shareholding') or []
        self.dhan_day = (r.get('risk_stats') or {}).get('asof')
        self.built = str(r.get('built') or r.get('asof') or '')[:10]

    # ---------------------------------------------------------------------------------------------------- records
    def _page_source(self, what):
        return f"Company page ({self.page['basis']} statements): {what}"

    def _period(self, kind):
        y = self.years
        if kind == 'year':
            return f'year to {y[-1]}' if y else 'latest year'
        if kind == 'ttm':
            return f'12 months to {self.qcols[-1]}' if self.qcols else 'last 12 months'
        if kind.startswith('cagr'):
            k = int(kind[4:])
            return f'{y[-1-k]} to {y[-1]}' if len(y) > k else f'{k} years (not enough years published)'
        if kind == 'year3ago':
            return f'year to {y[-4]}' if len(y) >= 4 else '3 years earlier'
        if kind in ('avg5', 'sum5', 'avg3'):
            k = int(kind[-1])
            return f'{y[-k]} to {y[-1]}' if len(y) >= k else f'last {k} years'
        return ''

    def _make(self, key):
        r = self.r
        kind, _, name = key.partition(':')
        rec = dict(key=key, label=key, value=None, unit='', period='', source='', url=None, retrieved=None, type='calculated', basis='')
        if kind == 'top':
            rec.update(label={'Market Cap': 'Market value', 'Current Price': 'Price (published)', 'ROCE': 'ROCE (published)',
                              'ROE': 'ROE (published)', 'Dividend Yield': 'Dividend yield'}.get(name, name),
                       value=(r.get('top') or {}).get(name), unit={'Market Cap': '₹ crore', 'Current Price': '₹'}.get(name, '%'),
                       period=f"as published on {self.page['retrieved']}", source=self._page_source('top ratios'),
                       url=self.page['url'], retrieved=self.page['retrieved'], type='actual', basis='Published ratio')
        elif kind == 'm':
            label, unit, typ, per, how = METRICS.get(name, (name, '', 'calculated', 'year', ''))
            rec.update(label=label, value=(r.get('metrics') or {}).get(name), unit=unit, period=self._period(per), type=typ,
                       source=self._page_source(how) if typ == 'actual' else f'{CALC}: {how} (company page statements)',
                       url=self.page['url'], retrieved=self.page['retrieved'], basis=how)
        elif kind == 'v':
            label, unit, typ, how = VALUATION.get(name, (name, '', 'estimated', ''))
            val = r.get('valuation') or {}
            value = val.get(name)
            if name == 'beta_used':
                value = (val.get('capm') or {}).get('beta')
            if name in ('buy_below', 'sell_above') and _f(val.get('intrinsic')):
                value = round(val['intrinsic']/1.15 if name == 'buy_below' else val['intrinsic']*1.2, 2)
            rec.update(label=label, value=value, unit=unit, type=typ, basis=how,
                       period=f'as of {self.built}', source=MODEL if typ != 'calculated' else CALC, retrieved=self.built)
            if name in (r.get('assumptions') or {}):            # typed in by you for this report
                rec.update(type='assumption', source='Set by you for this report (Fundamental Analysis form)', basis='Your input')
        elif kind == 'sh':
            sh = r.get('shareholding') or {}
            holder = name.replace('_change4q', '')
            change = name.endswith('_change4q')
            per = (f'{self.shcols[-5]} to {self.shcols[-1]}' if len(self.shcols) >= 5 else 'four quarters') if change else (sh.get('quarter') or 'latest quarter')
            rec.update(label=(HOLDERS.get(holder, holder) + (' — change in a year' if change else ' holding')), value=sh.get(name),
                       unit='points' if change else '%', period=per, type='calculated' if change else 'actual',
                       source=self._page_source('shareholding pattern') if not change else f'{CALC}: latest quarter − the same quarter a year earlier (shareholding pattern)',
                       url=self.page['url'], retrieved=self.page['retrieved'], basis='Shareholding pattern')
        elif kind == 'rk':
            label, unit, typ = RISK.get(name, (name, '', 'calculated'))
            rs = r.get('risk_stats') or {}
            value = rs.get(name)
            if name in ('from_high52', 'from_low52'):
                ref = rs.get('high52' if name == 'from_high52' else 'low52')
                value = round(100*(rs['close']/ref-1), 1) if _f(rs.get('close')) and _f(ref) and ref > 0 else None
            per = {'high52': '52 weeks', 'low52': '52 weeks', 'dma200': '200 trading days', 'beta': '2 years of weekly returns',
                   'max_drawdown': '5 years', 'volatility': '1 year of daily returns', 'from_high52': '52 weeks',
                   'from_low52': '52 weeks'}.get(name, '')
            rec.update(label=label, value=value, unit=unit, type=typ,
                       period=(f'{per} to {self.dhan_day}' if per else f'close of {self.dhan_day}'), source=DHAN,
                       retrieved=self.built, basis='From the daily closes')
        elif kind == 'ret':
            y, who, what = name.split(':')
            row = (r.get('returns') or {}).get(int(y)) or (r.get('returns') or {}).get(y) or {}
            cell = row.get(who) or {}
            label = {'company': 'Share', 'industry': 'Industry (average of listed peers)', 'nifty': 'NIFTY 50'}[who]
            rec.update(label=f"{label} — {y}-year {'total return' if what == 'total' else 'return a year (CAGR)'}",
                       value=cell.get(what), unit='%', type='calculated',
                       period=f"{y} year{'s' if str(y) != '1' else ''} to {self.dhan_day or 'the last close'}",
                       source=DHAN + (f"; {cell.get('peers')} peers" if who == 'industry' and cell.get('peers') else ''),
                       retrieved=self.built, basis='Change in the adjusted daily close (dividends not added)')
        elif kind == 'peers':
            field = name.replace('med:', '')
            vals = [p[field] for p in r.get('peers') or [] if _f(p.get(field))]
            label = {'pe': 'Peers\' median P/E', 'roce': 'Peers\' median ROCE', 'sales_q_growth': 'Peers\' median quarterly sales growth (YoY)',
                     'profit_q_growth': 'Peers\' median quarterly profit growth (YoY)', 'dividend_yield': 'Peers\' median dividend yield'}.get(field, field)
            rec.update(label=label, value=round(median(vals), 2) if vals else None, unit='%' if field != 'pe' else 'times',
                       period='latest quarter as published in the peers table', type='calculated', url=self.page['url'],
                       source=f'{CALC}: median of {len(vals)} listed peers (company page, peers table)', retrieved=self.page['retrieved'])
        elif kind == 'r':
            spec = {
                'rank': ('Rank by market value among listed peers', 'rank', CALC + ': market values in the peers table'),
                'peer_count': ('Companies compared (with this one)', 'companies', 'Company page, peers table'),
                'peer_share': ('Share of the peer group\'s latest-quarter sales', '%', CALC + ': this company\'s quarterly sales ÷ the group\'s'),
                'quality': ('Quality score', 'of 100', APP_RULES + ': weighted returns on capital, growth, debt, cash conversion and Piotroski'),
                'expected_return': ('Model estimate of the next year\'s return', '%', MODEL + ': first-stage growth + dividend yield + a third of the gap to fair value'),
                'risk_count': ('Risk flags in the numbers', 'flags', APP_RULES),
                'strength_count': ('Strengths in the numbers', 'items', APP_RULES),
                'q_sales': ('Latest-quarter sales growth (YoY)', '%', CALC + ': latest quarter ÷ the same quarter a year earlier'),
                'q_profit': ('Latest-quarter profit growth (YoY)', '%', CALC + ': latest quarter ÷ the same quarter a year earlier'),
            }
            label, unit, source = spec.get(name, (name, '', CALC))
            value = {'rank': r.get('rank'), 'peer_count': len(r.get('peers') or []) + 1, 'peer_share': r.get('peer_share'),
                     'quality': r.get('quality'), 'expected_return': r.get('expected_return'), 'risk_count': len(r.get('risks') or []),
                     'strength_count': len(r.get('strengths') or []), 'q_sales': (r.get('quarter') or {}).get('sales'),
                     'q_profit': (r.get('quarter') or {}).get('profit')}.get(name)
            per = (f'{self.qcols[-5]} against {self.qcols[-1]}' if len(self.qcols) >= 5 else 'latest quarter') if name.startswith('q_') \
                else 'latest quarter' if name == 'peer_share' else f'as of {self.built}'
            typ = 'estimated' if name == 'expected_return' else 'calculated'
            rec.update(label=label, value=value, unit=unit, source=source, period=per, type=typ,
                       retrieved=self.page['retrieved'] if name != 'expected_return' else self.built,
                       url=self.page['url'] if name in ('rank', 'peer_count', 'peer_share', 'q_sales', 'q_profit') else None)
        elif kind == 'text':
            about = ' '.join(str(r.get('about') or '').split())
            rec.update(label='Company description (quoted)', value=(about[:90] + '…') if len(about) > 90 else (about or None), unit='',
                       period=f"as published on {self.page['retrieved']}", source=self._page_source('About section, quoted as written'),
                       url=self.page['url'], retrieved=self.page['retrieved'], type='actual', basis='Quoted, not checked by the app')
        elif kind == 'sc':
            sc = r.get('scenarios') or {}
            parts = name.split(':')
            word = {'bear': 'Bear case', 'base': 'Base case', 'bull': 'Bull case'}
            if parts[0] == 'weight':
                rec.update(label=f'{word[parts[1]]} weight', value=(sc.get('weights') or {}).get(parts[1]), unit='%', type='assumption',
                           source='Assumption set by BharatSignal (insights/fundamentals/analysis.py WEIGHTS): not a measured probability',
                           period='fixed until changed')
            elif parts[0] in ('weighted', 'weighted_upside'):
                rec.update(label='Probability-weighted fair value' if parts[0] == 'weighted' else 'Probability-weighted value against the price',
                           value=sc.get(parts[0]), unit='₹' if parts[0] == 'weighted' else '%', type='estimated',
                           source=MODEL + ': bear, base and bull fair values times their weights', period=f'as of {self.built}', retrieved=self.built)
            elif parts[0] == 'step':
                rec.update(label='Growth step between the cases', value=sc.get('step'), unit='points', type='estimated',
                           source=APP_RULES + ': a third of the base growth, at least 3 points', period=f'as of {self.built}', retrieved=self.built)
            else:
                case, field = parts
                labels = {'intrinsic': 'fair value a share', 'upside': 'fair value against the price', 'growth': 'first-stage growth',
                          'discount': 'discount rate'}
                rec.update(label=f'{word[case]} — {labels[field]}', value=((sc.get('cases') or {}).get(case) or {}).get(field),
                           unit={'intrinsic': '₹', 'upside': '%', 'growth': '% a year', 'discount': '%'}[field], type='estimated',
                           source=MODEL + (': the same methods as the base, with the case\'s inputs' if case != 'base' else ': the model as made'),
                           period=f'as of {self.built}', retrieved=self.built)
        elif kind == 'cv':
            cv = r.get('conviction') or {}
            rec.update(label='Conviction score' if name == 'score' else 'Conviction level', value=cv.get(name), unit='of 100' if name == 'score' else '',
                       type='calculated', source=APP_RULES.replace('16 Dec', '19 Dec') + ': methods agree, scenarios, quality, data, industry, price trend',
                       period=f'as of {self.built}', retrieved=self.built)
        elif kind == 'rule':
            value, label, unit = RULES[name]
            rec.update(label=label, value=value, unit=unit, source=APP_RULES, type='rule', period='fixed rule', retrieved=None)
        elif kind == 'a':
            value, label = {'rf': (RF, 'Risk-free rate (10-year G-sec, as set by the app)'), 'erp': (ERP, 'Equity risk premium for Indian shares'),
                            'terminal': (TERMINAL, 'Terminal growth (default)'), 'ke_floor': (KE_FLOOR, 'Lowest cost of equity used')}[name]
            rec.update(label=label, value=value, unit='%', source='Assumption set by BharatSignal (insights/fundamentals/analysis.py)',
                       type='assumption', period='fixed until changed')
        else:
            raise KeyError(f'Unknown figure {key}')
        return rec

    def put(self, key, **fields):
        """A figure known only at run time (a filed event and its date), with its own source."""
        rec = dict(key=key, label=key, value=None, unit='', period='', source='', url=None, retrieved=None, type='actual', basis='')
        rec.update(fields)
        if key not in self.records:
            self.order.append(key)
        self.records[key] = rec
        return rec

    def get(self, key):
        if key not in self.records:
            self.records[key] = self._make(key)
            self.order.append(key)
        return self.records[key]

    # ---------------------------------------------------------------------------------------------------- use
    def n(self, key, fmt='num', digits=1):
        rec = self.get(key)
        self.cur.append(key)
        if self.probe:
            return f'⟨{key}⟩'
        return _fmt(rec['value'], fmt, digits)

    def value(self, key):
        """The raw value, noted for the block (for wording such as 'stronger' that depends on it)."""
        self.cur.append(key)
        return self.get(key)['value']

    def take(self):
        refs = list(dict.fromkeys(self.cur))
        self.cur = []
        return refs

    def refer(self, *keys):
        """Notes figures used by text that was written elsewhere (the analysis module's rating, risks and monitoring)."""
        for k in keys:
            self.get(k)
        return list(dict.fromkeys(keys))

    def number(self, key):
        """1-based number of a figure in the closing table, as the report text refers to it."""
        return self.order.index(key) + 1

    def appendix(self):
        rows = []
        for i, key in enumerate(self.order, 1):
            rec = self.records[key]
            v = rec['value']
            shown = '—' if v is None else (num(v, 2) if isinstance(v, float) else str(v))
            rows.append([str(i), rec['label'], f"{shown} {rec['unit']}".strip(), rec['period'], rec['type'], rec['source'],
                         rec['retrieved'] or '—'])
        missing = [self.records[k]['label'] for k in self.order if self.records[k]['value'] is None]
        blocks = [{'p': 'Every figure in this report, with where it comes from. Actual: published by the company or traded on the '
                        'exchange. Calculated: worked out from actual figures. Estimated: the valuation model\'s output. '
                        'Assumption: a number the model needs that the app sets. Rule: a threshold of the app\'s written rules.',
                   'refs': []},
                  {'table': dict(head=['#', 'Figure', 'Value', 'Period', 'Type', 'Source', 'Retrieved'], rows=rows), 'refs': []}]
        if self.page['url']:
            blocks.append({'p': f"Company page: {self.page['url']} ({self.page['basis']} statements, read on {self.page['retrieved']}). "
                                f"Prices: Dhan daily candles to {self.dhan_day or '—'}.", 'refs': []})
        if missing:
            blocks.append({'p': 'Not available, shown as "—" (never estimated in their place): ' + '; '.join(missing) + '.', 'refs': []})
        return dict(title='Figures and Sources', blocks=blocks)

    def records_list(self):
        return [self.records[k] for k in self.order]
