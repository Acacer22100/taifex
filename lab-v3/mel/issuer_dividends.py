"""Issuer-level seasonal cash candidates; forward-only, partial and unvalidated."""
from __future__ import annotations
from datetime import date,datetime,timedelta
import calendar
import numpy as np
from .core import now,num,digest

VERSION='issuer-seasonal-cash-shadow-v1'

def move_year(d,year):
    value=date.fromisoformat(d)
    return date(year,value.month,min(value.day,calendar.monthrange(year,value.month)[1]))

def evaluation_ready(pred,datasets,history):
    """A morning snapshot cannot prove the final target day's cash events."""
    start=date.fromisoformat(pred['start_date']);end=date.fromisoformat(pred['target_date'])
    for year in range(start.year,end.year+1):
        ds=datasets.get(f'exdiv_history_{year}',{});needed=min(end,date(year,12,31)).isoformat()
        if ds.get('metadata',{}).get('coverage_end','')<needed:return False,'history_not_queried_through_target'
    for event in history:
        if event['code'] not in pred['issuer_coefficients'] or not pred['start_date']<event['Date']<=pred['target_date']:continue
        if event.get('cash') is None and '息' in event.get('action',''):return False,'actual_mixed_action_cash_unknown'
    return True,None

def issuer_scenarios(history,companies,coefficients,start,end,announced,min_years=3):
    start=date.fromisoformat(start);end=date.fromisoformat(end);years=sorted({int(r['Date'][:4]) for r in history})
    index={}
    for row in history:index.setdefault(row['code'],[]).append(row)
    expected=[];unmodeled=[];samples={y:0. for y in years if y<start.year};coeffs={};coverage={y:0 for y in samples}
    for company in companies:
        code=company['code'];coefficient=coefficients.get(code);listed=company.get('listing_date')
        if coefficient is None or not listed:unmodeled.append({'code':code,'reason':'coefficient_or_listing_date_missing'});continue
        observations={}
        for year in samples:
            left=move_year(start.isoformat(),year);right=move_year(end.isoformat(),year+end.year-start.year)
            if date.fromisoformat(listed)>left or not all(y in years for y in range(left.year,right.year+1)):continue
            # The whole historical window must end before the current forecast.
            if right>=start:continue
            if any(left<date.fromisoformat(e['Date'])<=right and e.get('cash') is None and '息' in e.get('action','') for e in index.get(code,[])):
                continue  # A mixed action with unknown cash is not a zero payment.
            cash=0.
            for event in index.get(code,[]):
                if event.get('cash') is None:continue
                ex=date.fromisoformat(event['Date'])
                if not left<ex<=right:continue
                projected=move_year(event['Date'],start.year+ex.year-year)
                # Current announcements are already counted by dividend_basis;
                # do not forecast the same seasonal payment a second time.
                if any(abs((projected-date.fromisoformat(e['ex_date'])).days)<=21 for e in announced if e['code']==code):continue
                cash+=event['cash']
            observations[year]=cash*coefficient
        if len(observations)<min_years:unmodeled.append({'code':code,'reason':'fewer_than_three_complete_historical_windows'});continue
        coeffs[code]=coefficient
        values=list(observations.values())
        expected.append({'code':code,'name':company.get('name'),'complete_windows':len(values),
          'mean_additional_points':float(np.mean(values)),'positive_frequency':sum(v>0 for v in values)/len(values),
          'empirical_min_points':float(min(values)),'empirical_max_points':float(max(values))})
        for year,value in observations.items():samples[year]+=value;coverage[year]+=1
    # Years have different listed universes. Keep the coverage for each scenario.
    return {'modeled_issuers':len(expected),'unmodeled_issuers':unmodeled,'issuer_coefficients':coeffs,
      'samples':[{'historical_origin_year':y,'additional_component_points':v,'listed_issuer_coverage':coverage[y]} for y,v in samples.items()],
      'top_issuers':sorted(expected,key=lambda r:r['mean_additional_points'],reverse=True)[:20],
      'total_expected_dividend_points':None,'missing_component_points':None}

def run(ledger,datasets,frames,futures,dividend_basis,at=None):
    at=at or now();start=max(at[:10],str(frames['TAIEX'].iloc[-1]['date'])) if 'TAIEX' in frames else at[:10]
    cutoff=datetime.fromisoformat(at)
    datasets={k:v for k,v in datasets.items() if v.get('retrieved_at') and datetime.fromisoformat(v['retrieved_at'])<=cutoff}
    history=[r for key,ds in datasets.items() if key.startswith('exdiv_history_') and ds.get('retrieved_at','')<=at for r in ds['rows']]
    anchor=datasets.get('index_dividend_anchor',{});companies=datasets.get('company_shares',{}).get('rows',[])
    members={r['Code'] for r in anchor.get('rows',[])};companies=[r for r in companies if r['code'] in members]
    coefficient={e['code']:e['points_per_cash_unit'] for e in dividend_basis.get('events',[]) if e.get('points_per_cash_unit') is not None}
    index=num(anchor.get('metadata',{}).get('index_close'))
    if index:
        coefficient.update({r['Code']:index*r['weight']/r['close'] for r in anchor.get('rows',[]) if r.get('close') and r['close']>0})
    announced=[e for e in dividend_basis.get('events',[]) if e['eligible_cash_event'] and e['ex_date']>start]
    refs={k:v.get('_id') for k,v in datasets.items() if k.startswith('exdiv_history_') or k in ['company_shares','index_dividend_anchor','dividends']}
    states=[]
    targets=sorted({(f['contract'],f['expiry']) for f in futures if f['product']=='TX' and f['session']=='一般' and len(f['contract'])==6 and f.get('expiry') and f['expiry']>start})[:3]
    for contract,end in targets:
        key=digest([VERSION,start,end,refs]);old=ledger.has_key('issuer_dividend_shadow',key)
        if not old:
            if not history or not companies or not coefficient:
                states.append({'contract':contract,'status':'blocked','reason':'historical_cash_or_current_coefficients_missing'});continue
            result=issuer_scenarios(history,companies,coefficient,start,end,announced)
            if not result['modeled_issuers']:
                states.append({'contract':contract,'status':'blocked','reason':'no_issuer_has_three_complete_windows'});continue
            ledger.append('issuer_dividend_shadow',key,dict(result,version=VERSION,contract=contract,start_date=start,target_date=end,
              issued_at=at,source_record_ids=refs,excluded_current_announcements=announced,
              research_type='true_forward_shadow_unvalidated_partial_dividend_component',promotion_allowed=False,
              method='issuer historical same-season cash windows; exclude +/-21d around current announced ex-dates; frozen monthly coefficients'))
        states.append({'contract':contract,'status':'shadow_saved','formal':False})
    base=str(frames['TAIEX'].iloc[-1]['date']) if 'TAIEX' in frames else None
    for pred in ledger.records('issuer_dividend_shadow'):
        if not base or pred['target_date']>base or ledger.has_key('issuer_dividend_evaluation',pred['_id']):continue
        ready,reason=evaluation_ready(pred,datasets,history)
        if not ready:
            ledger.append('issuer_dividend_evaluation_block',pred['_id'],{'forecast_id':pred['_id'],'at':at,'reason':reason});continue
        coeff=pred['issuer_coefficients'];actual=0.
        for event in history:
            if event['code'] not in coeff or event.get('cash') is None or not pred['start_date']<event['Date']<=pred['target_date']:continue
            if any(e['code']==event['code'] and abs((date.fromisoformat(event['Date'])-date.fromisoformat(e['ex_date'])).days)<=21 for e in pred['excluded_current_announcements']):continue
            actual+=event['cash']*coeff[event['code']]
        estimate=float(np.mean([s['additional_component_points'] for s in pred['samples']]))
        ledger.append('issuer_dividend_evaluation',pred['_id'],{'forecast_id':pred['_id'],'verified_at':at,
          'target_date':pred['target_date'],'actual_modeled_component_points':actual,'estimate_points':estimate,
          'absolute_error':abs(estimate-actual),'full_total_dividend_validation':False})
    forecasts=[]
    for pred in ledger.records('issuer_dividend_shadow')[-9:]:
        row={k:v for k,v in pred.items() if k not in ['issuer_coefficients','excluded_current_announcements','unmodeled_issuers']}
        row['unmodeled_issuer_count']=len(pred['unmodeled_issuers']);forecasts.append(row)
    return {'version':VERSION,'at':at,'historical_rows':len(history),'history_years':sorted({r['Date'][:4] for r in history}),
      'states':states,'forecasts':forecasts,'evaluations':ledger.records('issuer_dividend_evaluation'),
      'formal_enabled':False,'limitations':['未公告股利的逐公司季節性研究候選，尚未驗證優勢',
        '不在已公告日期附近的同季歷史現金作額外部分估計；不是完整未來股利總額',
        '資料為現在取得的歷史版本，存在存續偏差；不作正式歷史回測結論',
        '不足三個完整歷史視窗、缺係數或上市日期者保持未建模；未知部分不當零',
        '歷史情境年份的上市公司涵蓋率不同；有限情境不代表完整尾端']}
