import pandas as pd
import pytest
from mel.intraday_paths import session_features

def test_first_touch_is_minute_interval_and_same_minute_order_is_unknown():
    bars=pd.DataFrame([{'minute':'2026-12-01 08:45:00+08:00','open':100,'high':100.4,'low':99.6,'close':100},
      {'minute':'2026-12-01 08:46:00+08:00','open':100,'high':101.2,'low':98.8,'close':101},
      {'minute':'2026-12-01 08:50:00+08:00','open':101,'high':102.2,'low':100,'close':102}])
    r=session_features(bars,prior_day_close=98)
    one=next(x for x in r['thresholds'] if x['threshold']==.01)
    assert one['up_first_minute']=='2026-12-01 08:46:00+08:00' and one['order']=='ambiguous_same_minute'
    two=next(x for x in r['thresholds'] if x['threshold']==.02)
    assert two['up_touched'] and not two['down_touched']
    assert r['gap_returns_excluded']==1 and r['open_gap_from_previous_day_close']==pytest.approx(100/98-1)

def test_no_previous_same_contract_close_stays_unknown_and_invalid_ohlc_rejected():
    b=pd.DataFrame([dict(minute='2026-12-01 08:45:00+08:00',open=100,high=100,low=100,close=100)])
    assert session_features(b)['open_gap_from_previous_day_close'] is None
    b['low']=101
    with pytest.raises(ValueError):session_features(b)
