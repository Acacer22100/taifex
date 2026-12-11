from math import log1p
import pytest
from mel.rate_pricing import discount_from_simple,option_scenarios,carry_scenarios
from mel.derivatives import option_price

def rates():return {'taibor_rates':{'_id':'rate-fixture','retrieved_at':'2026-12-01T18:00:00+08:00','rows':[{'Date':'2026-12-01','tenor_percent':{'30':1.4}}]}}

def test_observed_credit_rate_scenario_recovers_vol_and_keeps_original_zero_rate_fields():
    t=30/365-15/(24*60*365);r=log1p(.014*t)/t;chain=[]
    for k in [95.,100.,105.]:
        for kind in ['C','P']:
            p=option_price(100,k,t,r,.2,kind,model='Black76')
            chain.append({'date':'2026-12-01','expiry':'2026-12-31','contract':'202612','session':'一般','strike':k,'kind':kind,
              'bid':p-.00001,'ask':p+.00001,'quote_valid_for_research':True,'iv':.99,'source_record_id':'quote-fixture'})
    options={'chain':chain};report=option_scenarios(options,rates(),100,'2026-12-01T19:00:00+08:00')
    assert report['iv_rows']==6 and all(x['iv']==.99 for x in chain)
    for row in chain:
        s=row['observed_rate_scenario'];assert s['iv']==pytest.approx(.2,abs=1e-8)
        assert s['forward']==pytest.approx(100) and s['risk_free'] is False and s['executable'] is False
        assert s['discount_factor']==pytest.approx(1/(1+.014*t))

def test_unobserved_rate_is_not_backfilled_into_earlier_research_cutoff():
    chain=[{'date':'2026-12-01','expiry':'2026-12-31','contract':'202612','session':'一般','strike':100.,'kind':'C','bid':3.,'ask':4.,'quote_valid_for_research':True}]
    report=option_scenarios({'chain':chain},rates(),100,'2026-12-01T17:00:00+08:00')
    assert report['iv_rows']==0 and chain[0]['observed_rate_scenario']['status']=='unavailable'

def test_carry_uses_each_announced_exdate_and_keeps_unannounced_total_unknown():
    basis={'base_date':'2026-12-01','events':[{'code':'2330','ex_date':'2026-12-11','eligible_cash_event':True,'cash_points_estimate':5.}],
      'contracts':[{'date':'2026-12-01','product':'TX','contract':'202612','expiry':'2026-12-31','session':'一般','spot_close':100.,'daily_settlement':101.,'basis_points':1.,'rate_scenarios':[{}],'eligible_events':1,'priced_events':1}]}
    r=carry_scenarios(basis,rates(),'2026-12-01T19:00:00+08:00')[0];df=1/(1+.014*30/365)
    expected=5/(1+.014*10/365)/df
    assert r['announced_dividend_future_value_points']==pytest.approx(expected)
    assert r['residual_points']==pytest.approx(1-100*(1/df-1)+expected)
    assert r['total_expected_dividend_points'] is None and not r['executable']

def test_invalid_discount_domain_is_rejected():
    with pytest.raises(ValueError):discount_from_simple(-2,1)

@pytest.mark.parametrize('dataset,base,expiry,reason',[
    ({},'2026-12-01','2026-12-31','rate_source_missing'),
    (rates(),'2026-12-15','2026-12-31','stale_rate'),
    (rates(),'2026-12-01','2026-12-05','no_bracketing_tenors'),
    (rates(),'2026-12-01','2028-01-01','no_bracketing_tenors'),
])
def test_missing_stale_or_unbracketed_reference_does_not_become_zero(dataset,base,expiry,reason):
    from mel.rate_pricing import choose_reference
    r=choose_reference(dataset,base,expiry,'2026-12-15T19:00:00+08:00')
    assert r['annual_rate'] is None
    assert r['attempts'][0]['reason']==reason

def test_quote_observed_after_cutoff_is_unavailable():
    row={'date':'2026-12-01','expiry':'2026-12-31','contract':'202612','session':'一般','strike':100.,'kind':'C',
      'bid':3.,'ask':4.,'quote_valid_for_research':True,'first_observed_at':'2026-12-01T20:00:00+08:00'}
    option_scenarios({'chain':[row]},rates(),100,'2026-12-01T19:00:00+08:00')
    assert row['observed_rate_scenario']['reason']=='quote_not_yet_observed'
