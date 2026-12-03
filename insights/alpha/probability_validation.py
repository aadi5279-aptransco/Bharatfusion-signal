"""Chronological probability calibration and date-block uncertainty for verified cash replays."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from math import exp, isfinite, log, log1p
from statistics import mean

from insights.alpha.baselines import Event, fit_logistic
from insights.alpha.benchmark_strategies import EMBARGO, MIN_CLASS, MIN_FIT, UNKNOWN, features
from insights.alpha.readiness import timestamp

VERSION = 'equity-probability-check-v1'
MIN_CALIBRATION = 20
REFERENCE_DATES = 9
COVERAGE_TENTHS = 9
BIN_COUNT = 5
RIDGE = .01
STAGES = ('model','calibration','reference','test')


def settings():
    return dict(model_min=MIN_FIT, calibration_min=MIN_CALIBRATION, min_per_class=MIN_CLASS,
                reference_dates=REFERENCE_DATES, target_coverage=COVERAGE_TENTHS/10,
                embargo_hours=EMBARGO.total_seconds()/3600, bins=BIN_COUNT, platt_slope_penalty=RIDGE)


@dataclass(frozen=True)
class Attempt:
    isin: str
    ticker: str
    direction: str
    known: datetime
    features: tuple
    status: str
    end: datetime | None
    net_r: float | None

    def event(self):
        return Event(self.isin+'|'+self.known.isoformat(),self.known,self.known,self.end,self.features,self.net_r)


@dataclass(frozen=True)
class TradingDay:
    date: str
    opening: datetime
    close: datetime
    attempts: tuple[Attempt,...]


def observations(by_day, tickers):
    days = []
    for day,sessions in sorted(by_day.items()):
        attempts = []
        for isin, session in sessions:
            positions = {b.closed_at.isoformat():i for i,b in enumerate(session.bars)}
            seen = set()
            for row in session.replay['outcomes']:
                status = row['status']
                if status != 'RESOLVED' and status not in UNKNOWN:
                    continue
                clock = row.get('known_at')
                if clock not in positions or clock in seen or row.get('direction') not in ('BUY','SELL'):
                    raise ValueError('Replay decision time, direction or identity needs review for '+day+'.')
                seen.add(clock)
                i = positions[clock]
                known = session.bars[i].closed_at
                vector = features(session.bars[:i+1],row)
                end, net = None, None
                if status == 'RESOLVED':
                    end, net = timestamp(row['end']),row['net_r']
                    if not known < end <= session.bars[-1].closed_at or not isfinite(net):
                        raise ValueError('Replay label crosses the verified session or has invalid net R.')
                attempts.append(Attempt(isin,tickers[isin],row['direction'],known,vector,status,end,net))
        days.append(TradingDay(day,min(s.bars[0].time for _,s in sessions),max(s.bars[-1].closed_at for _,s in sessions),
                               tuple(sorted(attempts,key=lambda a:(a.known,a.isin)))))
    return days


def partition(days):
    groups = {stage:[] for stage in STAGES}
    counts = {s:dict(dates=[],resolved=0,profitable=0,nonprofitable=0,unresolved=0,active_dates=0,
                     first_open=None,last_close=None) for s in STAGES}
    skipped = []
    stage_index, boundary, previous = 0, None, None
    for day in days:
        if (day.opening.date().isoformat()!=day.date or day.close.date().isoformat()!=day.date or day.opening>=day.close
                or previous is not None and previous>=day.opening):
            raise ValueError('Probability validation requires distinct chronological trading sessions.')
        previous = day.close
        stage = STAGES[stage_index]
        if boundary is not None and day.opening-EMBARGO <= boundary:
            skipped.append(day.date)
            continue
        groups[stage].append(day)
        c = counts[stage]
        c['dates'].append(day.date)
        c['first_open'] = c['first_open'] or day.opening.isoformat()
        c['last_close'] = day.close.isoformat()
        c['active_dates'] += bool(day.attempts)
        for a in day.attempts:
            if not day.opening <= a.known <= day.close or (a.net_r is not None and
                    (a.end is None or not a.known < a.end <= day.close)):
                raise ValueError('Trade evidence crosses its assigned probability stage.')
            if a.net_r is None:
                c['unresolved'] += 1
            else:
                c['resolved'] += 1
                c['profitable' if a.net_r>0 else 'nonprofitable'] += 1
        complete = (stage in ('model','calibration') and c['resolved'] >= (MIN_FIT if stage=='model' else MIN_CALIBRATION)
                    and min(c['profitable'],c['nonprofitable']) >= MIN_CLASS)
        if complete or (stage=='reference' and c['active_dates'] >= REFERENCE_DATES):
            stage_index += 1
            boundary = day.close
    return groups,counts,skipped,STAGES[stage_index]


def _logit(prob):
    p = max(1e-12,min(1-1e-12,prob))
    return log(p)-log1p(-p)


def _sigmoid(x):
    v = exp(-abs(x))
    return 1/(1+v) if x >= 0 else v/(1+v)


def fit_platt(pairs):
    """Fit a two-parameter sigmoid on log odds, with a fixed slope penalty toward identity."""
    inputs = [(_logit(p),int(y)) for p,y in pairs]
    positive = sum(y for _,y in inputs)
    n = len(inputs)
    if not 0 < positive < n:
        raise ValueError('Both calibration classes are required.')
    def loss(slope,intercept):
        total = 0.
        for score,y in inputs:
            z = slope*score+intercept
            total += max(z,0)-y*z+log1p(exp(-abs(z)))
        return total/n + .5*RIDGE*(slope-1)**2
    slope,intercept = 1.,0.
    for _ in range(60):
        ga,gb,haa,hab,hbb = n*RIDGE*(slope-1),0.,n*RIDGE,0.,0.
        for score,y in inputs:
            p = _sigmoid(slope*score+intercept)
            delta, weight = p-y,p*(1-p)
            ga += delta*score
            gb += delta
            haa += weight*score*score
            hab += weight*score
            hbb += weight
        det = haa*hbb-hab*hab
        if det <= 0 or max(abs(ga),abs(gb))/n < 1e-9:
            break
        da,db = (hbb*ga-hab*gb)/det,(haa*gb-hab*ga)/det
        previous = loss(slope,intercept)
        step = 1.
        while step > 1e-9 and loss(slope-step*da,intercept-step*db)>previous:
            step *= .5
        if step <= 1e-9:
            break
        slope,intercept = slope-step*da,intercept-step*db
    return slope,intercept


def conformal_limits(reference, estimate):
    """Worst score per active date. An unverifiable trade allows either class and unbounded R."""
    scores = []
    for day in reference:
        if not day.attempts:
            continue
        if any(a.net_r is None for a in day.attempts):
            scores.append(dict(date=day.date,class_score=1.,absolute_error_r=None))
            continue
        class_scores, residuals = [],[]
        for a in day.attempts:
            _,p,expected = estimate(a.features)
            class_scores.append(1-p if a.net_r>0 else p)
            residuals.append(abs(a.net_r-expected))
        scores.append(dict(date=day.date,class_score=max(class_scores),absolute_error_r=max(residuals)))
    return ranked_limits(scores)


def ranked_limits(scores):
    n = len(scores)
    # ceil((n+1)*0.90) as an exact one-based rank.
    rank = ((n+1)*COVERAGE_TENTHS+9)//10
    if n < REFERENCE_DATES or rank > n:
        raise ValueError('More distinct reference dates are required.')
    radius = sorted(float('inf') if r['absolute_error_r'] is None else r['absolute_error_r'] for r in scores)[rank-1]
    return dict(dates=n,rank=rank,class_cutoff=sorted(r['class_score'] for r in scores)[rank-1],
                net_r_radius=radius if isfinite(radius) else None, daily_scores=scores)


def score_attempt(day, a, estimate, bounds):
    raw,p,expected = estimate(a.features)
    labels = []
    if p <= bounds['class_cutoff']:
        labels.append('NONPROFITABLE')
    if 1-p <= bounds['class_cutoff']:
        labels.append('PROFITABLE')
    radius = bounds['net_r_radius']
    return dict(date=day,isin=a.isin,ticker=a.ticker,direction=a.direction,known_at=a.known.isoformat(),status=a.status,
                end=a.end.isoformat() if a.end else None, observed_net_r=a.net_r, raw_probability=raw, probability=p,
                outcome_set=labels, expected_net_r=expected, low_r=expected-radius if radius is not None else None,
                high_r=expected+radius if radius is not None else None)


def evaluate(predictions, base_rate):
    known = [r for r in predictions if r['observed_net_r'] is not None]
    if not known:
        return None
    errors = {k:dict(brier=0.,log_loss=0.) for k in ('raw','calibrated','base_rate')}
    bins = [dict(count=0,predicted=0.,profitable=0) for _ in range(BIN_COUNT)]
    days = {}
    covered_class = covered_return = 0
    singletons = 0
    for r in known:
        y = int(r['observed_net_r']>0)
        prob = r['probability']
        for key,p in (('raw',r['raw_probability']),('calibrated',prob),('base_rate',base_rate)):
            errors[key]['brier'] += (p-y)**2
            errors[key]['log_loss'] -= log(max(1e-15,p if y else 1-p))
        group = bins[min(BIN_COUNT-1,int(prob*BIN_COUNT))]
        group['count'] += 1
        group['predicted'] += prob
        group['profitable'] += y
        actual = 'PROFITABLE' if y else 'NONPROFITABLE'
        hit = actual in r['outcome_set']
        inside = r['low_r'] is None or r['low_r'] <= r['observed_net_r'] <= r['high_r']
        covered_class += hit
        covered_return += inside
        singletons += len(r['outcome_set'])==1
        flags = days.setdefault(r['date'],[True,True])
        flags[0] &= hit
        flags[1] &= inside
    unresolved_days = {r['date'] for r in predictions if r['observed_net_r'] is None}
    complete = [f for d,f in days.items() if d not in unresolved_days]
    n = len(known)
    for values in errors.values():
        for metric in values:
            values[metric] /= n
    reliability = []
    for i,b in enumerate(bins):
        size = b['count']
        reliability.append(dict(low=i/BIN_COUNT,high=(i+1)/BIN_COUNT,count=size,
            mean_probability=b['predicted']/size if size else None, observed_rate=b['profitable']/size if size else None))
    return dict(resolved=n,unresolved=len(predictions)-n,errors=errors,reliability=reliability,
                calibration_error=sum(abs(b['predicted']-b['profitable']) for b in bins)/n,
                class_coverage=covered_class/n,return_coverage=covered_return/n,singleton_rate=singletons/n,
                complete_dates=len(complete), class_date_coverage=mean(f[0] for f in complete) if complete else None,
                return_date_coverage=mean(f[1] for f in complete) if complete else None)


def diagnose(days, progress=lambda stage:None):
    groups,counts,skipped,stage = partition(days)
    report = dict(version=VERSION,settings=settings(),stages=counts,embargo_dates=skipped,status='NEED_'+stage.upper(),
                  parameters=None,limits=None,predictions=[],metrics=None)
    if stage in ('model','calibration'):
        return report
    progress('Calibrating historical probabilities on separate dates')
    train = [a.event() for d in groups['model'] for a in d.attempts if a.net_r is not None]
    predictor = fit_logistic(train)
    slope,intercept = fit_platt([(predictor(a.features),a.net_r>0) for d in groups['calibration']
                                for a in d.attempts if a.net_r is not None])
    wins = [e.net_r for e in train if e.net_r>0]
    losses = [e.net_r for e in train if e.net_r<=0]
    win,loss,base_rate = mean(wins),mean(losses),len(wins)/len(train)
    report['parameters'] = dict(slope=slope,intercept=intercept,base_rate=base_rate,mean_win_r=win,mean_nonpositive_r=loss)
    if stage=='reference':
        return report
    def estimate(vector):
        raw = predictor(vector)
        p = _sigmoid(slope*_logit(raw)+intercept)
        return raw,p,p*win+(1-p)*loss
    limits = conformal_limits(groups['reference'],estimate)
    progress('Scoring later historical trades with frozen parameters')
    predictions = [score_attempt(d.date,a,estimate,limits) for d in groups['test'] for a in d.attempts]
    metrics = evaluate(predictions,base_rate)
    report.update(limits=limits,predictions=predictions,metrics=metrics,status='EVALUATED' if metrics else 'NEED_TEST')
    return report
