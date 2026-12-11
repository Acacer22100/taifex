"""Synthetic CSV fixtures; no invented ticks enter the market ledger."""
import io,zipfile
import pytest
from mel.calendar import Calendar
from mel.intraday import parse_tick_zip,discover_files,touch_summary

def cal():return Calendar([{'year':2026,'data':{'stat':'OK','data':[['2026-12-25','holiday']]}}])
def blob(text,name='Daily_2026_12_08.csv'):
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w') as z:z.writestr(name,text.encode('cp950'))
    return b.getvalue()

def test_double_sided_volume_duplicates_spread_legs_and_calendar_night_dates():
    text='成交日期,商品代號,到期月份(週別),成交時間,成交價格,成交數量(B+S),近月價格,遠月價格,開盤集合競價\n'
    text+='20261207,TX,202612,150000,200,2,-,-,\n20261208,TX,202612,000000,201,2,-,-,\n'
    text+='20261208,TX,202612,084500,100,4,-,-,\n'*2
    text+='20261208,TX,202612,084559,102,2,-,-,\n20261208,TX,202612,084600,101,2,-,-,\n'
    text+='20261208,TX,202612/202701,084510,10,4,101,111,\n'
    bars,meta=parse_tick_zip(blob(text),'futures','2026-12-08',cal())
    day=bars[(bars.session=='一般')&(bars.contract=='202612')]
    assert day.volume.sum()==7 and day.iloc[0]['open']==100 and day.iloc[0]['close']==102
    assert day.iloc[0]['high']==102 and day.iloc[0]['low']==100
    assert bars[bars.session=='盤後'].volume.sum()==2
    assert set(bars.trade_date)=={'2026-12-08'}
    assert meta['spread_rows']==1 and meta['duplicate_rows_removed']==0
    assert meta['quote_timestamps_available'] is False
    summary=touch_summary(day,100)
    assert summary['observed_above_1pct'] and not summary['executable']

def test_option_source_order_and_side_volume_are_not_deduplicated():
    text='成交日期,商品代號,履約價格,到期月份(週別),買賣權別,成交時間,成交價格,成交數量(B or S),開盤集合競價\n'
    text+='20261208,TXO,100,202612,C,084500,3,1,\n'*2
    bars,meta=parse_tick_zip(blob(text,'OptionsDaily_2026_12_08.csv'),'options','2026-12-08',cal())
    assert bars.volume.sum()==1 and bars.iloc[0]['kind']=='C'
    assert bars.iloc[0]['strike']==100 and meta['raw_selected_rows']==2

def test_spread_attributed_prices_are_separated_without_losing_leg_volume():
    from mel.intraday import summarize
    text='成交日期,商品代號,到期月份(週別),成交時間,成交價格,成交數量(B+S),近月價格,遠月價格,開盤集合競價\n'
    text+='20261208,TX,202612,084500,100,2,-,-,\n'
    text+='20261208,TX,202612/202701,084520,10,4,200,210,\n'
    bars,_=parse_tick_zip(blob(text),'futures','2026-12-08',cal())
    rows=summarize(bars);near=next(r for r in rows if r['contract']=='202612');far=next(r for r in rows if r['contract']=='202701')
    assert near['high']==200 and near['volume']==2
    assert near['outright_high']==100 and near['outright_volume']==1
    assert far['volume']==1 and far['outright_volume']==0 and far['outright_open'] is None

def test_untrusted_archive_paths_and_mismatched_trade_dates_are_rejected():
    with pytest.raises(ValueError):parse_tick_zip(blob('x','../unsafe.csv'),'futures','2026-12-08',cal())
    text='成交日期,商品代號,到期月份(週別),成交時間,成交價格,成交數量(B+S),近月價格,遠月價格,開盤集合競價\n20261209,TX,202612,084500,100,2,-,-,\n'
    with pytest.raises(ValueError):parse_tick_zip(blob(text),'futures','2026-12-08',cal())

def test_morning_partial_archive_cannot_masquerade_as_completed_day():
    url='https://www.taifex.com.tw/file/taifex/Dailydownload/DailydownloadCSV/Daily_2026_12_08.zip'
    html=f'<table><tr><td>2026/12/08 AM 05:15:00</td><td>2026/12/08</td><td><input onclick="window.open(\'{url}\')"></td></tr></table>'
    files=discover_files(html,'futures','2026-12-08')
    assert len(files)==1 and files[0]['final_day_file'] is False

def test_options_listing_uses_24_hour_release_clock():
    url='https://www.taifex.com.tw/file/taifex/Dailydownload/OptionsDailydownloadCSV/OptionsDaily_2026_12_09.zip'
    def listing(clock):return f'<tr><td>2026/12/09 {clock}</td><td>{url}</td></tr>'
    assert discover_files(listing('16:39:37'),'options','2026-12-09')[0]['final_day_file']
    assert not discover_files(listing('05:15:00'),'options','2026-12-09')[0]['final_day_file']

def test_independent_block_volume_explains_daily_difference_without_altering_ticks():
    from mel.intraday import reconcile
    bar={'family':'futures','trade_date':'2026-12-09','product':'TX','contract':'202612','kind':'','strike':0.,'session':'一般','volume':60900}
    daily=dict(bar,date='2026-12-09',volume=62100)
    blocks={'_id':'fixture','metadata':{'base_date':'2026-12-09'},'rows':[dict(bar,Date='2026-12-09',volume=1200)]}
    r=reconcile({'latest_futures':[bar],'latest_options_active_sample':[]},[daily],{},blocks)
    assert r['matched']==1 and r['differences']==0
    assert r['comparisons'][0]['raw_difference']==-1200 and bar['volume']==60900
    blocks['metadata']['base_date']='2026-12-08'
    r=reconcile({'latest_futures':[bar],'latest_options_active_sample':[]},[daily],{},blocks)
    assert r['differences']==1 and r['comparisons'][0]['block_volume'] is None
