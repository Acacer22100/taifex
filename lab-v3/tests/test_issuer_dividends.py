"""Unknown dividends remain unknown; synthetic issuer windows are research fixtures."""
from mel.issuer_dividends import issuer_scenarios

def fixture():
    history=[{'Date':f'{y}-12-15','code':'2330','cash':5.,'action':'息'} for y in range(2019,2026)]
    companies=[{'code':'2330','name':'fixture','listing_date':'2000-01-01'},
      {'code':'2317','name':'new fixture','listing_date':'2025-01-01'}]
    return history,companies

def test_partial_component_never_claims_full_dividend_total_or_models_new_issuer():
    h,c=fixture();r=issuer_scenarios(h,c,{'2330':2.,'2317':1.},'2026-12-09','2026-12-16',[])
    assert r['modeled_issuers']==1 and r['total_expected_dividend_points'] is None
    assert all(s['additional_component_points']==10 for s in r['samples'])
    assert r['unmodeled_issuers'][0]['code']=='2317'

def test_known_exdate_is_not_double_counted_and_mixed_cash_is_not_imputed_zero():
    h,c=fixture();announced=[{'code':'2330','ex_date':'2026-12-16'}]
    r=issuer_scenarios(h,c,{'2330':2.},'2026-12-09','2026-12-16',announced)
    assert all(s['additional_component_points']==0 for s in r['samples'])
    h=[dict(x,cash=None,action='權息') for x in h]
    r=issuer_scenarios(h,c,{'2330':2.},'2026-12-09','2026-12-16',[])
    assert r['modeled_issuers']==0

def test_evaluation_requires_end_of_window_coverage_and_known_actual_cash():
    from mel.issuer_dividends import evaluation_ready
    pred={'start_date':'2026-12-09','target_date':'2026-12-16','issuer_coefficients':{'2330':2.}}
    ds={'exdiv_history_2026':{'metadata':{'coverage_end':'2026-12-15'}}}
    assert evaluation_ready(pred,ds,[])[0] is False
    ds['exdiv_history_2026']['metadata']['coverage_end']='2026-12-16'
    assert evaluation_ready(pred,ds,[])[0] is True
    mixed=[{'Date':'2026-12-16','code':'2330','action':'權息','cash':None}]
    assert evaluation_ready(pred,ds,mixed)[0] is False
