import pytest
from mel.core import Ledger
from mel.publication import verify_prefix

def test_publication_accepts_only_a_verified_immutable_prefix(tmp_path):
    path=tmp_path/'ledger.sqlite';db=Ledger(path);db.append('fixture','a',{'x':1});old=db.verify();db.append('fixture','b',{'x':2});current=db.verify()
    local={'event_count':current['events'],'head':current['head']};remote={'event_count':old['events'],'head':old['head']}
    assert verify_prefix(path,local,remote)['canonical_prefix_verified']
    with pytest.raises(ValueError,match='prefix differs'):verify_prefix(path,local,dict(remote,head='wrong'))
    with pytest.raises(ValueError,match='newer'):verify_prefix(path,local,dict(remote,event_count=100))
    with pytest.raises(ValueError,match='local archive'):verify_prefix(path,dict(local,head='wrong'),remote)
