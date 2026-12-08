"""Bid/ask-constrained single-expiry call curves. Q tails remain unknown."""
from __future__ import annotations
import numpy as np
from scipy.optimize import linprog

def feasible_call_curve(strikes,bids,asks,forward,discount=1.):
    k=np.asarray(strikes,float);bid=np.asarray(bids,float);ask=np.asarray(asks,float);n=len(k)
    if n<3:return {'status':'insufficient_strikes','fitted_calls':None}
    if any(x.shape!=(n,) for x in [bid,ask]) or not np.all(np.isfinite(k+bid+ask)) or np.any(np.diff(k)<=0) or np.any(bid<0) or np.any(ask<bid) or forward<=0 or discount<=0:raise ValueError('ordered strikes and valid bid/ask required')
    # Variables C[0:n], absolute deviations u[0:n]; slopes in [-discount,0], convex.
    matrix=[];rhs=[];mid=(bid+ask)/2
    for i in range(n):
        for sign in [-1,1]:
            a=np.zeros(2*n);a[i]=sign;a[n+i]=-1;matrix.append(a);rhs.append(sign*mid[i])
    for i in range(n-1):
        a=np.zeros(2*n);a[i+1]=1;a[i]=-1;matrix.append(a);rhs.append(0.)
        matrix.append(-a);rhs.append(discount*(k[i+1]-k[i]))
    for i in range(n-2):
        a=np.zeros(2*n);a[i]=-1/(k[i+1]-k[i]);a[i+1]=1/(k[i+1]-k[i])+1/(k[i+2]-k[i+1]);a[i+2]=-1/(k[i+2]-k[i+1]);matrix.append(a);rhs.append(0.)
    bounds=[(max(float(bid[i]),discount*max(forward-k[i],0)),min(float(ask[i]),discount*forward)) for i in range(n)]
    base={'full_distribution':False,'real_world_probability':False,'tail_mass_normalized':False,'executable':False}
    if any(a>b for a,b in bounds):return dict(base,status='infeasible_within_daily_bid_ask',fitted_calls=None,reason='price_bounds')
    result=linprog(np.r_[np.zeros(n),np.ones(n)],A_ub=np.asarray(matrix),b_ub=np.asarray(rhs),bounds=bounds+[(0,None)]*n,method='highs')
    if not result.success:return dict(base,status='infeasible_within_daily_bid_ask',fitted_calls=None,reason=result.message)
    calls=result.x[:n];slopes=np.diff(calls)/np.diff(k);mass=np.diff(slopes)/discount
    return dict(base,status='feasible_within_daily_bid_ask',strikes=k.tolist(),fitted_calls=calls.tolist(),
      interior_masses=[{'strike':float(k[i+1]),'probability_mass':float(mass[i])} for i in range(len(mass))],
      interior_mass_sum=float(mass.sum()),right_survival_between_strikes=(-slopes/discount).tolist(),
      method='L1 midpoint projection subject to bid/ask, bounds, vertical and butterfly constraints; r=0 forward scenario')

def run(options):
    groups={};skews=[]
    for r in options.get('chain',[]):
        if r.get('quote_valid_for_research') and r.get('kind')=='C' and r.get('forward_scenario') and r.get('expiry'):
            groups.setdefault((r['date'],r['contract'],r['session']),[]).append(r)
    curves=[]
    for key,rows in sorted(groups.items()):
        rows=sorted({r['strike']:r for r in rows}.values(),key=lambda r:r['strike'])
        if len(rows)<5:continue
        f=rows[0]['forward_scenario'];curve=feasible_call_curve([r['strike'] for r in rows],[r['bid'] for r in rows],[r['ask'] for r in rows],f)
        curve.update(date=key[0],contract=key[1],session=key[2],expiry=rows[0]['expiry'],forward_scenario=f,quote_timestamp=None)
        curves.append(curve)
        ivs=[r for r in rows if r.get('iv') is not None]
        if ivs:
            atm=min(ivs,key=lambda r:abs(r['strike']/f-1))
            from datetime import date
            t=(date.fromisoformat(atm['expiry'])-date.fromisoformat(atm['date'])).days/365
            skews.append({'date':key[0],'contract':key[1],'session':key[2],'expiry':atm['expiry'],'atm_strike':atm['strike'],'atm_iv':atm['iv'],
              'atm_total_variance':atm['iv']**2*t,'observed_iv_nodes':[{'strike':r['strike'],'iv':r['iv']} for r in ivs],
              'interpolated_market_quotes':False,'calendar_arbitrage_certified':False})
    return {'curves':curves,'smiles_and_term_structure':skews,'full_Q_distribution_available':False,'P_distribution_available':False,
      'notes':['daily snapshots are not synchronous executable quotes','single-expiry feasibility does not certify a full arbitrage-free surface','unknown tails are not normalized or extrapolated','Q is not a real-world probability']}
