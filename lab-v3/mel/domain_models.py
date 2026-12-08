"""Prequential multi-domain challenger. New snapshots are never retroactively backfilled."""
from __future__ import annotations
from datetime import datetime,timezone,timedelta
import numpy as np
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import Ridge,LogisticRegression
from .core import now,digest
from .factors import select_as_of,aware

MODEL_VERSION='multi-domain-ridge-logistic-v1'
MIN_TRAIN=200

def publication_bucket(timestamp):
    # Actual publication hours are separate cohorts. Exact timestamps remain in every record.
    return aware(timestamp).astimezone(timezone(timedelta(hours=8))).strftime('Taipei-%Hh')

def training_rows(snapshots,prices,horizon,cutoff,bucket):
    cutoff=aware(cutoff);index={r['date']:i for i,r in enumerate(prices)};per_day={}
    for snapshot in snapshots:
        if publication_bucket(snapshot['cutoff'])!=bucket or aware(snapshot['cutoff'])>cutoff:continue
        i=index.get(snapshot['base_date'])
        if i is None or i+horizon>=len(prices):continue
        target=prices[i+horizon]
        if not target.get('retrieved_at') or aware(target['retrieved_at'])>cutoff:continue
        # No historic origin is admitted if its h-session target had already opened when features were saved.
        if aware(snapshot['cutoff'])>=aware(prices[i+1]['date']+'T09:00:00+08:00'):continue
        values=select_as_of(snapshot['factors'],snapshot['cutoff'])
        rec={'date':snapshot['base_date'],'target_date':target['date'],'snapshot_cutoff':snapshot['cutoff'],
          'values':{k:r['value'] for k,r in values.items()},'label':target['close']/prices[i]['close']-1}
        prior=per_day.get(rec['date'])
        if prior is None or rec['snapshot_cutoff']>prior['snapshot_cutoff']:per_day[rec['date']]=rec
    return sorted(per_day.values(),key=lambda r:r['date'])

def run(ledger,frame,current,max_rows=6000):
    if frame is None:return {'status':'blocked','reason':'missing price history'}
    cutoff=current['cutoff'];bucket=publication_bucket(cutoff);snapshots=ledger.records('factor_snapshot')
    prices=frame[['date','close','retrieved_at']].to_dict('records');latest=select_as_of(current['factors'],cutoff)
    states=[]
    for horizon in [1,5,20]:
        train=training_rows(snapshots,prices,horizon,cutoff,bucket)[-max_rows:]
        counts={k:sum(k in r['values'] for r in train) for k in latest}
        columns=[k for k,count in sorted(counts.items()) if count>=max(MIN_TRAIN,int(.95*len(train)))]
        complete=[r for r in train if columns and all(k in r['values'] for k in columns)]
        state={'model':MODEL_VERSION,'horizon':horizon,'publication_bucket':bucket,'daily_origins':len(train),
          'complete_origins':len(complete),'minimum_training_origins':MIN_TRAIN,'eligible_features':columns,
          'status':'collecting_forward_factors','reasons':[],'promotion_allowed':False,
          'required_next_step':'Accumulate genuinely timestamped matured feature/label pairs; do not synthesize historical features'}
        if len(complete)<MIN_TRAIN:state['reasons'].append('insufficient_first_observed_training_history')
        if len(columns)<6:state['reasons'].append('insufficient_complete_features')
        candidates=[f for f in ledger.records('forecast') if f['symbol']=='TAIEX' and f['base_date']==current['base_date'] and f['horizon']==horizon]
        prediction=candidates[-1] if candidates else None
        first_target=next((f['target_date'] for f in ledger.records('forecast') if f['symbol']=='TAIEX' and f['base_date']==current['base_date'] and f['horizon']==1),None)
        if prediction is None or first_target is None or aware(cutoff)>=aware(first_target+'T09:00:00+08:00'):state['reasons'].append('no_eligible_future_origin')
        if not state['reasons']:
            x=np.array([[r['values'][k] for k in columns] for r in complete]);y=np.array([r['label'] for r in complete])
            if min(np.sum(y>0),np.sum(y<=0))<20:state['reasons'].append('insufficient_direction_classes')
            else:
                fingerprint=digest([MODEL_VERSION,bucket,horizon,columns,complete]);key=f"{prediction['_id']}:{MODEL_VERSION}:{bucket}"
                if not ledger.has_key('domain_shadow_forecast',key):
                    reg=make_pipeline(StandardScaler(),Ridge(alpha=10)).fit(x,y)
                    clf=make_pipeline(StandardScaler(),LogisticRegression(C=.2,max_iter=500,random_state=7319)).fit(x,(y>0).astype(int))
                    point=np.array([[latest[k]['value'] for k in columns]])
                    result={'model':MODEL_VERSION,'symbol':'TAIEX','horizon':horizon,'publication_bucket':bucket,
                      'target_date':prediction['target_date'],'base_date':current['base_date'],'base_price':prediction['base_price'],
                      'baseline_forecast_id':prediction['_id'],'issued_at':now(),'data_cutoff':cutoff,
                      'expected_return':float(reg.predict(point)[0]),'p_up':float(clf.predict_proba(point)[0,1]),
                      'training_rows':len(y),'latest_training_label':complete[-1]['target_date'],'features':columns,
                      'data_model_fingerprint':fingerprint,'research_type':'true_forward_multidomain_shadow',
                      'distribution':None,'promotion_status':'not_reviewed; shadow only'}
                    ledger.append('domain_shadow_forecast',key,result)
                state['status']='shadow_active'
        state['status']='blocked' if state['reasons'] else state['status']
        ledger.append('domain_model_state',f'{MODEL_VERSION}:T{horizon}:{bucket}',state);states.append(state)
    for prediction in ledger.records('domain_shadow_forecast'):
        if ledger.has_key('domain_shadow_evaluation',prediction['_id']):continue
        target=next((r for r in prices if r['date']==prediction['target_date']),None)
        if target is None:continue
        actual=target['close']/prediction['base_price']-1
        ledger.append('domain_shadow_evaluation',prediction['_id'],{'forecast_id':prediction['_id'],'horizon':prediction['horizon'],
          'publication_bucket':prediction['publication_bucket'],'target_date':prediction['target_date'],'actual_return':actual,
          'absolute_return_error':abs(actual-prediction['expected_return']),'brier':(prediction['p_up']-int(actual>0))**2,
          'verified_at':now(),'research_type':'true_forward_multidomain_shadow'})
    return {'model':MODEL_VERSION,'states':states,'historical_features_fabricated':False,'champion_replacement':False}
