import pytest
from mel.full_audit import compare_day,normalize_futures

def keyrow(**more):
    return dict({'family':'futures','trade_date':'2026-12-10','product':'TX','contract':'202612','kind':'','strike':0.,'session':'一般',
      'open':100.,'high':104.,'low':98.,'close':102.,'volume':10.},**more)

def test_all_series_including_missing_and_inactive_are_audited():
    ticks=[keyrow(),keyrow(contract='202701',volume=3.)]
    official=[keyrow(volume=12.),keyrow(contract='202702',volume=2.),keyrow(contract='202703',volume=0.,open=None,high=None,low=None,close=None)]
    blocks=[{'Date':'2026-12-10','product':'TX','contract':'202612','kind':'','strike':0.,'session':'一般','volume':2.}]
    r=compare_day(ticks,official,blocks,'2026-12-10')
    assert len(r)==4
    assert next(x for x in r if x['contract']=='202612')['volume_status']=='matched_after_block_exclusion'
    assert next(x for x in r if x['contract']=='202701')['volume_status']=='official_series_missing'
    assert next(x for x in r if x['contract']=='202702')['volume_status']=='tick_series_missing'
    assert next(x for x in r if x['contract']=='202703')['volume_status']=='official_zero_regular_volume'

def test_ohlc_differences_are_visible_and_missing_values_are_not_zero_imputed():
    r=compare_day([keyrow()],[keyrow(open=101.,high=105.,close=None)],[],'2026-12-10')[0]
    assert r['open_status']=='different_source_order_or_rule_unverified'
    assert r['high_status']=='different_requires_review'
    assert r['close_status']=='official_value_missing'
    assert r['close_difference'] is None

def test_duplicate_official_series_is_rejected():
    with pytest.raises(ValueError,match='duplicate'):compare_day([keyrow()],[keyrow(),keyrow()],[],'2026-12-10')

def test_volume_includes_spread_legs_but_price_audit_uses_separate_single_book():
    row=keyrow(high=999.,outright_open=100.,outright_high=104.,outright_low=98.,outright_close=102.,outright_volume=7.)
    result=compare_day([row],[keyrow()],[],'2026-12-10')[0]
    assert result['volume_status']=='matched' and result['high_status']=='matched'
    assert result['price_basis']=='single book only' and not result['review_required']

def test_complete_report_is_cached_and_serializes_missing_values(tmp_path,monkeypatch):
    import mel.full_audit as audit
    from mel.core import Ledger
    from mel.domains import save_dataset
    from mel.calendar import Calendar
    from mel.intraday import VERSION
    monkeypatch.setattr(audit,'ROOT',tmp_path);db=Ledger(tmp_path/'fixture.sqlite')
    at='2026-12-10T19:00:00+08:00';date='2026-12-10'
    option=keyrow(family='options',product='TXO',kind='C',strike=100.)
    for family,rows in [('futures',[keyrow()]),('options',[option])]:
        db.append('intraday_archive',family,{'family':family,'trade_date':date,'available_at':at,'version':VERSION,'summary':rows})
    official=[keyrow(close=None),keyrow(product='MTX',volume=0.),keyrow(product='TMF',volume=0.)]
    for key,rows in zip(audit.source_keys(date),[[official[0]],[official[1]],[official[2]],[option],[]]):
        save_dataset(db,key,rows,at=at)
    cal=Calendar([{'year':2026,'data':{'stat':'OK','data':[['2026-12-25','holiday']]}}])
    r=audit.report(db,cal,at)
    assert r['status']=='ready' and r['series_checked']==4 and r['review_series']==1
    assert r['review_sample'][0]['close_difference'] is None
    assert not r['all_series_matched']
    audit.report(db,cal,at)
    assert len(db.records('full_audit_result'))==1
