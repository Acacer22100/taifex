"""Route C research: model the observed price/total-return adjustment wedge.

The wedge is a historical index adjustment, not issuer-level known dividends.
Future seasonal draws are uncertain estimates, never zero-filled announcements.
"""
from __future__ import annotations
from datetime import date
import numpy as np,pandas as pd
from .core import now,digest

VERSION='seasonal-index-adjustment-route-c-v1'

def implied_adjustments(price,total_return):
    p=np.asarray(price,float);tr=np.asarray(total_return,float)
    if len(p)!=len(tr) or len(p)<2 or np.any(~np.isfinite(p+tr)) or np.any(p<=0) or np.any(tr<=0):raise ValueError('aligned positive indices required')
    return (1-(p[1:]/p[:-1])/(tr[1:]/tr[:-1])).tolist()

def reconstruct(start,total_return_gross,adjustments):
    if len(total_return_gross)!=len(adjustments) or any(x is None for x in adjustments):raise ValueError('known or explicitly modelled adjustment required')
    g=np.asarray(total_return_gross,float);a=np.asarray(adjustments,float)
    if start<=0 or np.any(~np.isfinite(g+a)) or np.any(g<=0) or np.any((a<0)|(a>=1)):raise ValueError('invalid reconstruction inputs')
    return np.r_[start,start*np.cumprod(g*(1-a))].tolist()

def seasonal_paths(observations,targets,draws,seed=7319):
    rng=np.random.default_rng(seed);out=[]
    def doy(s):d=date.fromisoformat(s);return date(2000,d.month,d.day).timetuple().tm_yday
    for target in targets:
        t=doy(target);pool=[x['adjustment'] for x in observations if min(abs(doy(x['date'])-t),366-abs(doy(x['date'])-t))<=21]
        if len(pool)<10:raise ValueError('insufficient observed seasonal index adjustments')
        out.append(rng.choice(pool,size=draws))
    return np.asarray(out).T

def history(frames):
    if not all(s in frames for s in ['TAIEX','TAIEX_TR']):return [],{'status':'missing_index_history'}
    p=frames['TAIEX'][['date','close']].rename(columns={'close':'price'});tr=frames['TAIEX_TR'][['date','close']].rename(columns={'close':'tr'})
    joined=pd.merge(p,tr,on='date',how='outer').sort_values('date').reset_index(drop=True);rows=[];rejected=0
    for i in range(1,len(joined)):
        pair=joined.iloc[i-1:i+1]
        if pair[['price','tr']].isna().any().any():rejected+=1;continue
        adjustment=implied_adjustments(pair.price,pair.tr)[0]
        if adjustment< -2e-6 or adjustment>.05:rejected+=1;continue
        rows.append({'date':joined.iloc[i].date,'adjustment':max(0.,adjustment),'rounding_clip':adjustment<0,'observed_index_wedge':True})
    return rows,{'status':'historical_exploratory','rows':len(rows),'excluded_unaligned_or_outlier_pairs':rejected,
      'rounding_tolerance':2e-6,'interpretation':'observed daily index adjustment wedge, not issuer-level dividend points','historical_publication_audit':False}

def run(ledger,frames,calendar):
    from .path_research import block_paths
    rows,quality=history(frames);states=[]
    if not rows:return {'version':VERSION,'history_quality':quality,'states':states,'route_c_formal_enabled':False}
    tr=frames['TAIEX_TR'];p=frames['TAIEX'];base=str(p.iloc[-1].date);at=now();adjustments=[r for r in rows if r['date']<=base]
    tr=tr[tr.date<=base];logs=np.diff(np.log(tr.close.values))[-1260:]
    for h in [1,5,20]:
        key=f'{VERSION}:{base}:T{h}';state={'horizon':h,'status':'collecting_shadow','formal_enabled':False}
        try:
            targets=[calendar.advance(base,i) for i in range(1,h+1)]
            if at>=targets[0]+'T09:00:00+08:00':raise ValueError('first forecast session already started')
            if not ledger.has_key('route_c_shadow',key):
                paths=block_paths(logs,float(tr.iloc[-1].close),h,500,5,7319+h);gross=paths[:,1:]/paths[:,:-1]
                draws=seasonal_paths(adjustments,targets,500,7319+h+100);price=float(p.iloc[-1].close)*np.cumprod(gross*(1-draws),axis=1)
                endpoints=price[:,-1];no_adjustment=float(p.iloc[-1].close)*np.cumprod(gross,axis=1)[:,-1]
                rec={'model':VERSION,'symbol':'TAIEX','base_date':base,'base_price':float(p.iloc[-1].close),'horizon':h,'target_date':targets[-1],
                  'issued_at':at,'data_cutoff':max(max(p.retrieved_at),max(tr.retrieved_at)),'target_type':'official_daily_close',
                  'expected_price':float(endpoints.mean()),'p_up':float(np.mean(endpoints>float(p.iloc[-1].close))),
                  'endpoint_samples':endpoints.tolist(),'quantiles':dict(zip(['P01','P05','P10','P25','P50','P75','P90','P95','P99'],np.quantile(endpoints,[.01,.05,.1,.25,.5,.75,.9,.95,.99]).tolist())),
                  'estimated_adjustment_drag_points_mean':float(np.mean(no_adjustment-endpoints)),
                  'estimated_adjustment_drag_points_interval90':np.quantile(no_adjustment-endpoints,[.05,.95]).tolist(),
                  'known_announced_dividend_points':None,'future_adjustments':'seasonal resampling of observed index wedge; uncertain, not known issuer dividends',
                  'data_hash':digest([list(p.date),list(map(float,p.close)),list(map(float,tr.close)),VERSION]),
                  'research_type':'true_forward_shadow_unvalidated_route_c','promotion_allowed':False,'assumptions':['independent seasonal adjustment / TR draws','no full constituent-weight decomposition','finite historical support; unseen tails unknown']}
                ledger.append('route_c_shadow',key,rec)
            state['status']='shadow_saved'
        except ValueError as e:state.update(status='blocked',reason=str(e))
        states.append(state)
    for f in ledger.records('route_c_shadow'):
        if ledger.has_key('route_c_evaluation',f['_id']):continue
        actual=p[p.date==f['target_date']]
        if actual.empty:continue
        from .models import crps
        close=float(actual.iloc[-1].close)
        ledger.append('route_c_evaluation',f['_id'],{'forecast_id':f['_id'],'target_date':f['target_date'],'horizon':f['horizon'],'actual_close':close,
          'absolute_error_points':abs(f['expected_price']-close),'crps_points':crps(f['endpoint_samples'],close),'actual_price_record':actual.iloc[-1]['_id'],'verified_at':now()})
    return {'version':VERSION,'history_quality':quality,'states':states,'forecasts':ledger.records('route_c_shadow')[-3:],
      'evaluations':ledger.records('route_c_evaluation'),'route_c_formal_enabled':False,'known_dividend_points':None,
      'missing':['PIT constituent weights and shares','issuer-level unannounced dividend model','validated forward incremental value']}
