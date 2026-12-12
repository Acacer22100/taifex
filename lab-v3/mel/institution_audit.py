"""Calendar and settlement-rule diagnostics, with explicit historical version gaps."""
import json,re
from datetime import date,timedelta
from collections import Counter
from .core import ROOT,now,num,write_json
from .calendar import Calendar,calendar_row_is_closed

VERSION='institution-coverage-audit-v8'

def calendar_check(year,rows,actual_dates):
    actual=sorted(d for d in set(actual_dates) if d.startswith(str(year)))
    if not rows:return {'year':year,'status':'calendar_missing','actual_dates':len(actual),'calendar_missing_dates':actual,'calendar_only_dates':[]}
    closed={r['Date'] for r in rows if r.get('is_open') is False or ('is_open' not in r and calendar_row_is_closed(r['label'],r.get('notes',[]),r['Date']))}
    opened={r['Date'] for r in rows if r.get('is_open') is True}
    if closed&opened:raise ValueError('conflicting official open/closed evidence')
    if not actual:return {'year':year,'status':'no_observed_trade_dates','actual_dates':0,'calendar_missing_dates':[],'calendar_only_dates':[]}
    first=date.fromisoformat(actual[0]);last=date.fromisoformat(actual[-1]);expected=set();d=first
    while d<=last:
        if (d.weekday()<5 or d.isoformat() in opened) and d.isoformat() not in closed:expected.add(d.isoformat())
        d+=timedelta(days=1)
    return {'year':year,'status':'date_differences_require_review' if expected!=set(actual) else 'observed_date_range_matches',
      'actual_dates':len(actual),'compared_from':actual[0],'compared_to':actual[-1],
      'calendar_missing_dates':sorted(set(actual)-expected),'calendar_only_dates':sorted(expected-set(actual)),
      'special_closures_certified':False}

def run(ledger,datasets,frames,at=None):
    at=at or now();calendars={int(k.rsplit('_',1)[-1]):v for k,v in datasets.items() if k.startswith('calendar_audit_')}
    from .reviewed_history import load,closure_rows
    reviewed,evidence_errors=load(ROOT,at)
    def rows_for(year,market='TX'):return calendars.get(year,{}).get('rows',[])+closure_rows(reviewed,year,market)
    def annotated_check(year,actual,market):
        base=calendar_check(year,calendars.get(year,{}).get('rows',[]),actual)
        row=calendar_check(year,rows_for(year,market),actual) if calendars.get(year,{}).get('rows') else dict(base)
        row['annual_only_calendar_missing_dates']=base['calendar_missing_dates']
        row['annual_only_calendar_only_dates']=base['calendar_only_dates']
        row['reviewed_closure_dates']=[r['Date'] for r in closure_rows(reviewed,year,market)]
        row['reviewed_closure_sources']=[s for s in reviewed if s['kind']=='special_closure' and s['year']==year and market in s.get('markets',['TX','MTX','TMF','TXO'])]
        return row
    dates=set(frames.get('TAIEX',{}).get('date',[]));matrix=[]
    years=range(2006,int(at[:4])+2)
    for y in years:
        ds=calendars.get(y,{});row=annotated_check(y,dates,'TAIEX')
        row.update(source_id=ds.get('_id'),first_observed_at=ds.get('retrieved_at'),historical_vintage_verified=False)
        matrix.append(row)
    # Also compare actual day-session futures dates; do not infer missing
    # product years as pre-listing years without an official listing notice.
    future_dates={p:set() for p in ['TX','MTX','TMF']};month_sources={};native_contract_dates={}
    for rec in ledger.db.execute("SELECT id,payload FROM events WHERE kind='futures_history_month' ORDER BY seq"):
        ds=json.loads(rec['payload'])
        if ds.get('retrieved_at','')>at:continue
        p=ds.get('product')
        if p not in future_dates:continue
        month_sources[(p,ds['year'],ds['month'])]=(rec['id'],ds)
    for (p,y,m),(identity,ds) in month_sources.items():
        future_dates[p].update(r['date'] for r in ds['rows'] if r['session']=='一般' and (r.get('volume') or 0)>0)
        for r in ds['rows']:
            if r['session']=='一般' and (r.get('volume') or 0)>0:
                native_contract_dates.setdefault((p,r['contract']),set()).add(r['date'])
    future_matrix=[]
    for p,observed in future_dates.items():
        for y in years:
            row=annotated_check(y,observed,p)
            row.update(product=p,source_ids=[identity for (product,year,month),(identity,ds) in month_sources.items() if product==p and year==y])
            future_matrix.append(row)
    # Historical backcast diagnostic only; the formal forecast calendar is untouched.
    class AuditCalendar(Calendar):
        def is_open(self,d):
            iso=str(d)
            if iso in exceptional_opens:return True
            return super().is_open(d)
    exceptional_opens={r['Date'] for y in calendars for r in rows_for(y) if r.get('is_open') is True}
    cal=AuditCalendar([{'year':y,'data':{'stat':'OK','data':[[r['Date'],'開始交易日' if r.get('is_open') is True else r['label'],' '.join(map(str,r.get('notes',[])))] for r in rows_for(y)]}} for y in calendars])
    settlements=[]
    for key in ['future_final_history','option_final_history']:
        ds=datasets.get(key,{})
        for r in ds.get('rows',[]):
            row={'date':r['Date'],'contract':r['contract'],'kind':r['kind'],'source_id':ds['_id'],'historical_rule_certified':False}
            try:
                hypothetical=cal.expiry(r['contract']);row.update(current_rule_backcast_date=hypothetical,
                  status='current_rule_backcast_matches' if hypothetical==r['Date'] else 'historical_rule_or_calendar_difference')
            except ValueError:row.update(current_rule_backcast_date=None,status='calendar_or_contract_rule_unavailable')
            settlements.append(row)
    specs={}
    for r in ledger.records('official_spec'):
        if r['observed_at']<=at:specs[r['product']]=r
    products=json.loads((ROOT/'config/products.json').read_text('utf8'))['products'];versions=[]
    for p in products:
        r=specs.get(p['symbol'],{})
        versions.append({'product':p['symbol'],'current_config_multiplier':p['multiplier'],'url':p['source'],
          'observed_source_id':r.get('_id'),'observed_at':r.get('observed_at'),'historical_valid_from':r.get('historical_valid_from'),
          'historical_multiplier_certified':False,'historical_fee_schedule_certified':False,'historical_tax_history_certified':False})
    fees=datasets.get('official_fees',{});taxes=[]
    for r in fees.get('rows',[]):
        cells=r['official_cells'];tax=num(cells[-1]) if cells else None
        taxes.append({'product_label':r['product_label'],'observed_trade_tax_rate':tax if tax is not None and 0<=tax<.1 else None,
          'raw_cells':cells,'source_id':fees.get('_id'),'observed_at':fees.get('retrieved_at'),'effective_from':None,
          'fee_is_broker_commission':False,'rounding_and_expiry_tax_certified':False})
    counts=Counter((r['kind'],r['date'][:4],r['status']) for r in settlements)
    summary=[{'kind':k,'year':int(y),'status':s,'rows':n} for (k,y,s),n in sorted(counts.items())]
    write_json(ROOT/'reports/settlement-date-audit-detail.json',{'at':at,'rows':settlements})
    from .historical_rules import planned_calendar_audit,settlement_reform_2008
    from .historical_costs import boundary_audit
    from .index_sampling_history import audit as sampling_audit
    from .market_interruption_history import audit as interruption_audit
    from .sampling_transition_history import audit as transition_audit
    from .settlement_rounding_history import audit as rounding_audit
    result={'version':VERSION,'at':at,'calendar_matrix':matrix,'futures_calendar_matrix':future_matrix,'product_versions':versions,'observed_fees_and_taxes':taxes,
      'planned_calendar_audit':planned_calendar_audit(reviewed,future_dates),
      'settlement_reform_2008':settlement_reform_2008(reviewed,datasets,future_dates,native_contract_dates),
      'historical_cost_boundary':boundary_audit(reviewed,month_sources),
      'index_sampling_history':sampling_audit(reviewed,datasets,native_contract_dates),
      'market_interruption_history':interruption_audit(reviewed),
      'sampling_transition_history':transition_audit(reviewed,datasets,native_contract_dates),
      'settlement_rounding_history':rounding_audit(reviewed),
      'reviewed_history_sources':reviewed,'reviewed_history_errors':evidence_errors,
      'settlement_date_summary':summary,'settlement_rows_checked':len(settlements),
      'settlement_difference_sample':[r for r in settlements if r['status']=='historical_rule_or_calendar_difference'][:30],
      'detail_path':'reports/settlement-date-audit-detail.json','full_historical_audit_passed':False,
      'limitations':['年度表為目前觀測版本，非歷史當時發布版本；比對只及有實際價格的起訖範圍',
        '年度原表與臨時休市覆核結果分列；僅使用雜湊吻合且已取得的官方證據，不宣稱所有特殊休市已齊',
        '當前到期規則回推僅供找差異，不認證歷史星期、順延或商品上市制度',
        '日結算、最後結算與收盤不同；未用收盤價格替代最後結算',
        '現行規格與費稅觀測不回填生效日；仍缺歷史乘數、稅率沿革、捨入與券商費用證據']}
    write_json(ROOT/'reports/institution-audit.json',result);return result
