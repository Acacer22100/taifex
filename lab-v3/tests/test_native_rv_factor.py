import pytest
from mel.core import Ledger
from mel.calendar import Calendar
from mel.factors import compute

@pytest.mark.parametrize('native',[.01,None])
def test_rv_factor_uses_native_book_without_falling_back_to_attributed_legs(tmp_path,native):
    db=Ledger(tmp_path/'fixture.sqlite')
    summary={'product':'TX','contract':'202612','session':'一般','adjacent_minute_rv':.9}
    if native is not None:summary['outright_adjacent_minute_rv']=native
    db.append('intraday_archive','fixture',{'family':'futures','trade_date':'2026-12-07','available_at':'2026-12-08T10:00:00+08:00','summary':[summary]})
    r=compute(db,{}, {},Calendar([]),cutoff='2026-12-08T12:00:00+08:00')
    factor=next(f for f in r['factors'] if f['factor_id']=='tx_adjacent_minute_rv_single_book')
    assert factor['value']==native and factor['eligible_for_model']==(native is not None)
    assert all(f['factor_id']!='tx_adjacent_minute_rv' for f in r['factors'])
