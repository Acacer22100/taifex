from mel.historical_rules import planned_calendar_audit,settlement_reform_2008
from mel.reviewed_history import load,annual_calendars
from mel.core import ROOT


def reviewed():
    sources,errors=load(ROOT,'2100-01-01T00:00:00+08:00')
    assert not errors
    return sources


def test_plan_is_not_actual_trading_and_later_official_suspension_stays_separate():
    rows=planned_calendar_audit(reviewed(),{'TX':{'2016-10-25','2016-10-31'}})
    r=next(r for r in rows if r['product']=='TX' and r['date']=='2016-09-28')
    assert r['planned_open'] and not r['observed_trade']
    assert r['status']=='planned_open_later_suspended'
    assert r['plan_source_id']=='adjustment2016' and r['later_closure_source_ids']==['closure7407']
    assert not r['historical_availability_certified']
    assert next(r for r in rows if r['product']=='TX' and r['date']=='2016-10-25')['status']=='planned_open_observed'


def test_calendar_colors_distinguish_expiry_from_closure_and_work_label_alone_is_not_open():
    sources=reviewed();cal=annual_calendars(sources)
    opened={r['Date'] for r in cal[2016]['rows'] if r['is_open']}
    closed={r['Date'] for r in cal[2016]['rows'] if not r['is_open']}
    assert opened=={'2016-01-30','2016-06-04','2016-09-10'}
    assert {'2016-02-04','2016-02-05'}<=closed
    assert '2016-01-20' not in closed  # Green index expiry cell.
    assert '2016-02-24' not in closed  # Yellow gold expiry cell.
    assert '2016-09-28' not in closed  # Planned white cell; later closure separate.
    supplement=[s for s in sources if s['id']=='lny2016']
    assert annual_calendars(supplement)=={}  # Workday text never creates a calendar.


def test_2008_boundary_corrects_three_same_day_backcasts_without_claiming_price_recalculation():
    datasets={}
    for kind,key in [('future','future_final_history'),('option','option_final_history')]:
        datasets[key]={'_id':key,'rows':[{'contract':c,'Date':d,'product':'TXO' if kind=='option' else 'TAIEX_future_index','final_settlement':v} for c,d,v in [('200811','2008-11-20',4127),('200812','2008-12-17',4667)]]}
    native={(p,c):{d} for p in ['TX','MTX'] for c,d in [('200811','2008-11-19'),('200812','2008-12-17')]}
    r=settlement_reform_2008(reviewed(),datasets,{'TX':{'2008-11-19','2008-11-20','2008-12-17'}},native)
    assert r['effective_date']=='2008-11-21' and r['first_revised_final_price_contract']=='200812'
    assert r['settlement_dates_matched']==6 and r['native_last_trade_dates_matched']==4
    assert sum(x['current_same_day_backcast_matches'] for x in r['rows'])==3
    assert all(not x['price_recalculated'] and not x['cutoff_observed'] for x in r['rows'])
    assert all(x['last_trade_date_matches'] is None for x in r['rows'] if x['product']=='TXO')
    assert not r['historical_price_recalculation_certified'] and not r['all_products_and_versions_certified']


def test_missing_attachment_result_or_native_trade_evidence_never_passes():
    r=settlement_reform_2008([],{}, {}, {})
    assert not r['rows'] and r['source_id'] is None
    r=settlement_reform_2008(reviewed(),{}, {}, {})
    assert r['settlement_dates_matched']==r['native_last_trade_dates_matched']==0
    assert all(x['observed_last_trade_date'] is None for x in r['rows'])
