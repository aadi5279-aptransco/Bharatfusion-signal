"""European option prices on a forward (Black's formula): enough to turn an index level into an estimated premium."""
from math import erf, exp, isfinite, log, sqrt

RATE = .065


def normal(x):
    return .5*(1+erf(x/sqrt(2)))


def price(forward, strike, years, sigma, side, rate=RATE):
    """Premium of a CE or PE. `forward` is the price the market expects at expiry."""
    worth=max(0.,forward-strike if side=='CE' else strike-forward)
    if years<=0 or sigma<=0 or forward<=0 or strike<=0: return worth
    spread=sigma*sqrt(years);d1=log(forward/strike)/spread+spread/2;d2=d1-spread
    value=forward*normal(d1)-strike*normal(d2) if side=='CE' else strike*normal(-d2)-forward*normal(-d1)
    return exp(-rate*years)*value


def implied(premium, forward, strike, years, side, rate=RATE):
    """The yearly volatility at which the formula gives this premium, or None when no sensible one does."""
    if not (isfinite(premium) and premium>0 and years>0): return None
    low,high=.01,4.
    if not price(forward,strike,years,low,side,rate)<premium<price(forward,strike,years,high,side,rate): return None
    for _ in range(60):
        mid=(low+high)/2
        if price(forward,strike,years,mid,side,rate)<premium: low=mid
        else: high=mid
    return (low+high)/2


def delta(forward, strike, years, sigma, side, rate=RATE):
    if years<=0 or sigma<=0: return None
    spread=sigma*sqrt(years);d1=log(forward/strike)/spread+spread/2
    return exp(-rate*years)*(normal(d1) if side=='CE' else -normal(-d1))


def forward(call, put, strike, years, spot, rate=RATE):
    """What the call and the put of one strike together say about the price at expiry. Falls back to the spot price."""
    if call and put and years>0:
        value=strike+(call-put)*exp(rate*years)
        if abs(value/spot-1)<.03: return value
    return spot
