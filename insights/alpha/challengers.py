"""Fold-local models, pattern agreement, calibration, and positive-net-R decisions."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from math import ceil, sqrt
from statistics import mean, stdev

import numpy as np

from insights.alpha import geometry_models as geometry
from insights.alpha.lab_data import NAMES, labels_as_of
from insights.alpha.probability_validation import _logit, _sigmoid, fit_platt
from insights.alpha.readiness import timestamp
from insights.alpha.research import Sample, uniqueness_weights

TRIALS = ('logistic','regime_filter','tree_7','tree_15','geometry_blend')
ROLLING = 'rolling_expanding_tree'
EXTRA = ('CNN agreement','Transformer agreement')
MIN_TRAIN, MIN_CAL, MIN_REF = 40,20,9
GAP = timedelta(days=1)


def tree_library():
    try:
        import lightgbm
        return lightgbm
    except (ImportError,OSError):
        return None


def linear(x,y,w):
    centre=x.mean(axis=0)
    scale=np.maximum(x.std(axis=0),1e-6)
    z=(x-centre)/scale
    beta=np.zeros(x.shape[1])
    bias=0.
    for _ in range(180):
        error=(geometry.sigmoid(z @ beta+bias)-y)*w
        beta -= .07*((z.T @ error)/w.sum()+.02*beta)
        bias -= .07*error.sum()/w.sum()
    return dict(centre=centre.tolist(),scale=scale.tolist(),beta=beta.tolist(),bias=float(bias))


def geometry_features(models,names,examples):
    if not examples:
        return np.empty((0,2))
    windows=np.stack([s.example.window for s in examples])
    cols=[]
    for model in models:
        predictions=geometry.predict(model,windows)
        scores=[]
        for row,s in zip(predictions,examples):
            chosen=[i for i,name in enumerate(names) if name in s.raw['patterns']]
            scores.append(float(row[chosen].mean()) if chosen else 0.)
        cols.append(scores)
    return np.column_stack(cols)


def splits(rows,dates,gap_days=1):
    """Last independent fit dates calibrate; still later dates set uncertainty.

    gap_days must exceed the longest label so no outcome crosses a boundary.
    """
    chosen=set(dates)
    groups=defaultdict(list)
    for s in rows:
        if s.day in chosen:
            groups[s.day].append(s)
    active=sorted(groups)
    if len(active)<MIN_REF+5:
        return None
    ref=active[-max(MIN_REF,len(active)//5):]
    before=lambda d,b: datetime.fromisoformat(d)+timedelta(days=gap_days)<datetime.fromisoformat(b)
    rest=[d for d in active if before(d,ref[0])]
    cal=[]
    for d in reversed(rest):
        cal.insert(0,d)
        ys=Counter(s.outcome['net_r']>0 for day in cal for s in groups[day] if s.outcome['status']=='RESOLVED')
        if sum(ys.values())>=MIN_CAL and min(ys[True],ys[False])>=5:
            break
    if not cal or sum(ys.values())<MIN_CAL or min(ys[True],ys[False])<5:
        return None
    train=[d for d in rest if before(d,cal[0])]
    batches=[[s for d in days for s in groups[d] if s.outcome['status']=='RESOLVED'] for days in (train,cal,ref)]
    counts=Counter(s.outcome['net_r']>0 for s in batches[0])
    if sum(counts.values())<MIN_TRAIN or min(counts[True],counts[False])<5 or not batches[-1]:
        return None
    return train,batches,groups,ref


def vector(model, rows, blend_features=None):
    x=np.asarray([s.features for s in rows])
    if model['kind']=='regime_filter':
        return x[:,model['columns']]
    if model['kind']=='geometry_blend':
        z=blend_features if blend_features is not None else geometry_features(model['geometry'],model['labels'],rows)
        return np.column_stack((x,z))
    return x


def raw_scores(model,x,explain=False):
    if model['kind'] in ('logistic','regime_filter'):
        fit=model['linear']
        contributions=(x-np.asarray(fit['centre']))/np.asarray(fit['scale'])*np.asarray(fit['beta'])
        return geometry.sigmoid(contributions.sum(axis=1)+fit['bias']),contributions if explain else None
    if model['kind']==ROLLING:
        scores=[raw_scores(dict(kind='tree_7',tree=t),x,explain) for t in model['trees']]
        return (scores[0][0]+scores[1][0])/2,(scores[0][1]+scores[1][1])/2 if explain else None
    lib=tree_library()
    if lib is None:
        raise ValueError('Install the Phase 3 model dependency to read this tree.')
    tree=lib.Booster(model_str=model['tree'])
    p=tree.predict(x,num_threads=1)
    contrib=tree.predict(x,pred_contrib=True,num_threads=1)[:,:-1] if explain else None
    if model['kind']=='geometry_blend':
        other,_=raw_scores(dict(kind='logistic',linear=model['linear']),x[:,:len(NAMES)])
        p=(p+other)/2
    return p,contrib


def calibrate(model, cal, reference, ref_days, groups):
    cp,_=raw_scores(model,vector(model,cal))
    slope,intercept=fit_platt(zip(cp,[s.outcome['net_r']>0 for s in cal]))
    model.update(slope=slope,intercept=intercept)
    # Block uncertainty by market date to avoid treating the same day's stocks as independent.
    refp,_=raw_scores(model,vector(model,reference))
    residuals=defaultdict(list)
    calibration=defaultdict(lambda:defaultdict(list))
    for p,s in zip(refp,reference):
        pred=_sigmoid(slope*_logit(p)+intercept)
        net=s.outcome['net_r']
        predicted=pred*model['win']+(1-pred)*model['loss']
        residuals[s.day].append(abs(net-predicted))
        calibration[min(4,int(pred*5))][s.day].append(net>0)
    maxima=[max(residuals[d]) if residuals[d] and all(s.outcome['status']=='RESOLVED' for s in groups[d]) else float('inf') for d in ref_days]
    radius=sorted(maxima)[ceil(.9*(len(maxima)+1))-1]
    model['radius']=float(radius) if np.isfinite(radius) else None
    model['bands']=[]
    for i in range(5):
        days=calibration[i]
        # Distribution-free Hoeffding band on bounded daily success rates (independent-day assumption).
        n=len(days)
        if n:
            rate=mean(mean(v) for v in days.values())
            width=sqrt(np.log(40)/(2*n))
            model['bands'].append([max(0.,rate-width),min(1.,rate+width)])
        else:
            model['bands'].append([0.,1.])


def regime_filter(base,rows,x,net,weights):
    """A sparse challenger. Fit-time stability and repeated losses propose features and exclusions."""
    middle=sorted({s.day for s in rows})[len({s.day for s in rows})//2]
    later=np.array([s.day>=middle for s in rows])
    strength=[]
    for mask in (~later,later):
        w=weights[mask]/weights[mask].sum()
        a=x[mask]-np.average(x[mask],axis=0,weights=w)
        b=net[mask]-np.average(net[mask],weights=w)
        denom=np.sqrt((w @ (a*a))*float(w @ (b*b)))
        strength.append(np.divide(w @ (a*b[:,None]),denom,out=np.zeros(x.shape[1]),where=denom>1e-10))
    ranks=np.where(strength[0]*strength[1]>0,np.minimum(abs(strength[0]),abs(strength[1])),0)
    cap=min(12,max(1,int(len(set(s.day for s in rows))**.5)))
    columns=sorted(i for i in sorted(range(len(ranks)),key=lambda j:(-ranks[j],j))[:cap] if ranks[i]>0)
    # An intercept-only fit is a valid challenger when no feature is stable.
    groups=defaultdict(lambda:defaultdict(list))
    for s,v in zip(rows,net):
        for pattern in s.raw['patterns']:
            groups[s.regime,pattern][s.day].append(float(v))
    suppressed=[]
    for (regime,pattern),by_day in sorted(groups.items()):
        halves=[[mean(v) for d,v in by_day.items() if (d>=middle)==second] for second in (False,True)]
        if all(len(h)>=5 and mean(h)<0 for h in halves):
            suppressed.append([regime,pattern])
    return dict(base,kind='regime_filter',columns=columns,features=[NAMES[i] for i in columns],
                linear=linear(x[:,columns],(net>0).astype(float),weights),suppressed=suppressed,
                split_date=middle,feature_cap=cap)


def fit_suite(rows,examples,dates, *, advanced=True,gap_days=1):
    split=splits(rows,dates,gap_days)
    if split is None:
        return {}
    train_days,(train,cal,ref),groups,ref_days=split
    weights=np.array(uniqueness_weights([Sample(s.example.known,timestamp(s.outcome['end'])) for s in train],
                                         max(timestamp(s.outcome['end']) for s in train),180.))
    net=np.array([s.outcome['net_r'] for s in train])
    y=(net>0).astype(float)
    x=np.array([s.features for s in train])
    base=dict(win=float(np.average(net[y==1],weights=weights[y==1])),loss=float(np.average(net[y==0],weights=weights[y==0])),
              train_days=train_days,train_labels=len(train),features=list(NAMES))
    friction=[s.outcome.get('entry_friction_r') for s in train]
    if all(v is not None for v in friction):
        base['embedded_friction_r']=float(np.average(friction,weights=weights))
    simple=linear(x,y,weights)
    models={'logistic':dict(base,kind='logistic',linear=simple)}
    lib=tree_library() if advanced else None
    if lib is not None:
        models['regime_filter']=regime_filter(base,train,x,net,weights)
        date_set=set(train_days)
        train_examples=[e for e in examples if e.day in date_set]
        asof=max(s.example.known for s in train)
        targets=[labels_as_of(e,asof) for e in train_examples]
        names=sorted(set().union(*targets)) if targets else []
        if len(train_examples)>2048:
            # Bound memory on multi-year histories. Preserve rare labelled examples first;
            # select within each frequency stratum with a predeclared seed.
            freq=Counter(p for group in targets for p in group)
            rng=np.random.default_rng(837)
            priorities=[(min((freq[n] for n in group),default=len(targets)+1),rng.random(),i)
                        for i,group in enumerate(targets)]
            positive=[i for _,_,i in sorted(priorities) if targets[i]][:1024]
            remaining=sorted(set(range(len(targets)))-set(positive))
            sampled=sorted(positive+list(rng.choice(remaining,2048-len(positive),replace=False)))
            train_examples=[train_examples[i] for i in sampled]
            targets=[targets[i] for i in sampled]
        for key,leaves in [('tree_7',7),('tree_15',15),('geometry_blend',7)]:
            model=dict(base,kind=key)
            xt=x
            if key=='geometry_blend':
                if not names:
                    continue
                yy=np.array([[name in t for name in names] for t in targets],float)
                xx=np.asarray([e.window for e in train_examples])
                nets=[geometry.fit(xx,yy,a) for a in ('cnn','transformer')]
                model.update(geometry=nets,labels=names,linear=simple,features=list(NAMES+EXTRA))
                xt=vector(model,train)
            data=lib.Dataset(xt,label=y,weight=weights)
            tree=lib.train(dict(objective='binary',verbosity=-1,learning_rate=.07,num_leaves=leaves,
                                min_data_in_leaf=6,seed=837,deterministic=True,force_col_wise=True,num_threads=1),data,num_boost_round=24)
            model['tree']=tree.model_to_string()
            models[key]=model
        # Fit the fixed rolling counterpart only when the windows genuinely differ.
        if len(train_days)>60:
            latest=set(train_days[-60:])
            mask=np.array([s.day in latest for s in train])
            if len(set(y[mask]))==2:
                recent=lib.train(dict(objective='binary',verbosity=-1,learning_rate=.07,num_leaves=7,min_data_in_leaf=6,
                                     seed=837,deterministic=True,force_col_wise=True,num_threads=1),
                                 lib.Dataset(x[mask],label=y[mask],weight=weights[mask]),num_boost_round=24)
                models[ROLLING]=dict(base,kind=ROLLING,trees=[models['tree_7']['tree'],recent.model_to_string()])
    for model in models.values():
        calibrate(model,cal,ref,ref_days,groups)
    return models


def score(model,signals,explain=False):
    if not signals:
        return []
    x=vector(model,signals)
    raw,contrib=raw_scores(model,x,explain)
    output=[]
    for i,(r,s) in enumerate(zip(raw,signals)):
        p=_sigmoid(model['slope']*_logit(r)+model['intercept'])
        lo,hi=model['bands'][min(4,int(p*5))]
        ev=p*model['win']+(1-p)*model['loss']
        conservative=min(lo,p)*model['win']+(1-min(lo,p))*model['loss']
        radius=model['radius']
        take=conservative>0 and radius is not None
        suppressed=[name for regime,name in model.get('suppressed',()) if regime==s.regime and name in s.raw['patterns']]
        if suppressed:
            take=False
        factors=[]
        if contrib is not None:
            factors=sorted(zip(model['features'],map(float,contrib[i])),key=lambda a:-abs(a[1]))[:3]
        output.append(dict(probability=p,probability_band=[lo,hi],expected_net_r=ev,score_r=conservative,
                           interval_r=[ev-radius,ev+radius] if radius is not None else None,take=take,
                           factors=factors,regime=s.regime,patterns=list(s.raw['patterns']),suppressed_patterns=suppressed))
    return output


def pattern_test(model,examples):
    """Agreement with first-seen rule geometry on later dates, including no-pattern bars."""
    import collections
    names=model['labels']
    truth=np.array([[n in e.patterns for n in names] for e in examples],bool)
    result={}
    for net in model['geometry']:
        counts=collections.Counter()
        by_name={}
        disputes=[]
        prob=geometry.predict(net,np.stack([e.window for e in examples]))
        for j,name in enumerate(names):
            estimated=prob[:,j]>=.5
            observed=truth[:,j]
            row=dict(support=int(observed.sum()),tp=int((estimated&observed).sum()),
                     fp=int((estimated&~observed).sum()),fn=int((~estimated&observed).sum()))
            counts.update(row)
            by_name[name]=row
            for i in np.where(estimated!=observed)[0][:3]:
                disputes.append(dict(isin=examples[i].isin,known=examples[i].known.isoformat(),pattern=name,
                                     rule=bool(observed[i]),model=float(prob[i,j])))
        result[net['architecture']]=dict(bars=len(examples),brier=float(((prob-truth)**2).mean()),
                                            counts=dict(counts),by_pattern=by_name,disagreements=disputes[:50])
    return result
