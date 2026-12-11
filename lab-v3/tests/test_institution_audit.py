from mel.institution_audit import calendar_check

def test_special_closure_and_missing_data_stay_distinct_candidates():
    rows=[{'Date':'2026-12-01','label':'開始交易日'},{'Date':'2026-12-02','label':'休市'}]
    r=calendar_check(2026,rows,['2026-12-01','2026-12-02','2026-12-04'])
    assert r['calendar_missing_dates']==['2026-12-02']
    assert r['calendar_only_dates']==['2026-12-03'] and not r['special_closures_certified']

def test_missing_year_is_not_assumed_weekday_calendar():
    r=calendar_check(2019,[],['2019-01-02'])
    assert r['status']=='calendar_missing'
