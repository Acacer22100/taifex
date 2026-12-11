import pytest
from mel.corporate_audit import monthly_rows,share_changes

def test_official_no_close_with_nonzero_shares_is_preserved():
    j={'stat':'OK','fields':['日期','成交股數','收盤價'],'data':[['115/11/27','1000','31.90'],['115/11/30','274','--']]}
    rows=monthly_rows(j,'1423','2026-11')
    assert rows[1]['close'] is None and rows[1]['volume_shares']==274 and rows[1]['raw_close']=='--'
    with pytest.raises(ValueError):monthly_rows(j,'1423','2026-10')

def test_share_change_has_observation_interval_but_no_certified_effective_date():
    def ds(shares,at,identity):return {'_id':identity,'retrieved_at':at,'rows':[{'code':'2330','Date':at[:10],'ordinary_shares':shares}]}
    changes=share_changes([ds(100,'2026-12-01T18:00:00+08:00','a'),ds(100,'2026-12-02T18:00:00+08:00','b'),ds(110,'2026-12-03T18:00:00+08:00','c')])
    assert len(changes)==1 and changes[0]['change']==10
    assert changes[0]['before_source_id']=='b' and changes[0]['effective_date'] is None
