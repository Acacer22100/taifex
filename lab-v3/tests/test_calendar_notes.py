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
