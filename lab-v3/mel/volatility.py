"""Bounded daily-return GARCH/GJR challengers. No high-frequency RV claim."""
from __future__ import annotations
import time
import numpy as np
from scipy.optimize import minimize
from .core import now,digest

VERSION='daily-garch-research-v1'

def variance_filter(returns,omega,alpha,beta,gamma=0.,initial=None):
    r=np.asarray(returns,float);v=float(initial if initial is not None else np.mean(r*r));pred=[]
    for x in r:
        pred.append(max(v,1e-12));v=omega+(alpha+gamma*(x<0))*x*x+beta*v
    return np.asarray(pred),max(float(v),1e-12)

def fit(returns,kind='GARCH'):
    r=np.asarray(returns,float)
    if len(r)<200 or not np.all(np.isfinite(r)):raise ValueError('at least 200 finite daily returns required')
    mu=float(r.mean());r=r-mu;scale=float(np.mean(r*r))
    if scale<1e-12:raise ValueError('insufficient return variance')
    gjr=kind=='GJR';start=[.04,.06,.9]+([.03] if gjr else [])
    def loss(x):
        omega=x[0]*scale;gamma=x[3] if gjr else 0;v,_=variance_filter(r,omega,x[1],x[2],gamma,scale)
        return float(np.mean(np.log(v)+r*r/v))
    constraints=[{'type':'ineq','fun':lambda x:.995-x[1]-x[2]-(.5*x[3] if gjr else 0)}]
    result=minimize(loss,start,method='SLSQP',bounds=[(1e-6,2),(1e-6,.5),(.01,.994)]+([(0,.5)] if gjr else []),constraints=constraints,options={'maxiter':80,'ftol':1e-7})
    if not result.success:raise ValueError('volatility optimizer did not converge: '+str(result.message))
    x=result.x;gamma=float(x[3]) if gjr else 0.;_,v=variance_filter(r,x[0]*scale,x[1],x[2],gamma,scale)
    return {'kind':kind,'omega':float(x[0]*scale),'alpha':float(x[1]),'beta':float(x[2]),'gamma':gamma,'mean_daily_log_return':mu,
      'next_daily_variance':v,'persistence':float(x[1]+x[2]+.5*gamma),'converged':True,'training_rows':len(r)}

def expected_variance(model,horizon):
    v=model['next_daily_variance'];values=[]
    for _ in range(horizon):values.append(v);v=model['omega']+model['persistence']*v
    return float(np.mean(values))

def backtest(prices,dates,kind,deadline=None):
    p=np.asarray(prices,float);returns=np.diff(np.log(p));end=len(p)-252-20;predictions=[];failures=[]
    for start in range(max(756,end-504),end,126):
        if deadline and time.monotonic()>deadline:return {'status':'resource_budget_exhausted','predictions':predictions,'failures':failures}
        train=returns[max(0,start-756):start]
        try:model=fit(train,kind)
        except ValueError as e:failures.append({'date':dates[start],'reason':str(e)});continue
        for i in range(start,min(start+126,end),20):
            _,nextv=variance_filter(returns[start:i]-model['mean_daily_log_return'],model['omega'],model['alpha'],model['beta'],model['gamma'],model['next_daily_variance'])
            current=dict(model,next_daily_variance=nextv);hv=float(np.mean(returns[max(0,i-60):i]**2));ew=hv
            for r in returns[max(0,i-60):i]:ew=.94*ew+.06*r*r
            for h in [1,5,20]:
                actual=float(np.mean(returns[i:i+h]**2));v=expected_variance(current,h)
                predictions.append({'base_date':dates[i],'target_date':dates[i+h],'horizon':h,'variance':v,'actual_daily_variance':actual,
                  'qlike':float(np.log(v)+actual/v),'qlike_historical':float(np.log(max(hv,1e-12))+actual/max(hv,1e-12)),
                  'qlike_ewma':float(np.log(max(ew,1e-12))+actual/max(ew,1e-12)),'latest_fit_label':dates[start]})
    return {'status':'completed_exploratory','model':kind,'predictions':predictions,'failures':failures,'holdout_from':dates[-252],
      'historical_publication_audit':False,'forward_advantage_verified':False,'promotion_allowed':False,
      'variance_target':'mean squared close-to-close daily log returns; low-frequency proxy, not intraday RV'}

def run(ledger,frames,calendar,research=False,deadline=None):
    frame=frames.get('TAIEX');states=[];results=[]
    if frame is None:return {'states':[],'status':'missing_history'}
    p=frame.close.values;dates=list(frame.date);base=dates[-1];at=now()
    for kind in ['GARCH','GJR']:
        fingerprint=digest([VERSION,kind,dates,list(map(float,p))]);key=f'{VERSION}:{kind}:{base}'
        try:
            if at>=calendar.advance(base,1)+'T09:00:00+08:00':raise ValueError('first target session already started')
            if not ledger.has_key('volatility_shadow',key):
                model=fit(np.diff(np.log(p[-757:])),kind)
                record={'version':VERSION,'model':kind,'base_date':base,'issued_at':at,'data_cutoff':max(frame.retrieved_at),'parameters':model,
                  'targets':[{'horizon':h,'target_date':calendar.advance(base,h),'daily_variance':expected_variance(model,h),'annualized_volatility':float(np.sqrt(252*expected_variance(model,h)))} for h in [1,5,20]],
                  'research_type':'true_forward_shadow_daily_volatility','promotion_allowed':False,'dataset_hash':fingerprint}
                ledger.append('volatility_shadow',key,record)
            states.append({'model':kind,'status':'shadow_saved'})
        except ValueError as e:states.append({'model':kind,'status':'blocked','reason':str(e)})
        if research:
            prior=[r for r in ledger.records('volatility_backtest') if r['experiment_key']==fingerprint]
            if prior:results.append(prior[-1]);continue
            rec=backtest(p,dates,kind,deadline);rec.update(experiment_key=fingerprint,version=VERSION,run_at=now())
            ledger.append('volatility_backtest',fingerprint,rec);results.append(rec)
    if not research:results=ledger.records('volatility_backtest')[-2:]
    for f in ledger.records('volatility_shadow'):
        for t in f['targets']:
            key=f['_id']+':T'+str(t['horizon'])
            if ledger.has_key('volatility_evaluation',key):continue
            actual=frame[(frame.date>=f['base_date'])&(frame.date<=t['target_date'])]
            if len(actual)!=t['horizon']+1 or actual.iloc[-1].date!=t['target_date']:continue
            rv=float(np.mean(np.diff(np.log(actual.close.values))**2));v=t['daily_variance']
            ledger.append('volatility_evaluation',key,{'forecast_id':f['_id'],'model':f['model'],'horizon':t['horizon'],'target_date':t['target_date'],
              'realized_daily_close_variance':rv,'predicted_variance':v,'qlike':float(np.log(v)+rv/v),'verified_at':now()})
    return {'version':VERSION,'states':states,'forecasts':ledger.records('volatility_shadow')[-2:],'backtests':results,'evaluations':ledger.records('volatility_evaluation'),
      'HAR_RV_enabled':False,'missing':['intraday and overnight separately timestamped observations','historical specification and availability audit','forward superiority evidence']}
