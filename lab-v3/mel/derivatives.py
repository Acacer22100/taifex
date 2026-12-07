from __future__ import annotations
from math import exp,log,sqrt,erf,pi,isfinite
import numpy as np

def cdf(x):return .5*(1+erf(x/sqrt(2)))
def pdf(x):return exp(-x*x/2)/sqrt(2*pi)

def option_price(spot,strike,t,r,sigma,kind='C',q=0.,model='BS'):
    if kind not in ['C','P'] or model not in ['BS','Black76']:raise ValueError('unsupported option/model')
    if not all(isfinite(v) for v in [spot,strike,t,r,sigma,q]) or spot<=0 or strike<=0 or t<0 or sigma<0:raise ValueError('invalid inputs')
    sign=1 if kind=='C' else -1
    if t==0:return max(sign*(spot-strike),0.)
    f=spot*exp((r-q)*t) if model=='BS' else spot;discount=exp(-r*t)
    if sigma==0:return discount*max(sign*(f-strike),0.)
    d1=(log(f/strike)+.5*sigma*sigma*t)/(sigma*sqrt(t));d2=d1-sigma*sqrt(t)
    return discount*sign*(f*cdf(sign*d1)-strike*cdf(sign*d2))

def greeks(spot,strike,t,r,sigma,kind='C',q=0.,model='BS'):
    if t<=0 or sigma<=0:raise ValueError('Greeks undefined at expiry/zero volatility')
    p=option_price(spot,strike,t,r,sigma,kind,q,model);f=spot*exp((r-q)*t) if model=='BS' else spot
    d1=(log(f/strike)+.5*sigma*sigma*t)/(sigma*sqrt(t));sgn=1 if kind=='C' else -1
    carry=exp(-q*t) if model=='BS' else exp(-r*t)
    delta=carry*sgn*cdf(sgn*d1);gamma=carry*pdf(d1)/(spot*sigma*sqrt(t));vega=spot*carry*pdf(d1)*sqrt(t)*.01
    dt=min(1e-5,t/2);dr=1e-5
    theta=-(option_price(spot,strike,t+dt,r,sigma,kind,q,model)-option_price(spot,strike,t-dt,r,sigma,kind,q,model))/(2*dt*365)
    rho=(option_price(spot,strike,t,r+dr,sigma,kind,q,model)-option_price(spot,strike,t,r-dr,sigma,kind,q,model))/(2*dr)*.01
    return {'price':p,'delta':delta,'gamma':gamma,'vega_per_1pct':vega,'theta_per_calendar_day':theta,'rho_per_1pct':rho,'model':model}

def implied_vol(price,spot,strike,t,r,kind='C',q=0.,model='BS'):
    if t<=0:return None
    lo=option_price(spot,strike,t,r,0.,kind,q,model)
    hi=exp(-r*t)*(spot*exp((r-q)*t) if model=='BS' else spot) if kind=='C' else strike*exp(-r*t)
    if not isfinite(price) or price<lo-1e-8 or price>=hi or price<=0:return None
    a,b=1e-8,5.
    if option_price(spot,strike,t,r,b,kind,q,model)<price:return None
    for _ in range(90):
        mid=(a+b)/2
        if option_price(spot,strike,t,r,mid,kind,q,model)>price:b=mid
        else:a=mid
    return (a+b)/2

def payoff(prices,legs,multiplier,fee=0.,tax_rate=0.,slippage=0.):
    if multiplier<=0 or min(fee,tax_rate,slippage)<0:raise ValueError('invalid costs')
    s=np.asarray(prices,dtype=float)
    if np.any(s<0):raise ValueError('negative underlying')
    out=np.zeros_like(s);cost=0.
    expiries={l.get('expiry') for l in legs}
    if len(expiries)>1:raise ValueError('calendar spread needs mark-to-market future IV model')
    for l in legs:
        if l['kind'] not in ['C','P'] or l['strike']<=0 or l['premium']<0 or int(l['quantity'])!=l['quantity']:raise ValueError('invalid leg')
        qty=l['quantity'];intrinsic=np.maximum(s-l['strike'],0) if l['kind']=='C' else np.maximum(l['strike']-s,0)
        cost+=abs(qty)*(fee+l['premium']*multiplier*tax_rate+slippage*multiplier)
        out+=qty*(intrinsic-l['premium'])*multiplier
    return out-cost

def payoff_summary(legs,multiplier,fee=0.,tax_rate=0.,slippage=0.,samples=None):
    if not legs:raise ValueError('at least one leg required')
    strikes=sorted({float(l['strike']) for l in legs});knots=[0.]+strikes
    vals=payoff(knots,legs,multiplier,fee,tax_rate,slippage)
    slope=sum(l['quantity']*multiplier for l in legs if l['kind']=='C')
    roots=[]
    for x0,x1,y0,y1 in zip(knots[:-1],knots[1:],vals[:-1],vals[1:]):
        if y0==0:roots.append(x0)
        if y0*y1<0:roots.append(float(x0-y0*(x1-x0)/(y1-y0)))
    if vals[-1]==0:roots.append(knots[-1])
    if slope and -vals[-1]/slope>0:roots.append(float(knots[-1]-vals[-1]/slope))
    out={'breakevens':sorted(set(roots)),'max_profit':None if slope>0 else float(max(vals)),
      'max_loss':None if slope<0 else float(max(0,-min(vals))),'unbounded_profit':slope>0,'unbounded_loss':slope<0,
      'expected_pnl':None,'profit_probability':None,'margin':None,'classification':'theoretical user-input scenario; not executable quotes'}
    if samples is not None:
        pnl=payoff(samples,legs,multiplier,fee,tax_rate,slippage);q=np.quantile(pnl,.05);tail=pnl[pnl<=q]
        out.update(expected_pnl=float(pnl.mean()),profit_probability=float(np.mean(pnl>0)),loss_probability=float(np.mean(pnl<0)),var95_loss=float(-q),es95_loss=float(-tail.mean()))
    return out

def dividend_impact(index_level,events,weights,prices):
    known=0.;missing=[]
    for event in events:
        code=event['code'];cash=event.get('cash')
        if event.get('type')!='cash':continue
        if cash is None or code not in weights or code not in prices or prices[code]<=0:missing.append(code);continue
        known+=index_level*weights[code]*cash/prices[code]
    return {'known_component_points':known,'complete':not missing,'missing':missing,'total_points':known if not missing else None,'unannounced_dividends':None}

def return_to_price_path(total_return_path,dividend_points):
    # Explicit daily dividend timing; not terminal subtraction of cumulative dividend.
    if len(total_return_path)!=len(dividend_points):raise ValueError('daily alignment required')
    out=[float(total_return_path[0])]
    for i in range(1,len(total_return_path)):
        if dividend_points[i] is None:raise ValueError('unknown dividends cannot be zero')
        out.append(out[-1]*total_return_path[i]/total_return_path[i-1]-dividend_points[i])
    return out

def official_settlement(rows,product,contract,target):
    from .core import day,num
    matching=[r for r in rows if r.get('Contract')==product and r.get('ContractDeliveryMonth')==contract and day(r.get('TheFinalSettlementDay'))==target]
    if not matching:return None
    return num(matching[-1].get('TheFinalSettlementPrice'))
