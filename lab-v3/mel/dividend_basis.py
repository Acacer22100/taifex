"""Forward-only announced cash-dividend estimates and daily carry scenarios.

Month-end S0*w0/P0 coefficients are frozen estimates, not current index shares
or an official divisor. No unknown total dividend or executable fair value.
"""
from __future__ import annotations
from datetime import date, datetime
from html.parser import HTMLParser
import math, re
from .core import now, day, num, TPE
from .domains import latest, save_dataset

VERSION='monthly-anchor-dividend-carry-v1'
WEIGHT_DATE_URL='https://www.taifex.com.tw/cht/2/weightedPriceIndex'
WEIGHTS_URL='https://www.taifex.com.tw/cht/2/weightedPropertion'
MAX_ANCHOR_DAYS=45
RATES=(0.,.02,.04)

def aware(value):
    result=datetime.fromisoformat(value)
    if result.tzinfo is None:raise ValueError('timezone required')
    return result.astimezone(TPE)

class Rows(HTMLParser):
    def __init__(self):super().__init__();self.rows=[];self.cells=None;self.buffer=None
    def handle_starttag(self,tag,attrs):
        if tag=='tr':self.cells=[]
        if tag in ('td','th') and self.cells is not None:self.buffer=[]
    def handle_data(self,value):
        if self.buffer is not None:self.buffer.append(value)
    def handle_endtag(self,tag):
        if tag in ('td','th') and self.buffer is not None:
            self.cells.append(re.sub(r'\s+',' ',''.join(self.buffer)).strip());self.buffer=None
        if tag=='tr' and self.cells is not None:self.rows.append(self.cells);self.cells=None

def parse_weight_date(html):
    text=re.sub(r'<[^>]+>',' ',html)
    match=re.search(r'資料日期\s*[：:]\s*(\d{4}/\d{1,2}/\d{1,2})',text)
    if not match:raise ValueError('official weight date not found')
    result=day(match[1]);date.fromisoformat(result)
    return result

def parse_weights(html,anchor_date,minimum_rows=500):
    if '市值佔' not in re.sub(r'\s+','',html) or '大盤比重' not in re.sub(r'\s+','',html):
        raise ValueError('official constituent weight headers missing')
    parser=Rows();parser.feed(html);out={};ranks=set()
    for cells in parser.rows:
        for i in range(0,len(cells)-3,4):
            rank,code,name,weight=cells[i:i+4]
            if not re.fullmatch(r'[1-9]\d{3}',code) or not weight.endswith('%'):continue
            if not re.fullmatch(r'(?:[1-9]\d*|[1-9]\d{0,2}(?:,\d{3})+)',rank):
                raise ValueError('invalid constituent rank')
            ordinal=int(rank.replace(',',''))
            if ordinal in ranks:raise ValueError('duplicate constituent rank')
            ranks.add(ordinal)
            value=num(weight)
            if code in out:raise ValueError('duplicate constituent code')
            if value is None or not 0<=value<=100:raise ValueError('invalid constituent weight')
            out[code]={'Code':code,'Name':name,'Date':anchor_date,'weight':value/100}
    if ranks!=set(range(1,len(out)+1)):
        raise ValueError('incomplete constituent rank sequence')
    if len(out)<minimum_rows or not .995<=sum(r['weight'] for r in out.values())<=1.005:
        raise ValueError('incomplete constituent weights; never renormalize missing members')
    return sorted(out.values(),key=lambda r:r['Code'])

def parse_prices(j,anchor_date):
    if j.get('stat')!='OK' or day(j.get('date',''))!=anchor_date:raise ValueError('anchor price date mismatch')
    prices={};index=None
    for table in j.get('tables',[]):
        fields=table.get('fields',[])
        if '指數' in fields and '收盤指數' in fields:
            for row in table.get('data',[]):
                if row[fields.index('指數')]=='發行量加權股價指數':index=num(row[fields.index('收盤指數')])
        if '證券代號' in fields and '收盤價' in fields:
            for row in table.get('data',[]):
                code=row[fields.index('證券代號')];value=num(row[fields.index('收盤價')])
                if code in prices:raise ValueError('duplicate anchor stock price')
                prices[code]=value if value is not None and value>0 else None
    if index is None or index<=0 or not prices:raise ValueError('anchor index or stock prices missing')
    return index,prices

def collect(ledger,fetch):
    observed=now();anchor_date=parse_weight_date(fetch.get(WEIGHT_DATE_URL,'index_weight_date',json_data=False,max_attempts=2))
    if anchor_date>observed[:10]:raise ValueError('future constituent date')
    rows=parse_weights(fetch.get(WEIGHTS_URL,'index_constituent_weights',json_data=False,max_attempts=2),anchor_date)
    prior=latest(ledger,'index_dividend_anchor')
    same=bool(prior and prior.get('metadata',{}).get('anchor_date')==anchor_date and
              [(r['Code'],r['weight']) for r in prior['rows']]==[(r['Code'],r['weight']) for r in rows])
    if same:return {'status':'ok','rows':len(rows),'anchor_date':anchor_date,'reused_anchor':True,'record_id':prior['_id']}
    url=f'https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date={anchor_date.replace("-","")}&type=ALLBUT0999&response=json'
    j=fetch.get(url,'index_anchor_prices_'+anchor_date,max_attempts=2)
    index,prices=parse_prices(j,anchor_date)
    # Confirm the date label did not roll while fetching the separate weight page.
    if parse_weight_date(fetch.get(WEIGHT_DATE_URL,'index_weight_date',json_data=False,max_attempts=2))!=anchor_date:
        raise ValueError('constituent month changed during acquisition; retry next cycle')
    for row in rows:row['close']=prices.get(row['Code'])
    record=save_dataset(ledger,'index_dividend_anchor',rows,at=now(),metadata={
      'anchor_date':anchor_date,'index_close':index,'weight_sum':sum(r['weight'] for r in rows),
      'weights_url':WEIGHTS_URL,'weight_date_url':WEIGHT_DATE_URL,'prices_url':url,
      'method':'S0*w0/P0; monthly frozen share/divisor coefficient approximation',
      'historical_publication_verified':False,'refresh':'check month and weight values on every full collection'})
    return {'status':'ok','rows':len(rows),'anchor_date':anchor_date,'record_id':record,'reused_anchor':False}

def build(datasets,frames,futures,at=None,source_checks=None,expected_date=None):
    at=at or now();cutoff=aware(at);source_checks=source_checks or {}
    anchor=datasets.get('index_dividend_anchor',{});dividends=datasets.get('dividends',{})
    problems=[]
    for name,ds in [('index_dividend_anchor',anchor),('dividends',dividends)]:
        if not ds or not ds.get('retrieved_at') or aware(ds['retrieved_at'])>cutoff:
            problems.append(name+'_unavailable_as_of_cutoff')
    frame=frames.get('TAIEX');spot=None;base_date=None
    if frame is not None and len(frame):
        spot=num(frame.iloc[-1]['close']);base_date=str(frame.iloc[-1]['date'])
    if not spot or not base_date or base_date>cutoff.date().isoformat():problems.append('spot_unavailable')
    meta=anchor.get('metadata',{});anchor_date=meta.get('anchor_date');s0=num(meta.get('index_close'))
    if not anchor_date or not s0 or s0<=0 or base_date and anchor_date>base_date:problems.append('invalid_anchor')
    unavailable=bool(problems)
    if not unavailable and (date.fromisoformat(base_date)-date.fromisoformat(anchor_date)).days>MAX_ANCHOR_DAYS:problems.append('stale_monthly_anchor')
    if base_date and expected_date and base_date!=expected_date:problems.append('stale_spot')
    checked=source_checks.get('dividends') or dividends.get('retrieved_at')
    if checked and (cutoff-aware(checked)).total_seconds()>4*86400:problems.append('stale_dividend_source')
    usable=not unavailable;coeff={};weights={}
    if usable:
        for row in anchor['rows']:
            price=num(row.get('close'));weight=num(row.get('weight'))
            weights[row['Code']]=weight
            if row.get('Date')==anchor_date and price and price>0 and weight is not None and 0<=weight<=1:
                coeff[row['Code']]=s0*weight/price
    events=[];seen=set()
    if usable:
        for raw in dividends['rows']:
            try:
                code=str(raw['Code']);ex=day(raw['Date']);date.fromisoformat(ex)
            except (KeyError,ValueError,TypeError):continue
            kind=raw.get('Exdividend','');cash=num(raw.get('CashDividend'))
            fund=code.startswith('00');member=code in weights
            is_stock=bool(re.fullmatch(r'[1-9]\d{3}',code))
            reasons=[];key=(code,ex,kind)
            if key in seen:reasons.append('duplicate_announcement')
            seen.add(key)
            if not fund and is_stock and not member:reasons.append('not_in_month_end_constituents')
            if not fund and is_stock and member and code not in coeff:reasons.append('anchor_price_missing')
            if cash is None or cash<0:reasons.append('cash_dividend_missing_or_invalid')
            eligible=is_stock and ('息' in kind or cash is None or cash>0)
            estimate=coeff[code]*cash if member and code in coeff and cash is not None and cash>=0 and not reasons else None
            events.append({'code':code,'name':raw.get('Name'),'ex_date':ex,'action':kind,'cash':cash,
              'asset_type':'ETF_or_fund' if fund else 'stock' if is_stock else 'other_security',
              'anchor_member':member,'anchor_weight':weights.get(code),'anchor_price':next((r.get('close') for r in anchor['rows'] if r['Code']==code),None),
              'anchor_date':anchor_date,'points_per_cash_unit':coeff.get(code),'cash_points_estimate':estimate,
              'eligible_cash_event':eligible,'other_action_present':'權' in kind,'quality_reasons':reasons,
              'announcement_time':None,'first_observed_at':dividends['retrieved_at'],'source_record_id':dividends.get('_id')})
    # Any repeated key is ambiguous, including the first occurrence. Never count twice.
    counts={}
    for event in events:
        key=(event['code'],event['ex_date'],event['action']);counts[key]=counts.get(key,0)+1
    for event in events:
        if counts[(event['code'],event['ex_date'],event['action'])]>1:
            event['cash_points_estimate']=None
            if 'duplicate_announcement' not in event['quality_reasons']:event['quality_reasons'].append('duplicate_announcement')
    contracts=[]
    for future in futures:
        expiry=future.get('expiry');reasons=list(problems);selected=[];basis=None;scenarios=[]
        if usable and expiry:selected=[e for e in events if e['eligible_cash_event'] and base_date<e['ex_date']<=expiry]
        good=[e for e in selected if e['cash_points_estimate'] is not None]
        partial=sum(e['cash_points_estimate'] for e in good) if usable else None
        complete=usable and len(good)==len(selected)
        total=partial if complete else None
        partial_reason=[] if complete else ['announced_cash_component_incomplete']
        if future.get('session')!='一般':reasons.append('night_session_has_no_matched_spot')
        if future.get('date')!=base_date:reasons.append('spot_future_date_mismatch')
        if not expiry or not base_date or expiry<=base_date:reasons.append('expired_or_unknown_expiry')
        settlement=num(future.get('settlement'))
        if settlement is None or settlement<=0:reasons.append('settlement_missing')
        if not reasons:
            basis=settlement-spot;days=(date.fromisoformat(expiry)-date.fromisoformat(base_date)).days
            for rate in RATES:
                carry=spot*math.expm1(rate*days/365)
                div_fv=sum(e['cash_points_estimate']*math.exp(rate*(date.fromisoformat(expiry)-date.fromisoformat(e['ex_date'])).days/365) for e in good)
                reference=spot+carry-div_fv
                scenarios.append({'annual_rate':rate,'rate_type':'assumed_flat_continuous_rate_not_observed_curve',
                  'carry_points':carry,'dividend_future_value_points':div_fv,'conditional_reference_price':reference,
                  'residual_points':settlement-reference,'dividend_input_scope':'all_announced_cash_events_priced' if complete else 'priced_announced_component_only'})
        contracts.append({'date':future.get('date'),'product':future.get('product'),'contract':future.get('contract'),
          'expiry':expiry,'session':future.get('session'),'spot_close':spot,'daily_settlement':settlement,'basis_points':basis,
          'eligible_events':len(selected),'priced_events':len(good),'coverage_fraction':len(good)/len(selected) if selected else None,
          'event_codes':[e['code'] for e in selected],'priced_component_points':partial,'announced_cash_points_estimate':total,
          'unannounced_dividend_points':None,'total_expected_dividend_points':None,'other_corporate_action_points':None,
          'rate_scenarios':scenarios,'status':'ready_estimate' if not reasons and complete else 'partial_estimate' if scenarios else 'blocked_or_partial','quality_reasons':reasons+partial_reason,
          'futures_data_source':future.get('data_source'),'futures_source_record_id':future.get('source_record_id'),
          'futures_first_observed_at':future.get('first_observed_at'),
          'executable':False,'quote_alignment':'same reported date; spot close and daily settlement are not synchronous executable quotes'})
    return {'version':VERSION,'generated_at':at,'status':'unavailable' if unavailable else 'stale' if problems else 'ready_estimate',
      'quality_reasons':problems,'base_date':base_date,'anchor_date':anchor_date,'anchor_index_close':s0,
      'anchor_constituents':len(weights),'anchor_priced_constituents':len(coeff),'anchor_weight_sum':meta.get('weight_sum'),
      'anchor_record_id':anchor.get('_id'),'dividends_record_id':dividends.get('_id'),
      'anchor_first_observed_at':anchor.get('retrieved_at'),'dividends_first_observed_at':dividends.get('retrieved_at'),
      'dividends_last_checked_at':checked,'source_urls':{'weights':WEIGHTS_URL,'weights_date':WEIGHT_DATE_URL,
        'prices':meta.get('prices_url'),'dividends':'https://openapi.twse.com.tw/v1/exchangeReport/TWT48U_ALL'},
      'method':'estimated cash points = same-month-end index * constituent weight * announced cash / same-month-end stock price',
      'rate_scenario_annual_rates':list(RATES),'day_count':'ACT/365; continuous compounding; ex-date cash deduction, not payment-date financing',
      'events':sorted(events,key=lambda e:(e['ex_date'],e['code'])),'contracts':contracts,
      'route_c_formal_enabled':False,'historical_publication_verified':False,'promotion_allowed':False,
      'limitations':['月末權重、股價及指數同日配對，係數凍結；不是當前官方股數或除數',
        '公司行動、成分調整與除數變動可能使估算偏離；權息併案只估現金部分',
        '已公告事件涵蓋率不代表未來全部股利完整度；未公告股利及其他公司行動仍未知',
        '0%、2%、4% 是假設連續複利利率；未使用配對市場利率曲線',
        '殘差含未公告股利、時間差及估算誤差，不是錯價、套利或可成交訊號',
        '當前首次取得的公告與月末資料不得回填進過去的預測或歷史可用資訊']}
