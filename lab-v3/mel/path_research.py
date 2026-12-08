"""Moving-block daily-close scenarios, never an intraday touch model."""
from __future__ import annotations
import numpy as np
from .core import now,digest

VERSION='daily-close-moving-block-v1'

def block_paths(log_returns,start,horizon,draws=500,block=5,seed=7319):
    r=np.asarray(log_returns,float)
    if r.ndim!=1 or len(r)<block or not np.all(np.isfinite(r)) or start<=0 or horizon<1 or draws<1 or block<1:raise ValueError('finite history and positive path dimensions required')
    rng=np.random.default_rng(seed);starts=rng.integers(0,len(r)-block+1,size=(draws,int(np.ceil(horizon/block))))
    samples=r[(starts[:,:,None]+np.arange(block)).reshape(draws,-1)[:,:horizon]]
    return np.c_[np.full(draws,start),start*np.exp(np.cumsum(samples,axis=1))]

def path_summary(paths,barrier):
    paths=np.asarray(paths,float)
    if paths.ndim!=2 or np.any(~np.isfinite(paths)) or np.any(paths<=0) or barrier<=0:raise ValueError('positive paths and barrier required')
    future=paths[:,1:];peak=np.maximum.accumulate(paths,axis=1);drawdown=np.max((peak-paths)/peak,axis=1)
    return {'barrier':barrier,'touch_monitoring':'daily_close_only','intraday_touch_probability':None,
      'close_above_probability':float(np.mean(np.max(future,axis=1)>=barrier)),
      'close_below_probability':float(np.mean(np.min(future,axis=1)<=barrier)),
      'endpoint_above_probability':float(np.mean(future[:,-1]>=barrier)),
      'future_close_max_quantiles':np.quantile(future.max(axis=1),[.05,.5,.95]).tolist(),
      'future_close_min_quantiles':np.quantile(future.min(axis=1),[.05,.5,.95]).tolist(),
      'path_drawdown_quantiles':np.quantile(drawdown,[.5,.9,.99]).tolist(),'gap_stop_execution_guaranteed':False}

def backtest(prices,dates,horizon,holdout=252):
    p=np.asarray(prices,float);end=len(p)-holdout-horizon;predictions=[]
    for i in range(max(252,end-504),end,horizon):
        paths=block_paths(np.diff(np.log(p[max(0,i-756):i+1])),p[i],horizon,300,5,7319+i)
        actual=p[i+1:i+horizon+1];low,high=np.quantile(paths[:,-1],[.05,.95]);real_high=float(actual.max());real_low=float(actual.min())
        predictions.append({'base_date':dates[i],'target_date':dates[i+horizon],'coverage90':int(low<=actual[-1]<=high),
          'maximum_close_error':float(np.median(paths[:,1:].max(axis=1))-real_high),
          'minimum_close_error':float(np.median(paths[:,1:].min(axis=1))-real_low)})
    return {'status':'completed_exploratory' if predictions else 'insufficient_history','horizon':horizon,'n':len(predictions),
      'coverage90':float(np.mean([r['coverage90'] for r in predictions])) if predictions else None,'predictions':predictions,
      'holdout_from':dates[-holdout] if len(dates)>holdout else None,'monitoring':'daily_close_only','historical_publication_audit':False,'promotion_allowed':False}

def run(ledger,frames,calendar,research=False):
    states=[];backtests=[];frame=frames.get('TAIEX')
    if frame is None:return {'states':[],'status':'missing_history'}
    base=str(frame.iloc[-1].date);at=now();p=frame.close.values;fingerprint=digest([VERSION,list(frame.date),list(map(float,p))])
    for h in [1,5,20]:
        if research:
            key=f'{fingerprint}:T{h}'
            prior=[r for r in ledger.records('path_backtest') if r['experiment_key']==key]
            if prior:backtests.append(prior[-1])
            else:
                rec=backtest(p,list(frame.date),h);rec.update(experiment_key=key,version=VERSION,run_at=now());ledger.append('path_backtest',key,rec);backtests.append(rec)
        key=f'{VERSION}:{base}:T{h}'
        try:
            first=calendar.advance(base,1);target=calendar.advance(base,h)
            if at>=first+'T09:00:00+08:00':raise ValueError('path first session already started')
            if not ledger.has_key('path_shadow',key):
                paths=block_paths(np.diff(np.log(p[-757:])),float(p[-1]),h,500,5,7319+h)
                barriers=[float(p[-1])*v for v in [.95,.97,1.,1.03,1.05]]
                rec={'version':VERSION,'base_date':base,'target_date':target,'horizon':h,'base_price':float(p[-1]),'issued_at':at,
                  'data_cutoff':max(frame.retrieved_at),'summary':[path_summary(paths,b) for b in barriers],
                  'example_paths':paths[:30].tolist(),'endpoint_samples':paths[:,-1].tolist(),'model_hash':fingerprint,
                  'monitoring':'daily_close_only','research_type':'true_forward_shadow_daily_close_path','promotion_allowed':False,
                  'limitations':['no intraday highs/lows','no executable stops','block dependence approximation','unobserved tail events unknown']}
                ledger.append('path_shadow',key,rec)
            states.append({'horizon':h,'status':'shadow_saved'})
        except ValueError as e:states.append({'horizon':h,'status':'blocked','reason':str(e)})
    for f in ledger.records('path_shadow'):
        if ledger.has_key('path_evaluation',f['_id']):continue
        actual=frame[(frame.date>f['base_date'])&(frame.date<=f['target_date'])]
        if len(actual)!=f['horizon'] or actual.iloc[-1].date!=f['target_date']:continue
        evaluations=[]
        for b in f['summary']:
            above=int(actual.close.max()>=b['barrier']);below=int(actual.close.min()<=b['barrier'])
            evaluations.append({'barrier':b['barrier'],'above_observed':above,'below_observed':below,
              'above_brier':(b['close_above_probability']-above)**2,'below_brier':(b['close_below_probability']-below)**2})
        ledger.append('path_evaluation',f['_id'],{'forecast_id':f['_id'],'horizon':f['horizon'],'target_date':f['target_date'],'barriers':evaluations,'verified_at':now(),'monitoring':'daily_close_only'})
    if not research:backtests=ledger.records('path_backtest')[-3:]
    return {'version':VERSION,'states':states,'forecasts':ledger.records('path_shadow')[-3:],'evaluations':ledger.records('path_evaluation'),'backtests':backtests,
      'intraday_model_enabled':False,'formal_touch_probabilities_enabled':False}
