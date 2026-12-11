"""Ten-domain research factors with conservative first-observed availability."""
from __future__ import annotations
from datetime import datetime,date
import math
import numpy as np,pandas as pd
from .core import now,day,num,digest,TPE

VERSION='ten-domains-v4'
DOMAIN_NAMES=['新聞事件','國際市場','法人籌碼','技術分析','市場情緒','資金流向','總體經濟','企業基本面','除權息與市場結構','衍生性商品']

def aware(s):
    d=datetime.fromisoformat(s)
    if d.tzinfo is None:raise ValueError('availability timestamps require timezone')
    return d

def select_as_of(rows,cutoff):
    cutoff=aware(cutoff).astimezone(TPE);out={}
    for row in rows:
        if row.get('value') is None or row.get('eligible_for_model',True) is not True:continue
        if aware(row['available_at'])>cutoff:continue
        d=row.get('observation_date')
        if not d or d>cutoff.date().isoformat():continue
        prior=out.get(row['factor_id'])
        if prior is None or (d,aware(row['available_at']))>(prior['observation_date'],aware(prior['available_at'])):out[row['factor_id']]=row
    return out

def technical_values(prices,volumes=None):
    p=pd.Series(prices,dtype=float);r=np.log(p/p.shift(1));delta=p.diff();up=delta.clip(lower=0).rolling(14).mean();down=(-delta.clip(upper=0)).rolling(14).mean()
    rsi=100-100/(1+up/down)
    rsi=rsi.mask((up==0)&(down==0),50)
    ema12=p.ewm(span=12,adjust=False,min_periods=26).mean();ema26=p.ewm(span=26,adjust=False,min_periods=26).mean();macd=ema12-ema26;signal=macd.ewm(span=9,adjust=False,min_periods=9).mean()
    out={'rsi14':rsi.iloc[-1] if len(p) else None,'macd_fraction':(macd/p).iloc[-1] if len(p) else None,
      'macd_histogram_fraction':((macd-signal)/p).iloc[-1] if len(p) else None,
      'vol20_annualized':r.rolling(20).std().iloc[-1]*np.sqrt(252) if len(p) else None,
      'ma20_deviation':(p/p.rolling(20).mean()-1).iloc[-1] if len(p) else None,
      'momentum20':(p/p.shift(20)-1).iloc[-1] if len(p) else None,
      'volume_ratio20':None}
    if volumes is not None and len(volumes)==len(p):
        v=pd.Series(volumes,dtype=float);avg=v.rolling(20).mean()
        if len(v) and avg.iloc[-1]>0:out['volume_ratio20']=v.iloc[-1]/avg.iloc[-1]
    return {k:float(v) if v is not None and np.isfinite(v) else None for k,v in out.items()}

def clean_date(value):
    try:return day(value)
    except (ValueError,TypeError,IndexError):return None

def latest_date(rows,keys=('Date','日期','出表日期')):
    dates=[clean_date(r[k]) for r in rows for k in keys if r.get(k)]
    return max((d for d in dates if d),default=None)

def ratio(a,b):return a/b if a is not None and b is not None and b!=0 else None
def med(values):
    good=[x for x in values if x is not None and math.isfinite(x)]
    return float(np.median(good)) if good else None

def compute(ledger,datasets,frames,cal,options=None,cutoff=None):
    cutoff=cutoff or now();at=aware(cutoff).astimezone(TPE);rows=[];events=[];datasets=dict(datasets)
    def source(key):return datasets.get(key,{})
    def data(key):
        values=source(key).get('rows',[])
        return values if isinstance(values,list) else []
    def add(fid,domain,value,key,observation_date=None,formula='',unit='ratio',max_age_days=10,notes='',known_class='U'):
        ds=source(key);observed=ds.get('retrieved_at');od=observation_date or latest_date(data(key));reasons=[]
        if not ds:reasons.append('source_missing')
        if value is None or not math.isfinite(float(value)):value=None;reasons.append('value_missing')
        if not observed:reasons.append('first_observed_time_missing')
        if not od:reasons.append('observation_date_unknown')
        elif od>at.date().isoformat():reasons.append('future_observation_date')
        elif (at.date()-date.fromisoformat(od)).days>max_age_days:reasons.append('stale_observation')
        if observed and aware(observed)>at:reasons.append('not_yet_available')
        row={'factor_id':fid,'domain':domain,'name':fid,'value':float(value) if value is not None else None,
          'observation_date':od,'available_at':observed or cutoff,'source':key,'source_record_id':ds.get('_id'),
          'version':VERSION,'method':formula,'unit':unit,'notes':notes,'variable_class':known_class,
          'quality_reasons':reasons,'eligible_for_model':not reasons,'historical_publication_verified':False}
        rows.append(row)
    frame=frames.get('TAIEX');base_date=str(frame.iloc[-1]['date']) if frame is not None and len(frame) else None
    if frame is not None and len(frame):
        ds={'source':'price_history','retrieved_at':max(frame.retrieved_at),'rows':[],'_id':digest(list(frame['_id']))};datasets=dict(datasets,price_history=ds)
        for fid,v in technical_values(frame.close,list(frame.volume)).items():
            add(fid,'技術分析',v,'price_history',base_date,'RSI uses 14 simple rolling gains/losses; MACD uses 12/26/9 EMA; close-to-close volatility; price/volume ratios',unit='index' if fid=='rsi14' else 'ratio')
    # Official disclosures: deterministic tags are research hypotheses, not an LLM return signal.
    lexicon={'earnings':['營收','獲利','盈餘','財報'],'investment':['投資','擴產','資本支出'],'dividend':['股利','除息','配息'],
      'policy':['政策','法令','出口','關稅'],'legal':['訴訟','裁罰','處分'],'clarification':['澄清','回應','不實']}
    for raw in data('disclosures'):
        item={k.strip():v for k,v in raw.items()};text=str(item.get('主旨',''))+' '+str(item.get('說明',''))
        tags=[k for k,words in lexicon.items() if any(w in text for w in words)]
        events.append({'code':item.get('公司代號'),'title':item.get('主旨'),'tags':tags,'content_hash':digest(text),
          'event_date':clean_date(item.get('事實發生日')),'speaker_date':clean_date(item.get('發言日期')),
          'first_observed_at':source('disclosures').get('retrieved_at'),'sentiment_score':None})
    for tag in ['earnings','policy','legal','clarification']:
        add('news_'+tag+'_count','新聞事件',sum(tag in e['tags'] for e in events) if events else None,'disclosures',formula='count of official disclosure keyword categories',unit='count',notes='範圍限官方重大訊息；無新聞不視為情緒中性')
    # Overseas indices are proxied by actual Taiwan-listed overseas futures.
    for code,label in [('SPF','sp500'),('SXF','semiconductor'),('UNF','nasdaq100'),('UDF','dow'),('TJF','topix')]:
        candidates=[r for r in data('futures') if r.get('Contract')==code and r.get('TradingSession')=='一般' and len(r.get('ContractMonth(Week)',''))==6]
        candidates=sorted(candidates,key=lambda r:r['ContractMonth(Week)'])
        row=candidates[0] if candidates else {}
        value=num(row.get('%'))
        add('overseas_'+label+'_futures_change','國際市場',value/100 if value is not None else None,'futures',clean_date(row.get('Date')),formula='official percent change of nearest listed overseas-index future',notes='臺灣上市海外指數期貨代理；非美股現貨收盤')
    for item,fid in [('外資','foreign'),('投信','trust'),('自營商','dealer')]:
        matched=[r for r in data('institutions') if r.get('ContractCode')=='臺股期貨' and item in r.get('Item','')]
        r=matched[-1] if matched else {};long=num(r.get('OpenInterest(Long)'));short=num(r.get('OpenInterest(Short)'))
        add(fid+'_futures_net_oi_fraction','法人籌碼',ratio(long-short,long+short) if long is not None and short is not None else None,'institutions',clean_date(r.get('Date')),formula='(long OI-short OI)/(long OI+short OI)',notes='部位代理，不解讀為因果')
    pcs=sorted(data('putcall'),key=lambda r:r.get('Date',''));pc=pcs[-1] if pcs else {}
    for name,field in [('putcall_volume_ratio','PutCallVolumeRatio%'),('putcall_oi_ratio','PutCallOIRatio%')]:
        value=num(pc.get(field));add(name,'市場情緒',value/100 if value is not None else None,'putcall',clean_date(pc.get('Date')),formula='official percent ratio / 100')
    margins=data('margin_lending');pairs=[(num(r.get('融資今日餘額')),num(r.get('融資前日餘額'))) for r in margins]
    valid=[(a,b) for a,b in pairs if a is not None and b is not None]
    change=ratio(sum(a for a,b in valid),sum(b for a,b in valid)) if valid else None
    dated=next((r for r in data('margin_dated') if r.get('項目')=='融資(交易單位)'),{})
    if dated:
        change=ratio(num(dated.get('今日餘額')),num(dated.get('前日餘額')))
        add('margin_lending_balance_change','市場情緒',change-1 if change is not None else None,'margin_dated',clean_date(dated.get('Date')),formula='official aggregate financing units today / revised previous balance -1',notes='交易單位，非融資金額；今日餘額仍可修訂；按實際取得時間保存')
    else:add('margin_lending_balance_change','市場情緒',change-1 if change is not None else None,'margin_lending',formula='sum(today balance)/sum(previous balance)-1',notes='API 缺市場日期時封鎖模型使用；不是融資金額')
    fxs=sorted([r for r in data('fx') if num(r.get('USD/NTD')) is not None],key=lambda r:r['Date'])
    fxlast=fxs[-1] if fxs else {}
    add('usd_twd','資金流向',num(fxlast.get('USD/NTD')),'fx',clean_date(fxlast.get('Date')),formula='official USD/NTD reference FX',unit='TWD per USD',notes='匯率為資金流代理，非實際淨流入')
    for h in [1,5]:
        value=fxs[-1]['USD/NTD'] if fxs else None;prior=fxs[-h-1]['USD/NTD'] if len(fxs)>h else None
        add(f'usd_twd_return{h}','資金流向',ratio(num(value),num(prior))-1 if num(value) is not None and num(prior) not in [None,0] else None,'fx',clean_date(fxlast.get('Date')),formula=f'FXt/FXt-{h}-1',notes='匯率代理，非 ETF 申贖')
    for name,label in [('foreign_equity_net_twd','外資及陸資(不含外資自營商)'),('trust_equity_net_twd','投信'),('dealer_equity_net_twd','自營商')]:
        matched=[r for r in data('institution_cash') if r.get('單位名稱')==label or label=='自營商' and r.get('單位名稱','').startswith('自營商(')]
        numbers=[num(r.get('買賣差額')) for r in matched]
        add(name,'資金流向',sum(numbers) if numbers and all(x is not None for x in numbers) else None,'institution_cash',formula='official net securities purchase amount; dealer own plus hedge without double counting foreign dealers',unit='TWD',notes='法人證券成交淨額；不是跨境匯入或 ETF 申贖')
    yields=sorted(data('treasury_yields'),key=lambda r:r['Date']);yr=yields[-1] if yields else {}
    for tenor in ['2','10']:
        add('us_treasury_'+tenor+'y','總體經濟',yr.get('BC_'+tenor+'YEAR'),'treasury_yields',yr.get('Date'),formula='official Treasury par yield',unit='percent per annum')
    a,b=yr.get('BC_10YEAR'),yr.get('BC_2YEAR')
    add('us_yield_curve_10y_2y','總體經濟',a-b if a is not None and b is not None else None,'treasury_yields',yr.get('Date'),formula='10-year minus 2-year par yield',unit='percentage points')
    cbc=data('cbc_policy_rate');rate=cbc[-1] if cbc else {}
    add('tw_cbc_rediscount_rate','總體經濟',rate.get('rediscount_rate'),'cbc_policy_rate',rate.get('Date'),formula='official latest policy-state observation; effective change date kept separately',unit='percent',known_class='K',notes='臺灣央行重貼現率；生效日 '+str(rate.get('effective_date'))+'；不是選擇權定價用的配對無風險利率')
    money=sorted(data('tw_money'),key=lambda r:r['Date']);m=money[-1] if money else {}
    for fid,field,unit in [('tw_m2','M2','million TWD'),('tw_m2_yoy','M2_yoy','percent'),('tw_m1b_yoy','M1B_yoy','percent')]:
        add(fid,'總體經濟',m.get(field),'tw_money',m.get('Date'),formula='CBC monthly daily-average monetary aggregate / published YoY',unit=unit,max_age_days=100,notes='當前修訂版；不是當月即時已知數字')
    for measure,fid in [('level','tw_cpi'),('yoy_percent','tw_cpi_yoy')]:
        values=sorted([r for r in data('tw_cpi') if r['measure']==measure and r['value'] is not None],key=lambda r:r['Date']);last=values[-1] if values else {}
        add(fid,'總體經濟',last.get('value'),'tw_cpi',last.get('Date'),formula='DGBAS official monthly total CPI; published base and YoY retained',unit='percent' if measure=='yoy_percent' else 'index',max_age_days=100)
    for field,fid in [('reported_growth_percent','tw_reported_economic_growth'),('unemployment_percent','tw_unemployment')]:
        values=sorted([r for r in data('tw_macro_summary') if r.get(field) is not None],key=lambda r:r['Date']);last=values[-1] if values else {}
        if field=='reported_growth_percent' and data('tw_gdp'):
            values=sorted([r for r in data('tw_gdp') if r.get('growth_percent') is not None],key=lambda r:r['Date']);last=values[-1] if values else {}
            add(fid,'總體經濟',last.get('growth_percent'),'tw_gdp',last.get('Date'),formula='DGBAS official quarterly economic growth; quarter-end date, not publication timestamp',unit='percent',max_age_days=180,notes='季度 '+str(last.get('period'))+'；當前修訂版；非單月成長；首次取得前不可回填')
        elif field=='unemployment_percent' and data('tw_unemployment'):
            values=sorted([r for r in data('tw_unemployment') if r.get('unemployment_percent') is not None],key=lambda r:r['Date']);last=values[-1] if values else {}
            add(fid,'總體經濟',last.get('unemployment_percent'),'tw_unemployment',last.get('Date'),formula='DGBAS monthly total unemployment, unadjusted',unit='percent',max_age_days=100,notes='月資料與全年平均分開；當前修訂版，不回填歷史發布時間')
        else:add(fid,'總體經濟',last.get(field),'tw_macro_summary',last.get('Date'),formula='official government macro summary; original period retained',unit='percent',max_age_days=150,notes='經濟成長率為官方彙整值，非單月成長率；發布修訂時間未回溯稽核')
    bls=data('bls_macro')
    for sid,name,unit in [('LNS14000000','us_unemployment','percent'),('CUSR0000SA0','us_cpi','index'),('CES0000000001','us_payroll','thousand persons')]:
        values=sorted([r for r in bls if r['series']==sid and r['value'] is not None],key=lambda r:r['Date']);last=values[-1] if values else {}
        add(name,'總體經濟',last.get('value'),'bls_macro',last.get('Date'),formula='official BLS current-vintage observation; first-observed availability',unit=unit,max_age_days=100)
        if name=='us_cpi':
            olddate=(date.fromisoformat(last['Date']).replace(year=int(last['Date'][:4])-1).isoformat()) if last else None
            old=next((r['value'] for r in values if r['Date']==olddate),None)
            add('us_cpi_yoy','總體經濟',last['value']/old-1 if old else None,'bls_macro',last.get('Date'),formula='CPI/CPI same month previous year-1',max_age_days=100)
    revenue=data('revenue');add('revenue_yoy_median','企業基本面',med([num(r.get('營業收入-去年同月增減(%)')) for r in revenue]),'revenue',formula='unweighted median of issuer revenue YoY',unit='percent',max_age_days=140,notes='上市公司截面中位數，不等於加權指數獲利成長')
    valuations=data('valuations')
    for fid,field in [('pe_median','PEratio'),('pb_median','PBratio'),('dividend_yield_median','DividendYield')]:
        add(fid,'企業基本面',med([num(r.get(field)) for r in valuations]),'valuations',formula='unweighted median of published valid issuer ratios',unit='percent' if field=='DividendYield' else 'multiple')
    financials=data('financials');period=max(((str(r.get('年度','')),str(r.get('季別',''))) for r in financials),default=None)
    same_period=[r for r in financials if (str(r.get('年度','')),str(r.get('季別','')))==period]
    add('eps_median_general_industry','企業基本面',med([num(r.get('基本每股盈餘（元）')) for r in same_period]),'financials',latest_date(same_period),formula='unweighted median of reported basic EPS, same latest fiscal year/period, general industry only',unit='TWD/share',max_age_days=180,notes=f'財報期間 {period}；非單季推估；不與金融業或不同季別混合')
    breadth=data('breadth');r=next((r for r in breadth if r.get('類型')=='整體市場'),{})
    breadth_key='breadth'
    if data('breadth_dated'):r=data('breadth_dated')[-1];breadth_key='breadth_dated'
    up,down=num(r.get('上漲')),num(r.get('下跌'))
    add('advance_decline_fraction','技術分析',ratio(up-down,up+down) if up is not None and down is not None else None,breadth_key,clean_date(r.get('Date') or r.get('出表日期')),formula='(stock advances-stock declines)/(stock advances+stock declines)' if breadth_key=='breadth_dated' else '(overall advances-declines)/(overall advances+declines)',notes='帶日期資料限上市股票；來源日期過期時自動排除')
    divs=[r for r in data('dividends') if len(str(r.get('Code','')))==4 and not str(r.get('Code','')).startswith('00')]
    for h in [1,3,5,10,20]:
        try:target=cal.advance(base_date,h) if base_date else None
        except ValueError:target=None
        count=sum(base_date<clean_date(r.get('Date'))<=target for r in divs if clean_date(r.get('Date'))) if target else None
        add(f'announced_equity_exdiv_count_{h}','除權息與市場結構',count,'dividends',base_date,formula='count of announced stock ex-dates in next h sessions',unit='count',notes='事件數不等於指數除息點數；尚未公告股利仍未知',known_class='K')
    fut=[r for r in data('futures') if r.get('Contract')=='TX' and r.get('TradingSession')=='一般' and len(r.get('ContractMonth(Week)',''))==6]
    fut=sorted(fut,key=lambda r:r['ContractMonth(Week)']);front=fut[0] if fut else {};fd=clean_date(front.get('Date'))
    pm=dict(zip(frame.date,frame.close)) if frame is not None else {};s=pm.get(fd);f=num(front.get('SettlementPrice'))
    add('tx_basis_fraction','衍生性商品',f/s-1 if f is not None and s else None,'futures',fd,formula='same-day day-session TX daily settlement / spot close-1',notes='每日結算不是可成交價')
    far=num(fut[1].get('SettlementPrice')) if len(fut)>1 else None
    add('tx_calendar_spread_fraction','衍生性商品',far/f-1 if far is not None and f not in [None,0] else None,'futures',fd,formula='next monthly settlement/front monthly settlement-1')
    if options:
        ivs=[r['iv'] for r in options.get('chain',[]) if r.get('iv') is not None and r.get('session')=='一般']
        add('txo_iv_median_scenario','衍生性商品',med(ivs),'options',formula='unweighted valid Black76 IV median under r=0 scenario',notes='不同到期的市場狀態代理；不是單一期限 RV 或 TAIWAN VIX')
    fixing=max((r for r in data('taibor_rates') if base_date and r['Date']<=base_date),key=lambda r:r['Date'],default={})
    for tenor in [7,30,90]:
        value=fixing.get('tenor_percent',{}).get(str(tenor))
        add(f'taibor_{tenor}d_reference','總體經濟',value/100 if value is not None else None,'taibor_rates',fixing.get('Date'),
          formula='published TAIBOR fixing percent / 100',notes='信用拆款期限參考；非無風險零息利率；首次觀測前不回填')
    archives=[r for r in ledger.records('intraday_archive') if r.get('family')=='futures' and aware(r['available_at'])<=at and r['trade_date']<=at.date().isoformat()]
    archive=max(archives,key=lambda r:(r['trade_date'],r['available_at']),default={})
    if archive:
        datasets['official_tick_rv']={'_id':archive['_id'],'retrieved_at':archive['available_at'],'rows':[{'Date':archive['trade_date']}]}
    candidates=[s for s in archive.get('summary',[]) if s['product']=='TX' and s['session']=='一般' and len(s['contract'])==6]
    front=min(candidates,key=lambda s:s['contract'],default={})
    add('tx_adjacent_minute_rv_single_book','衍生性商品',front.get('outright_adjacent_minute_rv'),'official_tick_rv',archive.get('trade_date'),
      formula='single-book-only minute closes; sum squared log returns for exactly adjacent minutes; gaps excluded',unit='variance',max_age_days=4,
      notes='僅單式委託簿成交；不混入價差分配腿。新因子 ID／v4 觀測，不回填 v3；無雙邊報價或成交能力主張')
    vix=None
    if source('taiwan_vix'):
        from .taiwan_vix import public_state
        vix=public_state(source('taiwan_vix'),at=cutoff,cal=cal)
        if vix['collection_enabled']:
            add('taiwan_vix_close','市場情緒',vix['value'] if vix['eligible_for_model'] else None,
                'taiwan_vix',vix['observation_date'],formula='official TAIWAN VIX 13:45 close; index points, annualized volatility = value/100',
                unit='index_points',max_age_days=4,notes='收盤前一分鐘平均另存；首次取得前不可回填成歷史已知因子')
    domains=[]
    gaps={
      '新聞事件':['一般新聞授權與歷史新聞版本','事件／情緒預測價值尚未驗證'],
      '國際市場':['海外現貨與更多商品歷史','跨時區前瞻增量驗證'],
      '法人籌碼':['完整歷史 PIT 部位','籌碼因子前瞻效果'],
      '技術分析':['所有來源日期與品質稽核','新指標的增量與前瞻驗證'],
      '市場情緒':['TAIWAN VIX 前瞻增量驗證' if vix and vix['value'] is not None else 'TAIWAN VIX 官方資料接入','融資修訂與歷史發布版本','情緒因子前瞻驗證'],
      '資金流向':['真實 ETF 申贖及資金淨流量','類股資金流向','代理因子的前瞻驗證'],
      '總體經濟':['更多景氣與政策因子','歷史發布時間／修訂版本稽核','宏觀因子前瞻驗證'],
      '企業基本面':['歷史 PIT 財報與權重','完整產業財報比較','基本面增量驗證'],
      '除權息與市場結構':['完整歷史權重及股數','未公告股利估算及誤差','可信路線 C 與結算影響驗證'],
      '衍生性商品':['經驗證的結算 P 分布','可靠路徑模型與觸及機率','完整無套利曲面及成本成交驗證']}
    for name in DOMAIN_NAMES:
        rr=[r for r in rows if r['domain']==name];valid=[r for r in rr if r['eligible_for_model']]
        domains.append({'name':name,'status':'partial' if any(r['value'] is not None for r in rr) else 'missing',
          'sources':sorted({r['source'] for r in rr if r['source_record_id']}),'weight':None,
          'factor_count':len(rr),'eligible_factor_count':len(valid),'blocked_factor_count':len(rr)-len(valid),
          'data_connected':any(r['source_record_id'] for r in rr),'factor_engine_implemented':True,
          'forward_advantage_verified':False,'detail':f'{len(rr)} 個已實作因子，{len(valid)} 個通過當前時效／完整性檢查；未證明預測優勢',
          'remaining':gaps[name]})
    result={'version':VERSION,'cutoff':cutoff,'base_date':base_date,'factors':rows,'domains':domains,'events':events,
      'all_ten_domains_fully_validated':False,'historical_backfill_eligible_for_formal_testing':False}
    ledger.append('factor_snapshot',f'{base_date}:{VERSION}',result)
    for r in rows:
        ledger.append('factor_registry',r['factor_id']+':'+VERSION,{'factor_id':r['factor_id'],'name':r['name'],'category':r['domain'],
          'hypothesis':'檢驗對相同標的與週期是否具有樣本外增量預測價值','source':r['source'],'publication_time':None,
          'acquisition_time':'see factor_snapshot available_at','method':r['method'],'observation_period':r['unit'],
          'markets':['TAIEX'],'horizons':[1,5,20],'quality':'explicit stale/missing flags; conservative availability',
          'missing_values':'exclude unavailable values; never neutral-impute','version':VERSION,'out_of_sample_results':'pending PIT sample accumulation',
          'forward_results':'domain_shadow events','incremental_value':'unproven','computational_cost':'bounded linear-time snapshot calculation'})
    return result
