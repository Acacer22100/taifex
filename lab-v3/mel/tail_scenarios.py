"""Several hypothetical Q completions of one finite piecewise-linear call curve."""
import numpy as np
from .core import ROOT,now,write_json

VERSION='hypothetical-Q-tail-v1'

def complete_tails(strikes,calls,forward,discount=1.):
    k=np.asarray(strikes,float);c=np.asarray(calls,float);f=float(forward);df=float(discount);tol=1e-9
    if len(k)<3 or k.shape!=c.shape or not np.isfinite(np.r_[k,c,f,df]).all() or np.any(k<=0) or np.any(np.diff(k)<=0) or f<=0 or df<=0:raise ValueError('invalid curve inputs')
    slopes=np.diff(c)/np.diff(k)/df
    if np.any(c< -tol) or np.any(slopes< -1-tol) or np.any(slopes>tol) or np.any(np.diff(slopes)< -tol):raise ValueError('nonconvex or invalid call curve')
    pl=1+slopes[0];pr=-slopes[-1];inside=np.diff(slopes)
    lm=f-c[0]/df-k[0]*(1-pl);rm=c[-1]/df+k[-1]*pr
    scale=max(f,k[-1],1);eps=tol*scale
    if lm< -eps or lm>pl*k[0]+eps or rm<pr*k[-1]-eps:raise ValueError('tail moment incompatible with nonnegative support')
    if (pl<=tol and abs(lm)>eps) or (pr<=tol and abs(rm)>eps):raise ValueError('nonzero tail moment without mass')
    ml=lm/pl if pl>tol else 0.;mr=rm/pr if pr>tol else float(k[-1]);scenarios=[]
    left=[(ml,pl)] if pl>tol else [];right=[(mr,pr)] if pr>tol else []
    variants=[('tail_means',left,right)]
    split_left=[(0.,pl-lm/k[0]),(float(k[0]),lm/k[0])] if pl>tol else []
    variants.append(('left_endpoint_stress',split_left,right))
    for factor in [2.,4.,8.]:
        high=max(float(k[-1])*factor,mr*factor)
        high_mass=(rm-pr*k[-1])/(high-k[-1]) if pr>tol else 0.
        variants.append((f'right_endpoint_stress_{int(factor)}',left,[(float(k[-1]),pr-high_mass),(high,high_mass)] if pr>tol else []))
    for name,l,r in variants:
        atoms=l+list(zip(k[1:-1],inside))+r;x=np.array([a for a,p in atoms]);p=np.array([p for a,p in atoms])
        if np.any(p< -tol) or np.any(x< -eps) or abs(p.sum()-1)>tol*20 or abs(x@p-f)>eps*20:raise ValueError('scenario mass or mean check failed')
        fitted=np.maximum(x[None,:]-k[:,None],0)@p*df;error=float(np.max(np.abs(fitted-c)))
        if error>eps*20:raise ValueError('node repricing check failed')
        stresses=[]
        for multiple in [.5,.8,1.2,1.5,2.]:
            strike=f*multiple
            stresses.append({'strike':strike,'call_model_price':float(np.maximum(x-strike,0)@p*df),'put_model_price':float(np.maximum(strike-x,0)@p*df)})
        scenarios.append({'name':name,'support':x.tolist(),'probabilities':p.tolist(),'mass_sum':float(p.sum()),'forward_mean':float(x@p),
          'second_moment':float((x*x)@p),'max_node_repricing_error':error,'stress_prices':stresses})
    return {'status':'hypothetical_scenarios_validated','scenarios':scenarios,'forward':f,'discount_factor':df,
      'assumption':'piecewise-linear call prices between observed strikes; tail atoms are hypothetical, not identified market tails',
      'right_tail_second_moment_upper_bound':None if pr>tol and c[-1]>eps else float(k[-1]**2*pr),
      'right_tail_second_moment_unbounded_under_assumption':bool(pr>tol and c[-1]>eps),
      'full_market_Q_accepted':False,'real_world_probability':False,'executable_expected_value':False}

def run(surface,at=None):
    rows=[]
    for curve in surface.get('curves',[]):
        meta={k:curve.get(k) for k in ['date','contract','session','expiry']}
        if curve.get('fitted_calls') is None:rows.append(dict(meta,status='finite_curve_infeasible'));continue
        try:result=complete_tails(curve['strikes'],curve['fitted_calls'],curve['forward_scenario'])
        except ValueError as e:result={'status':'rejected_tail_completion','reason':str(e)}
        rows.append(dict(meta,**result))
    result={'version':VERSION,'at':at or now(),'slices':rows,'validated_slices':sum(r['status']=='hypothetical_scenarios_validated' for r in rows),
      'full_Q_distribution_available':False,'P_distribution_available':False,'execution_enabled':False,
      'limitations':['此為有限節點的數學完成情境，非市場真實尾端或可交易價格','所有情境均須重現節點、質量與遠期均值；不通過即拒絕',
        '維持原曲面的 r=0 折現情境；不混用另列信用利率情境','右端正價尾部在明示假設下可有無界二次動差，有限壓力不能證明尾端安全',
        'Q 不等於 P；沒有同步買賣深度與成本，模型價格不能當作可成交期望值']}
    write_json(ROOT/'reports/tail-scenarios.json',result);return result
