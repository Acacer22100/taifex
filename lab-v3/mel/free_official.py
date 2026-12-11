"""Keyless official snapshots. Observation, effective date and first availability differ."""
from __future__ import annotations
import csv,io,json,math,re,time,hashlib
from datetime import date,datetime
from .core import ROOT,now,num,day,TPE,write_json,digest
from .domains import save_dataset,latest
from .dividend_basis import Rows

VERSION='free-official-sources-v1'
SHARES='https://openapi.twse.com.tw/v1/opendata/t187ap03_L'
DECISIONS='https://openapi.twse.com.tw/v1/opendata/t187ap45_L'
REDUCTIONS='https://www.twse.com.tw/rwd/zh/reducation/TWTAVU?response=json'
CBC_CSV='https://www.cbc.gov.tw/public/data/OpenData/經研處/EG37D01.csv'
CBC_ON='https://www.cbc.gov.tw/tw/lp-641-1-1-20.html'
TAIBOR='https://www.ba.org.tw/taiborDaily/index'
FEES='https://www.taifex.com.tw/cht/4/feeSchedules'

def clean_date(value):
    text=str(value or '').strip()
    m=re.search(r'(\d{2,4})年(\d{1,2})月(\d{1,2})日',text)
    if m:text='-'.join(m.groups())
    result=day(text);date.fromisoformat(result)
    return result

def aware(value):
    result=datetime.fromisoformat(value)
    if result.tzinfo is None:raise ValueError('timezone required')
    return result.astimezone(TPE)

def parse_shares(values):
    out=[];seen=set()
    for r in values:
        code=str(r.get('公司代號','')).strip()
        if not re.fullmatch(r'[1-9]\d{3}',code):continue
        shares=num(r.get('已發行普通股數或TDR原股發行股數'))
        if shares is None or shares<=0:raise ValueError('ordinary share count missing: '+code)
        if code in seen:raise ValueError('duplicate company code')
        seen.add(code)
        out.append({'Date':clean_date(r.get('出表日期')),'code':code,'name':r.get('公司名稱'),
          'listing_date':clean_date(r['上市日期']) if r.get('上市日期') else None,
          'ordinary_shares':shares,'private_shares':num(r.get('私募股數')),'preferred_shares':num(r.get('特別股')),
          'paid_in_capital':num(r.get('實收資本額')),'par_value_description':r.get('普通股每股面額'),
          'index_effective_shares':None,'historical_publication_verified':False})
    if not out:raise ValueError('no ordinary share observations')
    return sorted(out,key=lambda r:r['code'])

def parse_decisions(values):
    out=[]
    cash_fields=['股東配發-盈餘分配之現金股利(元/股)','股東配發-法定盈餘公積發放之現金(元/股)','股東配發-資本公積發放之現金(元/股)']
    for r in values:
        code=str(r.get('公司代號','')).strip()
        if not re.fullmatch(r'[1-9]\d{3}',code):continue
        amounts=[num(r.get(k)) for k in cash_fields]
        board=None
        try:board=clean_date(r.get('董事會（擬議）股利分派日'))
        except (ValueError,TypeError):pass
        out.append({'Date':clean_date(r['出表日期']),'code':code,'name':r.get('公司名稱'),
          'fiscal_year':r.get('股利年度'),'period':r.get('股利所屬年(季)度'),'board_date':board,
          'decision_status':r.get('決議（擬議）進度'),'cash_per_share':sum(amounts) if all(v is not None and v>=0 for v in amounts) else None,
          'ex_date':None,'historical_publication_verified':False})
    if not out:raise ValueError('no dividend decision observations')
    return out

def parse_reductions(j):
    if j.get('stat')!='OK' or '停止買賣日期' not in j.get('fields',[]):raise ValueError('capital reduction schema mismatch')
    out=[]
    for values in j.get('data',[]):
        r=dict(zip(j['fields'],values));code=str(r.get('股票代號',''))
        if not re.fullmatch(r'[1-9]\d{3}',code):continue
        out.append({'code':code,'name':r.get('名稱'),'halt_date':clean_date(r['停止買賣日期']),
          'resume_date':clean_date(r['恢復買賣日期']) if r.get('恢復買賣日期') else None,
          'share_exchange_ratio':num(r.get('減資換股率')),'cash_return_per_share':num(r.get('每股退還股款(元)')),
          'reason':r.get('減資原因'),'Date':clean_date(r['停止買賣日期']),'historical_publication_verified':False})
    return out

def parse_exdiv_history(j,year):
    required=['資料日期','股票代號','股票名稱','權值+息值','權/息']
    if j.get('stat')!='OK' or not all(k in j.get('fields',[]) for k in required):raise ValueError('historical exdiv schema mismatch')
    out=[]
    for values in j.get('data',[]):
        r=dict(zip(j['fields'],values));code=str(r['股票代號'])
        if not re.fullmatch(r'[1-9]\d{3}',code):continue
        d=clean_date(r['資料日期'])
        if int(d[:4])!=year:raise ValueError('historical exdiv year mismatch')
        action=r['權/息'];value=num(r['權值+息值'])
        out.append({'Date':d,'code':code,'name':r['股票名稱'],'action':action,
          'cash':value if action=='息' and value is not None and value>=0 else None,
          'combined_action_value':value,'historical_publication_verified':False})
    return sorted(out,key=lambda r:(r['Date'],r['code']))

def parse_money_rates(text,issues=None):
    reader=csv.DictReader(io.StringIO(text.lstrip('\ufeff')))
    if not reader.fieldnames or '日' not in reader.fieldnames:raise ValueError('CBC daily rate schema missing')
    mapping={'overnight_percent':'隔夜-加權平均-原始值(%)','one_week_percent':'1週-加權平均-原始值(%)',
      'two_week_percent':'2週-加權平均-原始值(%)','three_week_percent':'3週-加權平均-原始值(%)',
      'one_month_high_percent':'1個月-最高-原始值(%)','one_month_low_percent':'1個月-最低-原始值(%)'}
    out=[]
    for r in reader:
        if not r.get('日'):continue
        try:d=clean_date(r['日'])
        except (ValueError,TypeError):
            if issues is None:raise ValueError('invalid CBC calendar date: '+str(r['日']))
            reason='month_period_marker_no_daily_date' if str(r['日']).strip().endswith('00') else 'invalid_calendar_date'
            issues.append({'raw_date':r['日'],'reason':reason,'raw_fields':r});continue
        row={'Date':d,'historical_publication_verified':False}
        row.update({k:num(r.get(v)) for k,v in mapping.items()})
        if any(v is not None and not 0<=v<=100 for k,v in row.items() if k.endswith('_percent')):raise ValueError('rate outside documented percent bounds')
        out.append(row)
    if not out:raise ValueError('no CBC rates')
    return sorted(out,key=lambda r:r['Date'])

def parse_overnight(html):
    parser=Rows();parser.feed(html);out=[]
    for cells in parser.rows:
        if len(cells)>=2 and re.fullmatch(r'\d{4}/\d{2}/\d{2}',cells[0]):
            value=num(cells[1])
            if value is not None and 0<=value<=100:out.append({'Date':clean_date(cells[0]),'overnight_percent':value,'historical_publication_verified':False})
    if not out:raise ValueError('CBC overnight table missing')
    return sorted(out,key=lambda r:r['Date'])

def parse_taibor_text(text):
    out=[];tenors=[7,14,30,60,90,180,270,365]
    for line in text.splitlines():
        line=' '.join(next(csv.reader([line])))
        m=re.search(r'\b(\d{2}[A-Z]{3}\d{2})\s+((?:[0-9.]+\s+){7}[0-9.]+)',line.upper())
        if not m:continue
        d=datetime.strptime(m[1],'%d%b%y').date().isoformat();values=[num(x) for x in m[2].split()]
        if len(values)==8 and all(x is not None and 0<=x<=100 for x in values):
            out.append({'Date':d,'tenor_percent':{str(k):v for k,v in zip(tenors,values)},'historical_publication_verified':False})
    if not out:raise ValueError('no TAIBOR dates and eight tenors in official attachment')
    return sorted({r['Date']:r for r in out}.values(),key=lambda r:r['Date'])

def parse_options_daily(text,base):
    reader=csv.DictReader(io.StringIO(text.lstrip('\ufeff')))
    required={'交易日期','契約','到期月份(週別)','成交量','交易時段'}
    if not required.issubset(reader.fieldnames or []):raise ValueError('dated options schema mismatch')
    mapping={'Contract':'契約','ContractMonth(Week)':'到期月份(週別)','StrikePrice':'履約價','CallPut':'買賣權',
      'Open':'開盤價','High':'最高價','Low':'最低價','Close':'收盤價','Volume':'成交量','SettlementPrice':'結算價',
      'OpenInterest':'未沖銷契約數','BestBid':'最後最佳買價','BestAsk':'最後最佳賣價','TradingSession':'交易時段'}
    out=[]
    for raw in reader:
        raw={str(k).strip():str(v or '').strip() for k,v in raw.items()}
        if raw.get('契約')!='TXO':continue
        d=clean_date(raw['交易日期'])
        if d!=base:raise ValueError('dated options response date mismatch')
        row={k:raw.get(v) for k,v in mapping.items()};row['Date']=d
        if row['TradingSession'] not in ['一般','盤後']:raise ValueError('unknown options session')
        out.append(row)
    if not out:raise ValueError('no TXO dated daily rows')
    return out

def parse_block_daily(text,base):
    if isinstance(text,bytes):
        text=text.decode('utf-8-sig') if text.lstrip().startswith((b'<!DOCTYPE',b'<html',b'\xef\xbb\xbf')) else text.decode('cp950')
    if '<html' in text.lower() or '<!doctype' in text.lower():
        scripts=re.findall(r'<script[^>]*>(.*?)</script>',text,re.S|re.I)
        # Accept only the exact official no-result redirect, never generic HTML.
        expected=r'\s*alert\(["\']查無資料["\']\);\s*window\.location\.replace\(["\']dlProductOrderView["\']\);\s*'
        if len(scripts)==1 and re.fullmatch(expected,scripts[0]):return []
        raise ValueError('block trade returned unrecognized HTML, not a certified empty result')
    reader=csv.DictReader(io.StringIO(text.lstrip('\ufeff')))
    if not {'交易日期','契約','到期月份(週別)','成交數量','交易時段'}.issubset(reader.fieldnames or []):raise ValueError('block trade schema mismatch')
    out=[]
    for raw in reader:
        raw={str(k).strip():str(v or '').strip() for k,v in raw.items()}
        if raw['契約'] not in ['TX','MTX','TMF','TXO']:continue
        d=clean_date(raw['交易日期']);volume=num(raw['成交數量'])
        if d!=base or volume is None or volume<0:raise ValueError('block trade date or volume mismatch')
        if raw['交易時段'] not in ['一般','盤後']:raise ValueError('unknown block session')
        out.append({'Date':d,'product':raw['契約'],'contract':raw['到期月份(週別)'],
          'strike':num(raw.get('履約價格')) if raw['契約']=='TXO' else 0.,
          'kind':raw.get('買/賣權') if raw['契約']=='TXO' else '',
          'volume':volume,'session':raw['交易時段'],'executable':False})
    return out

def reference_rate(dataset,base,expiry,at):
    result={'annual_rate':None,'status':'unavailable','reason':'rate_source_missing','risk_free':False,
      'interpretation':'unsecured interbank reference, not account funding cost','interpolation':None}
    if not dataset:return result
    if aware(dataset['retrieved_at'])>aware(at):return dict(result,reason='not_yet_observed')
    rows=[r for r in dataset.get('rows',[]) if r['Date']<=base]
    if not rows:return dict(result,reason='no_rate_on_or_before_base')
    row=max(rows,key=lambda r:r['Date']);age=(date.fromisoformat(base)-date.fromisoformat(row['Date'])).days
    if age>10:return dict(result,reason='stale_rate',observation_date=row['Date'])
    days=(date.fromisoformat(expiry)-date.fromisoformat(base)).days
    rates={int(k):v/100 for k,v in row.get('tenor_percent',{}).items() if v is not None}
    if not rates:
        rates={d:row[k]/100 for d,k in [(1,'overnight_percent'),(7,'one_week_percent'),(14,'two_week_percent'),(21,'three_week_percent')] if row.get(k) is not None}
    low=max((d for d in rates if d<=days),default=None);high=min((d for d in rates if d>=days),default=None)
    if low is None or high is None:return dict(result,reason='no_bracketing_tenors',observation_date=row['Date'])
    rate=rates[low] if low==high else rates[low]+(rates[high]-rates[low])*(days-low)/(high-low)
    return dict(result,annual_rate=rate,status='reference_only',reason=None,days=days,
      observation_date=row['Date'],bracket_days=[low,high],interpolation='none' if low==high else 'linear quoted-rate interpolation; 30/60/90-day tenor approximations',
      source_record_id=dataset.get('_id'),available_at=dataset['retrieved_at'],compounding='simple ACT/365 assumption')

def pdf_calendar_rows(blob,spec):
    if not blob.startswith(b'%PDF-') or hashlib.sha256(blob).hexdigest()!=spec['sha256']:raise ValueError('reviewed official calendar PDF changed or missing')
    dates=spec['closed_weekdays']
    if not dates or len(dates)!=len(set(dates)):raise ValueError('invalid reviewed calendar dates')
    if any(date.fromisoformat(d).year!=spec['year'] or date.fromisoformat(d).weekday()>4 for d in dates):raise ValueError('reviewed calendar year/weekday mismatch')
    return [{'Date':d,'label':'官方PDF非交易日','notes':['Only visually verified non-trading weekday cells; temporary closures not certified'],
      'historical_publication_verified':False} for d in dates]

def collect(ledger,fetch,cal,deadline):
    status={};base=cal.expected_close_date(aware(now()));today=now()[:10]
    def acquire(key,url,parse,metadata=None,**options):
        if time.monotonic()>=deadline:status[key]={'status':'deferred','reason':'acquisition_deadline'};return
        try:
            values=fetch.get(url,key,max_attempts=options.pop('max_attempts',2),**options);rows=parse(values)
            identity=save_dataset(ledger,key,rows,metadata=dict({'url':url,'first_observed_only':True},**(metadata or {})))
            status[key]={'status':'ok','rows':len(rows),'record_id':identity}
        except Exception as e:status[key]={'status':'failed','error':str(e)}
    acquire('company_shares',SHARES,parse_shares)
    acquire('dividend_decisions',DECISIONS,parse_decisions)
    acquire('capital_reductions',REDUCTIONS,parse_reductions)
    acquire('stock_daily_prices','https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL',lambda x:x)
    acquire('market_halts','https://openapi.twse.com.tw/v1/exchangeReport/TWTAWU',lambda x:x)
    d=base.replace('-','/')
    acquire('options_dated',f'https://www.taifex.com.tw/cht/3/optDataDown?down_type=1&commodity_id=TXO&queryStartDate={d}&queryEndDate={d}',lambda x:parse_options_daily(x,base),json_data=False,encoding='cp950')
    acquire('block_trades_dated',f'https://www.taifex.com.tw/cht/3/dlProductOrderDown?queryStartDate={d}&queryEndDate={d}',lambda x:parse_block_daily(x,base),
      metadata={'base_date':base,'quantity_convention':'official one-sided contracts; no division by two'},binary=True)
    rate_issues=[]
    acquire('money_market_rates',CBC_CSV,lambda text:parse_money_rates(text,rate_issues),json_data=False,encoding='utf-8-sig')
    if rate_issues:
        ledger.append('source_anomaly','money_market_rates:'+digest(rate_issues),{'source':'money_market_rates','observed_at':now(),'quarantined_rows':rate_issues})
        status['money_market_rates']['quarantined_rows']=len(rate_issues)
    acquire('overnight_rates',CBC_ON,parse_overnight,json_data=False)
    # Public ZIP contains the official fixing history, distinct from bank quotes.
    try:
        if time.monotonic()<deadline:
            html=fetch.get(TAIBOR,'taibor_index',json_data=False,max_attempts=2)
            links=re.findall(r'href="(/taiborDaily/DownloadAll\?id=\d+)"',html)
            if not links:raise ValueError('TAIBOR public attachment not found')
            blob=fetch.get('https://www.ba.org.tw'+links[0],'taibor_attachment',binary=True,max_attempts=2)
            import zipfile
            texts=[]
            with zipfile.ZipFile(io.BytesIO(blob)) as z:
                for info in z.infolist():
                    if info.filename.lower().endswith('.csv') and info.file_size<2_000_000:
                        texts.append(z.read(info).decode('cp950'))
            rows=parse_taibor_text('\n'.join(texts));identity=save_dataset(ledger,'taibor_rates',rows,metadata={'url':TAIBOR,'attachment_url':'https://www.ba.org.tw'+links[0]})
            status['taibor_rates']={'status':'ok','rows':len(rows),'record_id':identity}
    except Exception as e:status['taibor_rates']={'status':'failed','error':str(e)}
    for year in range(2019,int(base[:4])+1):
        key=f'exdiv_history_{year}';prior=latest(ledger,key)
        required_end=base if year==int(base[:4]) else f'{year}-12-31'
        if prior and prior.get('metadata',{}).get('coverage_end','')>=required_end:continue
        end=base.replace('-','') if year==int(base[:4]) else f'{year}1231'
        url=f'https://www.twse.com.tw/rwd/zh/exRight/TWT49U?startDate={year}0101&endDate={end}&response=json'
        acquire(key,url,lambda j,y=year:parse_exdiv_history(j,y),metadata={'coverage_start':f'{year}-01-01','coverage_end':base if year==int(base[:4]) else f'{year}-12-31'})
    # Annual calendars and public fee/rule sources are preserved as observed vintages.
    calendar_failures=0;calendar_budget_start=fetch.count
    evidence_path=ROOT/'config/calendar-evidence.json'
    calendar_evidence=json.loads(evidence_path.read_text('utf8')).get('years',{}) if evidence_path.exists() else {}
    # Reviewed immutable older artifacts are imported without extra HTTP calls.
    from .reviewed_history import load,annual_calendars
    reviewed,review_errors=load(ROOT,now())
    for year,spec in annual_calendars(reviewed).items():
        key=f'calendar_audit_{year}';hashes=sorted(s['sha256'] for s in spec['sources']);prior=latest(ledger,key)
        if prior and prior.get('metadata',{}).get('reviewed_artifact_hashes')==hashes:continue
        identity=save_dataset(ledger,key,spec['rows'],metadata={'year':year,'reviewed_artifact_hashes':hashes,
          'sources':spec['sources'],'first_observed_only':True,'special_closures_complete':False,'publication_time_verified':False})
        status[key]={'status':'ok','rows':len(spec['rows']),'record_id':identity,'http_requests':0}
    if review_errors:status['reviewed_history']={'status':'evidence_rejected','errors':review_errors}
    for year in reversed(range(2006,int(today[:4])+2)):
        key=f'calendar_audit_{year}';prior=latest(ledger,key)
        if prior and (year<int(today[:4]) or prior['retrieved_at'][:7]==today[:7]):continue
        remaining_calendar_requests=6-(fetch.count-calendar_budget_start)
        if remaining_calendar_requests<=0:break
        if str(year) in calendar_evidence:
            spec=calendar_evidence[str(year)]
            acquire(key,spec['url'],lambda blob,s=spec:pdf_calendar_rows(blob,s),binary=True,
              max_attempts=min(2,remaining_calendar_requests),metadata={'year':year,'url':spec['url'],'pdf_sha256':spec['sha256'],
                'extraction':spec['verification'],'special_closures_complete':False,'publication_time_verified':False})
            continue
        def calendar_rows(j,y=year):
            if str(j.get('stat','')).upper()!='OK' or not j.get('data'):raise ValueError('official calendar missing')
            out=[]
            for raw in j['data']:
                d=clean_date(raw[0])
                if int(d[:4])!=y:raise ValueError('official calendar year mismatch')
                out.append({'Date':d,'label':raw[1],'notes':raw[2:]})
            return out
        acquire(key,f'https://www.twse.com.tw/rwd/zh/holidaySchedule/holidaySchedule?date={year}0101&response=json',calendar_rows,max_attempts=min(2,remaining_calendar_requests))
        calendar_failures=calendar_failures+1 if status.get(key,{}).get('status')=='failed' else 0
        if calendar_failures>=3:break
    try:
        if time.monotonic()<deadline:
            html=fetch.get(FEES,'official_fee_schedule',json_data=False,max_attempts=2);parser=Rows();parser.feed(html)
            rows=[{'product_label':r[0],'official_cells':r} for r in parser.rows if r and any(k in ''.join(r) for k in ['臺股期貨','小型臺指期貨','微型臺指期貨','臺指選擇權'])]
            if not rows:raise ValueError('official fee product rows missing')
            save_dataset(ledger,'official_fees',rows,metadata={'url':FEES,'account_commission':None,'not_broker_commission':True})
            status['official_fees']={'status':'ok','rows':len(rows)}
    except Exception as e:status['official_fees']={'status':'failed','error':str(e)}
    ledger.append('public_collection_run',now(),{'at':now(),'status':status,'requests':fetch.count})
    return status

def report(ledger,datasets,frames,futures,at=None):
    at=at or now();base=str(frames['TAIEX'].iloc[-1]['date']) if 'TAIEX' in frames else at[:10]
    shares=datasets.get('company_shares',{});prior=[r for r in ledger.records('dataset') if r['source']=='company_shares']
    old={r['code']:r for r in prior[-2]['rows']} if len(prior)>1 else {};changes=[]
    for r in shares.get('rows',[]):
        if r['code'] in old and r['ordinary_shares']!=old[r['code']]['ordinary_shares']:
            changes.append({'code':r['code'],'prior':old[r['code']]['ordinary_shares'],'current':r['ordinary_shares'],
              'first_observed_at':shares['retrieved_at'],'effective_date_verified':False})
    rates=[]
    for future in futures:
        if future.get('session')!='一般' or not future.get('expiry') or future['expiry']<=base:continue
        choices=[]
        for key in ['taibor_rates','money_market_rates','overnight_rates']:
            result=reference_rate(datasets.get(key),base,future['expiry'],at);result['source']=key
            if result['annual_rate'] is not None:choices.append(result)
        chosen=choices[0] if choices else reference_rate(datasets.get('taibor_rates') or datasets.get('money_market_rates'),base,future['expiry'],at)
        chosen=dict(chosen,product=future['product'],contract=future['contract'],expiry=future['expiry'])
        if chosen['annual_rate'] is not None:
            spot=float(frames['TAIEX'].iloc[-1]['close']);chosen['simple_carry_reference_points']=spot*chosen['annual_rate']*chosen['days']/365
        rates.append(chosen)
    keys=['company_shares','dividend_decisions','capital_reductions','market_halts','stock_daily_prices','options_dated','block_trades_dated','money_market_rates','overnight_rates','taibor_rates','official_fees']
    coverage=[]
    for key in keys:
        ds=datasets.get(key,{})
        coverage.append({'source':key,'rows':len(ds.get('rows',[])),'available_at':ds.get('retrieved_at'),
          'record_id':ds.get('_id'),'url':ds.get('metadata',{}).get('url') or ds.get('metadata',{}).get('attachment_url'),
          'status':'observed' if ds else 'missing'})
    calendars=[{'year':int(k.rsplit('_',1)[-1]),'rows':len(v['rows']),'available_at':v['retrieved_at'],
      'source_record_id':v['_id'],'historical_vintage_verified':False} for k,v in datasets.items() if k.startswith('calendar_audit_')]
    decisions=datasets.get('dividend_decisions',{}).get('rows',[])
    return {'version':VERSION,'at':at,'base_date':base,'sources':coverage,'share_count':len(shares.get('rows',[])),
      'share_observation_date':max((r['Date'] for r in shares.get('rows',[])),default=None),'share_changes':changes,
      'index_effective_shares_certified':False,'dividend_decision_rows':len(decisions),
      'decisions_without_ex_date':sum(r.get('cash_per_share') is not None and r['cash_per_share']>0 for r in decisions),
      'capital_reductions':datasets.get('capital_reductions',{}).get('rows',[]),'rate_references':rates,
      'calendar_coverage':sorted(calendars,key=lambda x:x['year']),'historical_specs':[
        {'product':product,'observed_versions':len([r for r in ledger.records('official_spec') if r['product']==product]),'historical_effective_dates_verified':False}
        for product in ['TX','MTX','TMF','TXO']],
      'fee_rows':datasets.get('official_fees',{}).get('rows',[]),'account_commission':None,
      'source_anomalies':ledger.records('source_anomaly')[-10:],
      'limitations':['普通股股數含私募等差異，未認證為指數有效股數；異動生效日待稽核',
        '當前官方歷史表不是當時發布版本，不回填成歷史已知因子',
        '拆款／TAIBOR 是信用與期限參考；非無風險零息曲線或本人融資成本',
        '官方交易所費率與券商向本人收取的手續費不同','日曆及規格已保存來源，完整歷史制度稽核仍待逐條核對']}
