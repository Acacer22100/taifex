"""Synthetic public-source fixtures; none are published as market observations."""
import pytest
from mel.free_official import parse_shares,parse_money_rates,parse_exdiv_history,reference_rate

def test_share_snapshot_keeps_private_shares_and_never_certifies_index_membership():
    rows=parse_shares([{'出表日期':'1151208','公司代號':'2330','公司名稱':'fixture',
      '上市日期':'19940905','已發行普通股數或TDR原股發行股數':'1,000','私募股數':'100','特別股':'20'}])
    assert rows[0]['ordinary_shares']==1000 and rows[0]['private_shares']==100
    assert rows[0]['index_effective_shares'] is None
    assert rows[0]['Date']=='2026-12-08'
    with pytest.raises(ValueError):parse_shares([{'公司代號':'2330'}])

def test_money_rate_missing_tenor_never_becomes_zero_or_risk_free_curve():
    text='"日","隔夜-加權平均-原始值(%)","1週-加權平均-原始值(%)","1個月-最高-原始值(%)","1個月-最低-原始值(%)"\n"20261208","0.8","1.2","-","-"\n'
    rows=parse_money_rates(text)
    assert rows[0]['overnight_percent']==.8 and rows[0]['one_week_percent']==1.2
    ds={'retrieved_at':'2026-12-09T10:00:00+08:00','rows':rows}
    assert reference_rate(ds,'2026-12-09','2026-12-16','2026-12-09T11:00:00+08:00')['annual_rate']==.012
    assert reference_rate(ds,'2026-12-09','2027-01-09','2026-12-09T11:00:00+08:00')['annual_rate'] is None
    assert reference_rate(ds,'2026-12-09','2026-12-16','2026-12-09T09:00:00+08:00')['annual_rate'] is None

def test_historical_mixed_action_never_invents_pure_cash():
    j={'stat':'OK','fields':['資料日期','股票代號','股票名稱','權值+息值','權/息'],
      'data':[['114年12月10日','2330','fixture','5.0','息'],['114年12月11日','2317','fixture','6.0','權息']]}
    rows=parse_exdiv_history(j,2025)
    assert rows[0]['cash']==5 and rows[1]['cash'] is None
    assert all(not r['historical_publication_verified'] for r in rows)

def test_taibor_csv_uses_fixing_history_not_individual_bank_quotes():
    from mel.free_official import parse_taibor_text
    rows=parse_taibor_text('日期,一星期,二星期,一個月,二個月,三個月,六個月,九個月,一年期\n08DEC26,1.38,1.47,1.60,1.63,1.68,1.71,1.78,1.89\n')
    assert rows[0]['Date']=='2026-12-08' and rows[0]['tenor_percent']['30']==1.6
    ds={'retrieved_at':'2026-12-09T10:00:00+08:00','rows':rows}
    r=reference_rate(ds,'2026-12-08','2026-12-18','2026-12-09T11:00:00+08:00')
    assert r['bracket_days']==[7,14] and r['annual_rate']==pytest.approx(.0138+(.0147-.0138)*3/7)
    assert not r['risk_free']

def test_cbc_month_markers_are_quarantined_and_stale_references_are_blocked():
    issues=[]
    rows=parse_money_rates('日,隔夜-加權平均-原始值(%)\n20251000,1.3\n20251030,1.4\n',issues)
    assert len(rows)==1 and issues[0]['reason']=='month_period_marker_no_daily_date'
    result=reference_rate({'rows':rows,'retrieved_at':'2026-12-09T10:00:00+08:00'},'2026-12-08','2026-12-09','2026-12-09T11:00:00+08:00')
    assert result['annual_rate'] is None and result['reason']=='stale_rate'

def test_empty_block_report_date_remains_distinct_and_block_volume_is_one_sided(tmp_path):
    from mel.core import Ledger
    from mel.domains import save_dataset
    from mel.free_official import parse_block_daily
    header='交易日期,契約,到期月份(週別),履約價格,買/賣權,成交數量,最高成交價,最低成交價,交易時段\n'
    rows=parse_block_daily(header+'2026/12/09,TX,202612,-,-,1200,38602,38500,一般\n','2026-12-09')
    assert rows[0]['volume']==1200
    db=Ledger(tmp_path/'blocks.sqlite')
    a=save_dataset(db,'block_trades_dated',[],metadata={'base_date':'2026-12-08'})
    b=save_dataset(db,'block_trades_dated',[],metadata={'base_date':'2026-12-09'})
    assert a!=b

def test_block_empty_html_requires_exact_official_message_and_utf8_decoding():
    from mel.free_official import parse_block_daily
    html='<!DOCTYPE HTML><html><script>alert("查無資料"); window.location.replace("dlProductOrderView");</script></html>'
    assert parse_block_daily(html.encode('utf8'),'2026-12-10')==[]
    with pytest.raises(ValueError):parse_block_daily(b'<!DOCTYPE HTML><html>service unavailable</html>','2026-12-10')

def test_large_raw_backfill_is_partitioned_and_manifest_remains_verifiable(tmp_path,monkeypatch):
    import gzip,hashlib,json,os,zipfile
    import mel.core as core
    monkeypatch.setattr(core,'ROOT',tmp_path);monkeypatch.setattr(core,'RAW_ARCHIVE_MAX_BYTES',1100)
    raw=tmp_path/'data/raw';raw.mkdir(parents=True)
    for _ in range(4):
        data=os.urandom(700);(raw/(hashlib.sha256(data).hexdigest()+'.gz')).write_bytes(gzip.compress(data))
    result=core.archive_raw()
    assert result['archives']==4 and result['files']==4
    meta=json.loads((tmp_path/'data/raw-archives/manifest.json').read_text())
    for filename,archive in meta['files'].items():
        with zipfile.ZipFile(tmp_path/'data/raw-archives'/archive) as z:
            assert hashlib.sha256(gzip.decompress(z.read(filename))).hexdigest()==filename[:-3]
