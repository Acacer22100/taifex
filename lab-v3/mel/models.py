from __future__ import annotations
import numpy as np,pandas as pd
from sklearn.linear_model import LogisticRegression,Ridge
from sklearn.ensemble import RandomForestRegressor
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.metrics import roc_auc_score,balanced_accuracy_score
from .core import digest

QUANTILES=np.array([.01,.05,.10,.25,.50,.75,.90,.95,.99])

def features(prices):
    p=pd.Series(prices,dtype=float);r=np.log(p/p.shift(1))
    x=pd.DataFrame({'r1':r,'r5':np.log(p/p.shift(5)),'r20':np.log(p/p.shift(20)),
        'vol20':r.rolling(20).std(),'vol60':r.rolling(60).std(),'ma20':p/p.rolling(20).mean()-1})
    return x.replace([np.inf,-np.inf],np.nan)

def empirical(prices,horizon,window=756):
    p=np.asarray(prices,dtype=float)
    if len(p)<max(100,horizon+60):raise ValueError('insufficient history; not neutral')
    samples=p[horizon:]/p[:-horizon]-1;samples=samples[-window:]
    endpoints=p[-1]*(1+samples)
    qs=np.quantile(endpoints,QUANTILES)
    daily=np.diff(np.log(p[-61:])); ewma=0.
    for r in daily:ewma=.94*ewma+.06*r*r
    return {'model':'empirical-horizon-v1','horizon':horizon,'sample_count':len(samples),
        'conservative_nonoverlapping_n':len(samples)//horizon,'p_up':float(np.mean(samples>0)),
        'p_down':float(np.mean(samples<0)),'p_flat':float(np.mean(samples==0)),
        'expected_return':float(samples.mean()),'expected_price':float(endpoints.mean()),
        'median':float(np.median(endpoints)),'expected_points':float(endpoints.mean()-p[-1]),
        'quantiles':dict(zip(['P01','P05','P10','P25','P50','P75','P90','P95','P99'],map(float,qs))),
        'intervals':{'50':[float(qs[3]),float(qs[5])],'80':[float(qs[2]),float(qs[6])],'90':[float(qs[1]),float(qs[7])],'98':[float(qs[0]),float(qs[8])]},
        'ewma_annualized_vol':float(np.sqrt(ewma*252)),
        'endpoint_samples':list(map(float,endpoints)),
        'distribution':'P empirical overlapping historical horizon returns; tails outside observed support are unknown',
        'path_model':None,'touch_probability':None,'dividend_points':None,
        'uncertainty':'empirical baseline; no proven edge; unknown dividends; finite-tail support'}

def crps(samples,y):
    s=np.sort(np.asarray(samples));n=len(s)
    return float(np.mean(abs(s-y))-np.sum((2*np.arange(1,n+1)-n-1)*s)/(n*n))

def metrics(y,estimate,prob):
    y=np.asarray(y);estimate=np.asarray(estimate);prob=np.clip(prob,1e-8,1-1e-8);up=(y>0).astype(int)
    return {'n':len(y),'mae_return':float(np.mean(abs(y-estimate))),'rmse_return':float(np.sqrt(np.mean((y-estimate)**2))),
        'accuracy':float(np.mean((prob>=.5)==up)),'balanced_accuracy':float(balanced_accuracy_score(up,prob>=.5)),
        'brier':float(np.mean((up-prob)**2)),'log_loss':float(-np.mean(up*np.log(prob)+(1-up)*np.log(1-prob))),
        'roc_auc':float(roc_auc_score(up,prob)) if len(np.unique(up))>1 else None}

def shadow(prices,horizon):
    p=np.asarray(prices,dtype=float);x=features(p);y=np.full(len(p),np.nan);y[:-horizon]=p[horizon:]/p[:-horizon]-1
    ix=np.flatnonzero(np.isfinite(y)&x.notna().all(axis=1).values)
    if len(ix)<200:raise ValueError('insufficient shadow training history')
    reg=make_pipeline(StandardScaler(),Ridge(alpha=10)).fit(x.iloc[ix],y[ix])
    clf=make_pipeline(StandardScaler(),LogisticRegression(C=.2,max_iter=500,random_state=7319)).fit(x.iloc[ix],(y[ix]>0).astype(int))
    return {'model':'ridge-logistic-shadow-v1','horizon':horizon,'direction_p_up':float(clf.predict_proba(x.iloc[[-1]])[0,1]),
      'amplitude_expected_return':float(reg.predict(x.iloc[[-1]])[0]),'train_last_origin_index':int(ix[-1]),
      'train_last_label_index':int(ix[-1]+horizon),'training_rows':len(ix),'features':list(x.columns),
      'engine_consistency':'independent direction and amplitude research; no combined distribution asserted',
      'model_code_hash':digest(__import__('pathlib').Path(__file__).read_text('utf8'))}

def walk_forward(prices,dates,horizon,seed=7319,holdout=252,mask=None,algorithm='ridge',alpha=10):
    p=np.asarray(prices,dtype=float);x=features(p);mask=mask or list(x.columns)
    y=np.full(len(p),np.nan);y[:-horizon]=p[horizon:]/p[:-horizon]-1
    end=len(p)-holdout-horizon
    if end<700:return {'status':'insufficient_history','required':'at least 952+horizon sessions'}
    predictions=[];folds=[]
    # Fixed expanding walk-forward, 20-session embargo, labels purged by horizon.
    origin=max(500,end-756)
    for start in range(origin,end,126):
        train_end=start-horizon-20;ix=np.arange(60,train_end)
        ix=ix[np.isfinite(y[ix]) & x.loc[ix,mask].notna().all(axis=1).values]
        first=start+(origin-start)%horizon
        test=np.arange(first,min(start+126,end),horizon)
        test=test[x.loc[test,mask].notna().all(axis=1).values]
        if not len(test) or len(ix)<200:continue
        reg=make_pipeline(StandardScaler(),Ridge(alpha=alpha)) if algorithm=='ridge' else RandomForestRegressor(n_estimators=60,max_depth=4,min_samples_leaf=20,random_state=seed,n_jobs=1)
        reg.fit(x.loc[ix,mask],y[ix]);est=reg.predict(x.loc[test,mask])
        clf=make_pipeline(StandardScaler(),LogisticRegression(C=.2,random_state=seed,max_iter=500))
        clf.fit(x.loc[ix,mask],(y[ix]>0).astype(int));pr=clf.predict_proba(x.loc[test,mask])[:,1]
        folds.append({'train_start':dates[int(ix[0])],'train_end':dates[int(ix[-1])],
          'latest_train_label_date':dates[int(ix[-1]+horizon)],'test_start':dates[int(test[0])],
          'test_end':dates[int(test[-1]+horizon)],'n':len(test),'embargo':20,'purged_horizon':horizon})
        for i,a,b in zip(test,est,pr):
            history=y[:i-horizon+1];history=history[np.isfinite(history)][-756:]
            q=np.quantile(history,QUANTILES); realized=np.diff(np.log(p[i:i+horizon+1]));rv=float(np.mean(realized**2))
            trainr=np.diff(np.log(p[max(0,i-60):i+1]));hv=float(np.mean(trainr**2));ew=hv
            for r in trainr:ew=.94*ew+.06*r*r
            predictions.append({'date':dates[int(i)],'target':dates[int(i+horizon)],'actual':float(y[i]),'estimate':float(a),'prob':float(b),
             'baseline_mean':float(history.mean()),'baseline_up':float(np.mean(history>0)),
             'pinball':float(np.mean(np.maximum(QUANTILES*(y[i]-q),(QUANTILES-1)*(y[i]-q)))),
             'crps':crps(history,y[i]),'coverage90':int(q[1]<=y[i]<=q[7]),'width90':float(q[7]-q[1]),
             'qlike_ewma':float(np.log(max(ew,1e-12))+rv/max(ew,1e-12)),
             'qlike_historical':float(np.log(max(hv,1e-12))+rv/max(hv,1e-12))})
    if not predictions:return {'status':'insufficient_folds'}
    ys=[r['actual'] for r in predictions]
    score=metrics(ys,[r['estimate'] for r in predictions],[r['prob'] for r in predictions])
    base=metrics(ys,[r['baseline_mean'] for r in predictions],[r['baseline_up'] for r in predictions])
    zero=metrics(ys,np.zeros(len(ys)),np.full(len(ys),1-1e-8))
    delta=np.array([(r['actual']-r['estimate'])**2-(r['actual']-r['baseline_mean'])**2 for r in predictions])
    rng=np.random.default_rng(seed);blocks=[delta[i:i+5] for i in range(0,len(delta),5)]
    means=[float(np.concatenate([blocks[i] for i in rng.integers(0,len(blocks),len(blocks))]).mean()) for _ in range(300)]
    bins=[]
    for lo in np.arange(0,1,.2):
        selected=[r for r in predictions if lo<=r['prob']<lo+.2]
        bins.append({'low':float(lo),'n':len(selected),'predicted':float(np.mean([r['prob'] for r in selected])) if selected else None,'observed':float(np.mean([r['actual']>0 for r in selected])) if selected else None})
    return {'status':'completed_exploratory','horizon':horizon,'algorithm':algorithm,'features':mask,'alpha':alpha,
      'metrics':score,'baseline':base,'unchanged_and_always_up':zero,'folds':folds,
      'paired_mse_difference_block_ci95':list(map(float,np.quantile(means,[.025,.975]))),
      'distribution':{k:float(np.mean([r[k] for r in predictions])) for k in ['pinball','crps','coverage90','width90','qlike_ewma','qlike_historical']},
      'calibration':bins,'predictions':predictions,'effective_n_upper_bound':len(predictions),
      'holdout':{'from':dates[-holdout],'to':dates[-1],'status':'sealed_not_scored_or_used_for_search'},
      'point_in_time_audit':'historical publication timestamps unverified; not eligible for formal promotion',
      'dataset_hash':digest([dates,list(map(float,p))])}
