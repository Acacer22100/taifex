import pytest
from mel.core import ROOT
from mel.reviewed_history import load,annual_calendars,closure_rows
from mel.historical_costs import fee_component,equity_tax_version,boundary_audit


def reviewed():
    sources,errors=load(ROOT,'2100-01-01T00:00:00+08:00');assert not errors
    return sources


def test_exchange_fee_boundary_is_per_product_per_purpose_not_three_fees_for_every_close():
    sources=reviewed()
    expected={'TX':([14.4,9.6,9.6],[12,8,8]),'MTX':([9,6,6],[7.5,5,5])}
    for product,(before,after) in expected.items():
        for d,values in [('2013-03-29',before),('2013-04-01',after)]:
            for purpose,value in zip(['transaction','clearing','delivery'],values):
                r=fee_component(sources,product,d,purpose)
                assert r['value_twd']==value and not r['broker_commission']
                assert not r['automatically_added_to_a_close']
    assert fee_component(sources,'TXO','2013-04-01','transaction') is None
    assert fee_component(sources,'TX','2026-12-11','transaction') is None
    assert fee_component(sources,'TX','2013-04-01','all_fees') is None


def test_tax_rate_boundary_uses_contract_amount_per_side_and_retains_missing_approval():
    sources=reviewed();old=equity_tax_version(sources,'TX','2013-03-29');new=equity_tax_version(sources,'TX','2013-04-01')
    assert (old['rate'],new['rate'])==(.00004,.00002)
    assert (old['tax_twd_per_million_contract_amount_per_side'],new['tax_twd_per_million_contract_amount_per_side'])==(40,20)
    assert not old['original_approval_obtained'] and not new['original_approval_obtained']
    assert not new['actual_tax_paid_known'] and not new['historical_availability_certified']
    assert equity_tax_version(sources,'TXO','2013-04-01') is None
    assert equity_tax_version(sources,'TX','2013-04-01','delivery') is None


def test_identical_tax_numbers_do_not_collapse_legally_distinct_versions():
    sources=reviewed();vs=[equity_tax_version(sources,'MTX',d) for d in ['2015-12-31','2016-01-01','2018-12-31','2019-01-01']]
    assert [v['id'] for v in vs]==['equity_tax_2013','equity_tax_2016','equity_tax_2016','equity_tax_2019']
    assert all(v['rate']==.00002 for v in vs)
    assert equity_tax_version(sources,'TX','2019-01-02') is None
    assert equity_tax_version(sources,'TX','2005-12-31') is None
    assert equity_tax_version(sources,'TX','2008-10-05')['rate']==.00010
    assert equity_tax_version(sources,'TX','2008-10-06')['rate']==.00004


def test_missing_fee_or_government_tax_evidence_never_becomes_zero_cost():
    sources=reviewed()
    assert fee_component([], 'TX','2013-04-01','transaction') is None
    assert equity_tax_version([s for s in sources if s['id']!='taxbook2015'],'TX','2013-04-01') is None
    r=boundary_audit(sources,{})
    assert r['observed_trade_rows']==0 and all(x['status']=='evidence_missing' for x in r['boundary_rows'])
    assert all(x['aggregate_customer_cost'] is None and x['actual_tax_paid'] is None for x in r['boundary_rows'])
    assert not r['full_historical_costs_certified'] and not r['original_2008_2013_tax_approvals_obtained']
    rejected=boundary_audit([], {})
    assert all(v['rate'] is None and not v['evidence_available'] for v in rejected['tax_versions'])


def test_earlier_reference_calendars_keep_saturdays_and_do_not_close_weekly_triangle_dates():
    c=annual_calendars(reviewed())
    opens=lambda y:{r['Date'] for r in c[y]['rows'] if r['is_open']}
    assert opens(2012)=={'2012-02-04','2012-03-03','2012-12-22'}
    assert opens(2013)=={'2013-02-23','2013-09-14'}
    assert opens(2014)=={'2014-12-27'}
    closed={r['Date'] for r in c[2012]['rows'] if not r['is_open']}
    assert not closed & {'2012-11-28','2012-12-05','2012-12-12','2012-12-26'}


def test_2013_original_closure_postpones_monthly_expiry_without_rewriting_annual_plan():
    from mel.calendar import Calendar
    sources=reviewed();annual=annual_calendars(sources)[2013]['rows']
    make=lambda rows:Calendar([{'year':2013,'data':{'stat':'OK','data':[[r['Date'],'開始交易日' if r['is_open'] else r['label']] for r in rows]}}])
    assert make(annual).expiry('201308')=='2013-08-21'
    amended=annual+closure_rows(sources,2013,'TX')
    assert make(amended).expiry('201308')=='2013-08-22'
    assert next(s for s in sources if s['id']=='closure4888')['stated_publication_date']=='2013-08-20'
