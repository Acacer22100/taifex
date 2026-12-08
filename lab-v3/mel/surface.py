"""Bid/ask-constrained single-expiry call curves. Q tails remain unknown."""
from __future__ import annotations
import numpy as np
from scipy.optimize import linprog,least_squares

def svi_values(k,parameters):
    a,b,rho,m,sigma=parameters;k=np.asarray(k,float);z=k-m;root=np.sqrt(z*z+sigma*sigma)
    w=a+b*(rho*z+root);dw=b*(rho+z/root);ddw=b*sigma*sigma/root**3
    g=(1-k*dw/(2*w))**2-dw*dw/4*(1/w+.25)+ddw/2
    return w,g

def fit_svi(log_moneyness,total_variance):
    k=np.asarray(log_moneyness,float);w=np.asarray(total_variance,float)
    if len(k)<8 or len(k)!=len(w) or len(np.unique(k))<8:return {'status':'insufficient_svi_nodes','model_quotes_are_market_quotes':False}
    if np.any(~np.isfinite(k+w)) or np.any(w<=0):raise ValueError('positive total variance required')
    start=[max(1e-7,float(w.min())*.5),.05,-.1,0.,.1]
    fit=least_squares(lambda p:svi_values(k,p)[0]-w,start,bounds=([1e-10,1e-8,-.999,-1.,1e-4],[5.,2.,.999,1.,2.]),max_nfev=600)
    # A finite grid and wing-slope checks are diagnostics, not a global proof.
    grid=np.linspace(min(-1.,float(k.min())),max(1.,float(k.max())),501);model,g=svi_values(grid,fit.x)
    a,b,rho,m,sigma=fit.x;valid=bool(fit.success and np.min(g)>=-1e-8 and b*(1+rho)<2 and b*(1-rho)<2)
    return {'status':'finite_grid_checks_passed' if valid else 'rejected_svi_diagnostics','parameters':list(map(float,fit.x)),
      'rmse_total_variance':float(np.sqrt(np.mean((svi_values(k,fit.x)[0]-w)**2))),'minimum_density_condition_g':float(g.min()),
      'model_quotes_are_market_quotes':False,'global_arbitrage_free_certified':False,'tails_accepted_as_truth':False,
      'reference':'https://arxiv.org/abs/1204.0646','method':'raw SVI; positive bounds; Durrleman finite-grid and Lee wing-slope diagnostics'}

def calendar_diagnostics(slices):
    out=[]
    for group in {(s['date'],s['session']) for s in slices}:
        selected=sorted([s for s in slices if (s['date'],s['session'])==group],key=lambda s:s['expiry'])
        for near,far in zip(selected,selected[1:]):
            if near['expiry']==far['expiry']:continue
            nk=np.array([r['log_moneyness'] for r in near['observed_iv_nodes']]);nw=np.array([r['total_variance'] for r in near['observed_iv_nodes']])
            fk=np.array([r['log_moneyness'] for r in far['observed_iv_nodes']]);fw=np.array([r['total_variance'] for r in far['observed_iv_nodes']])
            low=max(nk.min(),fk.min());high=min(nk.max(),fk.max())
            if low>=high:continue
            grid=np.linspace(low,high,21);diff=np.interp(grid,fk,fw)-np.interp(grid,nk,nw)
            out.append({'date':group[0],'session':group[1],'near':near['contract'],'far':far['contract'],'grid_nodes':21,
              'decreasing_total_variance_nodes':int(np.sum(diff< -1e-8)),'status':'rejected_calendar_diagnostic' if np.any(diff< -1e-8) else 'finite_grid_diagnostic_passed',
              'model_interpolation':True,'market_quote_interpolation':False,'global_arbitrage_free_certified':False,
              'assumptions':'same log-moneyness; r=0 forward scenario; proportional-dividend framework; actual discrete dividends and non-synchronous quotes not certified'})
    return out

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
            t=(date.fromisoformat(atm['expiry'])-date.fromisoformat(atm['date'])).days/365-15/(24*60*365)
            if t<=0:continue
            nodes=[{'strike':r['strike'],'iv':r['iv'],'log_moneyness':float(np.log(r['strike']/f)),'total_variance':r['iv']**2*t} for r in ivs]
            svi=fit_svi([r['log_moneyness'] for r in nodes],[r['total_variance'] for r in nodes])
            if 'parameters' in svi:
                from .derivatives import option_price
                w=svi_values(np.array([r['log_moneyness'] for r in nodes]),svi['parameters'])[0]
                fitted=[option_price(f,r['strike'],t,0,float(np.sqrt(v/t)),'C',model='Black76') for r,v in zip(ivs,w)]
                inside=[r['bid']-1e-8<=v<=r['ask']+1e-8 for r,v in zip(ivs,fitted)]
                svi['within_bid_ask_fraction']=float(np.mean(inside))
                if not all(inside):svi['status']='rejected_svi_bid_ask_fit'
            skews.append({'date':key[0],'contract':key[1],'session':key[2],'expiry':atm['expiry'],'atm_strike':atm['strike'],'atm_iv':atm['iv'],
              'atm_total_variance':atm['iv']**2*t,'observed_iv_nodes':nodes,'svi_fit':svi,
              'interpolated_market_quotes':False,'calendar_arbitrage_certified':False})
    return {'curves':curves,'smiles_and_term_structure':skews,'calendar_diagnostics':calendar_diagnostics(skews),'full_Q_distribution_available':False,'P_distribution_available':False,
      'notes':['daily snapshots are not synchronous executable quotes','single-expiry feasibility does not certify a full arbitrage-free surface','unknown tails are not normalized or extrapolated','Q is not a real-world probability']}
