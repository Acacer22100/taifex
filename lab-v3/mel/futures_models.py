"""Actual-contract daily-settlement shadows; no adjusted-series execution."""
from __future__ import annotations
from datetime import datetime
import pandas as pd
from .core import now,digest
from .models import empirical,crps

VERSION='actual-contract-empirical-v1'

def history_rows(ledger):
    months={}
    for m in ledger.records('futures_history_month'):months[(m['product'],m['year'],m['month'])]=m
    rows=[dict(r,source_record_id=m['_id'],available_at=m['retrieved_at']) for m in months.values() for r in m['rows']]
    if not rows:return pd.DataFrame()
    return pd.DataFrame(rows).drop_duplicates(['product','contract','date','session'],keep='last').sort_values(['product','contract','date','session'])

def eligible_target(base,target,expiry,issued):
    return target<expiry and datetime.fromisoformat(issued)<datetime.fromisoformat(target+'T08:45:00+08:00') and base<target

def run(ledger,calendar):
    frame=history_rows(ledger);at=now();states=[]
    if frame.empty:return {'status':'missing_contract_history','states':states,'forecasts':[]}
    frame=frame[(frame.session=='一般')&frame.contract.str.fullmatch(r'\d{6}')&frame.settlement.notna()&(frame.settlement>0)]
    for product in ['TX','MTX','TMF']:
        product_frame=frame[frame['product']==product]
        if product_frame.empty:states.append({'product':product,'status':'missing_history'});continue
        latest_date=product_frame.date.max()
        for contract in sorted(product_frame[product_frame.date==latest_date].contract.unique()):
            f=product_frame[product_frame.contract==contract].sort_values('date');base=f.iloc[-1]
            try:expiry=calendar.expiry(contract)
            except ValueError:continue
            for h in [1,5,20]:
                state={'product':product,'contract':contract,'horizon':h,'target_type':'official_daily_settlement','status':'blocked'}
                try:
                    target=calendar.advance(base.date,h)
                    if datetime.fromisoformat(at)>=datetime.fromisoformat(calendar.advance(base.date,1)+'T08:45:00+08:00'):raise ValueError('first future session already started')
                    if not eligible_target(base.date,target,expiry,at):raise ValueError('target at/after expiry or already started; final settlement requires separate model')
                    expected=calendar.expected_close_date(datetime.fromisoformat(at))
                    if base.date<expected:raise ValueError('stale contract settlement history')
                    key=f'{VERSION}:{product}:{contract}:{base.date}:T{h}'
                    if not ledger.has_key('futures_shadow',key):
                        result=empirical(f.settlement.values,h)
                        result.update(model=VERSION,product=product,contract=contract,base_date=base.date,base_price=float(base.settlement),horizon=h,
                          target_date=target,expiry=expiry,target_type='official_daily_settlement',issued_at=at,data_cutoff=max(f.available_at),
                          source_record_ids=sorted(set(f.source_record_id)),dataset_hash=digest([list(f.date),list(map(float,f.settlement))]),
                          research_type='true_forward_actual_contract_shadow',promotion_allowed=False,
                          limitations=['same real contract only; sparse maturity-dependent returns','daily settlement is not a tradable price','no final-settlement P claim','historical specification audit pending'])
                        ledger.append('futures_shadow',key,result)
                    state['status']='shadow_saved'
                except ValueError as e:state['reason']=str(e)
                states.append(state)
    for f in ledger.records('futures_shadow'):
        if ledger.has_key('futures_shadow_evaluation',f['_id']):continue
        matched=frame[(frame['product']==f['product'])&(frame.contract==f['contract'])&(frame.date==f['target_date'])]
        if matched.empty:continue
        actual=matched.iloc[-1];v=float(actual.settlement)
        ledger.append('futures_shadow_evaluation',f['_id'],{'forecast_id':f['_id'],'product':f['product'],'contract':f['contract'],'horizon':f['horizon'],
          'target_type':f['target_type'],'target_date':f['target_date'],'actual_daily_settlement':v,'source_record_id':actual.source_record_id,
          'absolute_error_points':abs(f['expected_price']-v),'crps_points':crps(f['endpoint_samples'],v),'verified_at':now()})
    # Monthly-anchor carry scenarios live separately in dividend_basis; no formal carry forecast.
    return {'version':VERSION,'states':states,'forecasts':ledger.records('futures_shadow')[-36:],'evaluations':ledger.records('futures_shadow_evaluation'),
      'adjusted_price_execution_enabled':False,'final_settlement_model_enabled':False,'carry_decomposition_status':'monthly-anchor assumed-rate scenarios in dividend_basis; formal carry model missing matched market rates, complete expected dividends and validation',
      'history_by_product':[{'product':p,'rows':len(g),'first':g.date.min(),'last':g.date.max(),'contracts':int(g.contract.nunique())} for p,g in frame.groupby('product')]}
