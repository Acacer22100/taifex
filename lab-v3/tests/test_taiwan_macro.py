import pytest
from mel.taiwan_macro import parse_money,parse_cpi,parse_summary

def test_money_dimension_order_units_and_missing_values():
    j={'data':{'structure':{'Table1':[{'data':'貨幣總計數 -Ｍ１Ｂ'},{'data':'貨幣總計數 -Ｍ２'}],'Table2':[{'data':'原始值'},{'data':'年增率'}]},'dataSets':[['2026M10','100','-','200','7.11']]}}
    r=parse_money(j)[0];assert r['Date']=='2026-10-01' and r['M2']==200 and r['M2_yoy']==7.11 and r['M1B_yoy'] is None
    j['data']['structure']['Table2'].reverse()
    with pytest.raises(ValueError):parse_money(j)

def test_cpi_total_only_and_missing_yoy_is_unknown():
    xml='<DataSet><Obs><Item>總指數(110年=100)</Item><TIME_PERIOD>2026M10</TIME_PERIOD><FREQ>M</FREQ><TYPE>原始值</TYPE><Item_VALUE>110</Item_VALUE></Obs><Obs><Item>總指數(110年=100)</Item><TIME_PERIOD>2026M10</TIME_PERIOD><FREQ>M</FREQ><TYPE>年增率(%)</TYPE><Item_VALUE/></Obs><Obs><Item>食物</Item><TIME_PERIOD>2026M10</TIME_PERIOD><FREQ>M</FREQ><TYPE>原始值</TYPE><Item_VALUE>120</Item_VALUE></Obs></DataSet>'
    r=parse_cpi(xml);assert len(r)==2 and r[0]['value']==110 and r[1]['value'] is None

def test_macro_summary_never_neutral_imputes_ellipsis():
    r=parse_summary([{'日期（月別）':'202610','經濟成長率':'…','失業率（百分比）':'3.35'}])[0]
    assert r['reported_growth_percent'] is None and r['unemployment_percent']==3.35

def test_gdp_uses_quarter_end_and_growth_original_value_only():
    from mel.taiwan_macro import parse_gdp
    xml='<DataSet><Obs><Item>經濟成長率(%)</Item><TIME_PERIOD>2026Q3</TIME_PERIOD><FREQ>Q</FREQ><TYPE>原始值</TYPE><Item_VALUE>3.5</Item_VALUE></Obs><Obs><Item>經濟成長率(%)</Item><TIME_PERIOD>2026Q3</TIME_PERIOD><FREQ>Q</FREQ><TYPE>年增率(%)</TYPE><Item_VALUE/></Obs></DataSet>'
    r=parse_gdp(xml);assert len(r)==1 and r[0]['Date']=='2026-09-30' and r[0]['growth_percent']==3.5

def test_unemployment_annual_average_is_not_a_monthly_observation():
    from mel.taiwan_macro import parse_unemployment
    xml='<DataCollection><失業率><年月別_Year_and_month>2026</年月別_Year_and_month><總計_Total_百分比>3.2</總計_Total_百分比></失業率><失業率><年月別_Year_and_month>2026M10</年月別_Year_and_month><總計_Total_百分比>3.35</總計_Total_百分比></失業率></DataCollection>'
    r=parse_unemployment(xml);assert len(r)==1 and r[0]['Date']=='2026-10-01' and r[0]['unemployment_percent']==3.35
