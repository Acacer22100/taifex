"""Finite adaptive experiments: windows, features, regime and ensemble weights.

All variants are predeclared. No code generation, policy mutation, holdout search
or automatic promotion. A rotating cursor prevents expensive families starving.
"""
from __future__ import annotations
import time
import numpy as np
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import Ridge,LogisticRegression
from sklearn.ensemble import GradientBoostingRegressor
from .models import features,metrics
from .core import now,digest
from .validation import promotion

VERSION='bounded-adaptive-v1'
SPECS=[
 {'id':'window252','window':252,'algorithm':'ridge','weight':1.,'feature':'base'},
 {'id':'window756','window':756,'algorithm':'ridge','weight':1.,'feature':'base'},
 {'id':'window1260','window':1260,'algorithm':'ridge','weight':1.,'feature':'base'},
 {'id':'mix25','window':756,'algorithm':'ridge','weight':.25,'feature':'base'},
 {'id':'mix50','window':756,'algorithm':'ridge','weight':.5,'feature':'base'},
 {'id':'mix75','window':756,'algorithm':'ridge','weight':.75,'feature':'base'},
 {'id':'normalized_momentum','window':756,'algorithm':'ridge','weight':1.,'feature':'risk_normalized'},
 {'id':'regime_mixture','window':756,'algorithm':'ridge','weight':'regime','feature':'base'},
 {'id':'gradient_boosting','window':756,'algorithm':'gradient_boosting','weight':1.,'feature':'base'}]

def design(prices,spec):
    x=features(prices)
    if spec['feature']=='risk_normalized':
        x=x.copy();x['risk_adjusted_r5']=(x.r5/(x.vol20*np.sqrt(5))).clip(-10,10);x['trend_vol_interaction']=x.ma20*x.vol20
    return x

def train_predict(prices,origin,horizon,spec):
    p=np.asarray(prices,float);x=design(p[:origin+1],spec)
    # Training origins end h+20 sessions before this test origin.
    stop=origin-horizon-20;start=max(60,stop-spec['window']);ix=np.arange(start,stop)
    ix=ix[x.iloc[ix].notna().all(axis=1).values]
    if len(ix)<200 or x.iloc[[-1]].isna().any().any():raise ValueError('insufficient purged complete training rows')
    y=p[ix+horizon]/p[ix]-1
    if min(np.sum(y>0),np.sum(y<=0))<20:raise ValueError('insufficient direction classes')
    reg=make_pipeline(StandardScaler(),Ridge(alpha=10)) if spec['algorithm']=='ridge' else GradientBoostingRegressor(n_estimators=40,max_depth=2,min_samples_leaf=20,random_state=7319)
    clf=make_pipeline(StandardScaler(),LogisticRegression(C=.2,max_iter=500,random_state=7319))
    reg.fit(x.iloc[ix],y);clf.fit(x.iloc[ix],y>0);estimate=float(reg.predict(x.iloc[[-1]])[0]);prob=float(clf.predict_proba(x.iloc[[-1]])[0,1])
    # Weight selection is preset; regime thresholds come exclusively from training data.
    weight=spec['weight']
    if weight=='regime':weight=.25 if float(x.iloc[-1].vol20)>float(x.iloc[ix].vol20.quantile(.67)) else .75
    return {'expected_return':weight*estimate+(1-weight)*float(y.mean()),'p_up':weight*prob+(1-weight)*float(np.mean(y>0)),
      'ensemble_weight':weight,'training_rows':len(ix),'latest_training_label_index':int(ix[-1]+horizon),
      'baseline_expected_return':float(y.mean()),'baseline_up':float(np.mean(y>0))}

def evaluate(prices,dates,spec,deadline=None,horizon=5):
    p=np.asarray(prices,float);end=len(p)-252-horizon;rows=[]
    for i in range(max(500,end-252),end,20):
        if deadline and time.monotonic()>deadline:return {'status':'resource_budget_exhausted','predictions':rows}
        result=train_predict(p,i,horizon,spec);actual=float(p[i+horizon]/p[i]-1)
        rows.append(dict(result,base_date=dates[i],target_date=dates[i+horizon],actual_return=actual,
          latest_training_label_date=dates[result['latest_training_label_index']]))
    if not rows:return {'status':'insufficient_history','predictions':[]}
    score=metrics([r['actual_return'] for r in rows],[r['expected_return'] for r in rows],[r['p_up'] for r in rows])
    baseline=metrics([r['actual_return'] for r in rows],[r['baseline_expected_return'] for r in rows],[r['baseline_up'] for r in rows])
    return {'status':'completed_exploratory','horizon':horizon,'predictions':rows,'metrics':score,'baseline':baseline,
      'holdout_from':dates[-252],'holdout_used':False,'historical_publication_audit':False,'promotion_review':promotion({})}

def run(ledger,frame,calendar,search=False,deadline=None,max_candidates=6):
    if frame is None:return {'status':'missing_history','experiments':[],'shadows':[]}
    p=frame.close.values;dates=list(frame.date);at=now();base=dates[-1];fingerprint=digest([VERSION,dates,list(map(float,p))])
    cycles=ledger.records('adaptive_search_cycle');cursor=cycles[-1]['next_cursor'] if cycles else 0;tested=0;visited=0
    if search:
        while visited<len(SPECS) and tested<max_candidates and (not deadline or time.monotonic()<deadline):
            index=(cursor+visited)%len(SPECS);spec=SPECS[index];visited+=1;key=digest([fingerprint,spec])
            if ledger.has_key('adaptive_experiment',key):continue
            start=time.monotonic()
            try:result=evaluate(p,dates,spec,deadline)
            except ValueError as e:result={'status':'failed','reason':str(e),'predictions':[]}
            ledger.append('adaptive_experiment',key,{'experiment_key':key,'spec':spec,'version':VERSION,'dataset_hash':fingerprint,
              'hypothesis':'preset window / transform / regime / ensemble change may improve independent forward performance',
              'seed':7319,'seconds':time.monotonic()-start,'result':result,'run_at':now(),'promotion':promotion({}),
              'next_step':'retain all failures; accumulate paired forward evidence; no holdout retuning'})
            tested+=1
        ledger.append('adaptive_search_cycle',now(),{'at':now(),'tested':tested,'next_cursor':(cursor+visited)%len(SPECS),'limit':max_candidates})
    # Issue fixed candidates even when their historical result is poor; no cherry-picked forward leaderboard.
    for spec in SPECS:
        key=f'{VERSION}:{spec["id"]}:{base}:T5'
        if ledger.has_key('adaptive_shadow',key):continue
        try:
            target=calendar.advance(base,5)
            if at>=calendar.advance(base,1)+'T09:00:00+08:00':continue
            result=train_predict(p,len(p)-1,5,spec)
            result.update(version=VERSION,spec=spec,base_date=base,base_price=float(p[-1]),target_date=target,horizon=5,
              issued_at=at,data_cutoff=max(frame.retrieved_at),dataset_hash=fingerprint,target_type='official_daily_close',
              research_type='true_forward_adaptive_shadow',promotion_allowed=False)
            ledger.append('adaptive_shadow',key,result)
        except ValueError as e:ledger.append('adaptive_failure',key,{'at':at,'spec_id':spec['id'],'reason':str(e)})
    for f in ledger.records('adaptive_shadow'):
        if ledger.has_key('adaptive_evaluation',f['_id']):continue
        actual=frame[frame.date==f['target_date']]
        if actual.empty:continue
        ret=float(actual.iloc[-1].close)/f['base_price']-1
        ledger.append('adaptive_evaluation',f['_id'],{'forecast_id':f['_id'],'spec_id':f['spec']['id'],'base_date':f['base_date'],'target_date':f['target_date'],
          'horizon':5,'actual_return':ret,'absolute_return_error':abs(ret-f['expected_return']),'brier':(f['p_up']-int(ret>0))**2,'verified_at':now()})
    return {'version':VERSION,'registered_specs':SPECS,'experiments':ledger.records('adaptive_experiment')[-18:],
      'shadows':ledger.records('adaptive_shadow')[-9:],'evaluations':ledger.records('adaptive_evaluation'),
      'next_cursor':(cursor+visited)%len(SPECS),'automatic_promotion':False,'search_space_closed':True,'arbitrary_code_execution':False}
