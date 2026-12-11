from mel.calendar import Calendar
from mel.institution_audit import calendar_check

def test_settlement_only_note_overrides_repeated_last_trading_day_label():
    rows=[['2021-02-05','農曆春節前最後交易日','農曆春節前最後交易。'],
      ['2021-02-08','農曆春節前最後交易日','2月8日市場無交易，僅辦理結算交割作業。'],
      ['2021-02-09','農曆春節前最後交易日','2月9日市場無交易，僅辦理結算交割作業。']]
    cal=Calendar([{'year':2021,'data':{'stat':'OK','data':rows}}])
    assert cal.is_open('2021-02-05')
    assert not cal.is_open('2021-02-08') and not cal.is_open('2021-02-09')

def test_audit_uses_official_notes_as_well_as_labels():
    rows=[{'Date':'2021-02-05','label':'農曆春節前最後交易日','notes':['農曆春節前最後交易。']},
      {'Date':'2021-02-08','label':'農曆春節前最後交易日','notes':['2月8日市場無交易，僅辦理結算交割作業。']}]
    r=calendar_check(2021,rows,['2021-02-05','2021-02-09'])
    assert r['calendar_only_dates']==[]
def test_last_trading_day_note_about_later_settlement_days_does_not_close_it():
    from mel.calendar import calendar_row_is_closed,Calendar
    note='農曆春節前最後交易。\r\n1月18日及1月19日市場無交易，僅辦理結算交割作業。'
    assert not calendar_row_is_closed('農曆春節前最後交易日',[note],'2023-01-17')
    assert calendar_row_is_closed('農曆春節前最後交易日',['2月8日市場無交易，僅辦理結算交割作業。'],'2021-02-08')
    cal=Calendar([{'year':2023,'data':{'stat':'OK','data':[['2023-01-17','農曆春節前最後交易日',note],['2023-01-18','市場無交易，僅辦理結算交割作業','']]}}])
    assert cal.is_open('2023-01-17') and not cal.is_open('2023-01-18')

