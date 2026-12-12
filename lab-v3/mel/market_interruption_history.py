"""Historical rule regression only; no order handling or market price repricing."""
from datetime import date,datetime,timedelta
from decimal import Decimal
from .core import TPE


def _intervals(sessions):
    if sessions is None:raise ValueError('actual underlying sessions required')
    out=[]
    for row in sessions:
        a,b=(datetime.fromisoformat(row[k]) for k in ['start','end'])
        if a.tzinfo is None or b.tzinfo is None:raise ValueError('timezone required')
        a,b=a.astimezone(TPE),b.astimezone(TPE)
        if b<=a or b.date()!=a.date():raise ValueError('positive same-day actual sessions required')
        out.append((a,b))
    out.sort()
    if any(out[i][0]<out[i-1][1] for i in range(1,len(out))):raise ValueError('overlapping sessions would inflate actual trading time')
    if len({a.date() for a,b in out})>1:raise ValueError('mixed session dates')
    return out


def actual_seconds(sessions):
    total=Decimal(0)
    for a,b in _intervals(sessions):
        d=b-a;total+=Decimal(d.days*86400+d.seconds)+Decimal(d.microseconds)/Decimal(1000000)
    return total


def regression_expiry_decision(sources,*,day,product,underlying_market,cause,sessions,next_business_day,
        basis='actual_underlying_trading_intervals',complete_sessions=False,official_suspension=False,
        is_expiry=True,security_id=None):
    """Apply a named historical snapshot to synthetic regression inputs only.

    Does not certify arbitrary-date applicability or an actual market event.
    """
    day=date.fromisoformat(day);next_day=date.fromisoformat(next_business_day)
    if next_day<=day:raise ValueError('verified next business day must follow expiry')
    have={s['id']:s for s in sources};required=['outage2015_amendment','outage2015_effective','outage_rollout','outage_index_formula']
    result={'synthetic_only':True,'actual_market_case':False,'historical_applicability_certified':False,'settlement_day':None}
    if any(s not in have for s in required):return dict(result,status='rule_evidence_missing')
    if cause=='typhoon':return dict(result,status='separate_exchange_closure_original_required')
    if cause=='TAIFEX_system_failure':return dict(result,status='different_exchange_system_rule_unreviewed')
    if not is_expiry:return dict(result,status='not_an_expiry_fixture')
    if cause=='individual_stock_material_information':
        effective=have['outage2015_effective']['individual_stock_material_info_effective_date']
        if str(day)<effective:return dict(result,status='not_yet_effective')
        if product not in ['STOCK_FUTURE','STOCK_OPTION'] or underlying_market not in ['TWSE','TPEX']:return dict(result,status='outside_individual_stock_scope')
        if not security_id or not official_suspension:return dict(result,status='individual_security_notice_required')
        return dict(result,status='defer_to_next_business_day',settlement_day=str(next_day),actual_underlying_seconds=None)
    if cause!='underlying_market_system_failure':return dict(result,status='unreviewed_trigger')
    if str(day)<have['outage2015_effective']['effective_date']:return dict(result,status='not_yet_effective')
    if product not in ['TX','MTX','TXO'] or underlying_market!='TWSE':return dict(result,status='outside_verified_market_product_scope')
    if not official_suspension:return dict(result,status='underlying_exchange_system_notice_required')
    if basis!='actual_underlying_trading_intervals' or not complete_sessions:raise ValueError('verified actual underlying intervals required; no wall-clock substitution')
    intervals=_intervals(sessions)
    if intervals and intervals[0][0].date()!=day:raise ValueError('expiry/session date mismatch')
    seconds=actual_seconds(sessions);defer=seconds<900
    return dict(result,status='defer_to_next_business_day' if defer else 'keep_current_settlement_day',
        settlement_day=str(next_day if defer else day),actual_underlying_seconds=float(seconds),
        sample_policy='defer; later normal rule still needs data' if defer else 'eligible actual index disclosures only; no invented ticks')


def regression_select_disclosure_ids(records,sessions,*,anchor_timestamp,normal_sample_cap,basis,complete_stream):
    """Synthetic eligibility test, not a certified price calculator.

    Rejects an exact left-cutoff observation when active time exceeds30minutes:
    endpoint treatment must be separately evidenced before real price replay.
    """
    if basis!='timestamped_index_disclosures' or not complete_stream:raise ValueError('complete timestamped index records required; no minute OHLC')
    if not isinstance(normal_sample_cap,int) or isinstance(normal_sample_cap,bool) or normal_sample_cap<1:raise ValueError('version-specific normal sample cap required')
    intervals=_intervals(sessions)
    if actual_seconds(sessions)<900:raise ValueError('below fifteen minutes: defer, do not price current expiry')
    anchor=datetime.fromisoformat(anchor_timestamp)
    if anchor.tzinfo is None:raise ValueError('explicit timestamped last official index required')
    anchor=anchor.astimezone(TPE);eligible=[];seen=set()
    for row in records:
        stamp=datetime.fromisoformat(row['timestamp'])
        if stamp.tzinfo is None:raise ValueError('timezone required')
        stamp=stamp.astimezone(TPE)
        if stamp in seen:raise ValueError('ambiguous duplicate index timestamp')
        seen.add(stamp)
        if any(a<=stamp<=b for a,b in intervals):eligible.append((stamp,row['id']))
    eligible.sort()
    if not eligible or eligible[-1][0]!=anchor:raise ValueError('anchor must be the explicit last eligible official index')
    remaining=timedelta(minutes=30);windows=[];cutoff=None
    for a,b in reversed(intervals):
        b=min(b,anchor)
        if b<=a:continue
        span=b-a
        if span>remaining:cutoff=b-remaining;windows.append((cutoff,b));break
        windows.append((a,b));remaining-=span
        if not remaining:break
    if cutoff is not None and any(t==cutoff for t,i in eligible):raise ValueError('exact left thirty-minute endpoint requires separate source verification')
    ids=[i for t,i in eligible if any(a<=t<=b for a,b in windows)]
    return ids[-normal_sample_cap:]  # Never interpolate or pad absent observations.


def audit(sources):
    have={s['id']:s for s in sources};versions=[]
    outage_ready=all(k in have for k in ['outage2015_amendment','outage2015_effective','outage_rollout','outage_index_formula'])
    for key,label in [('outage2015_amendment','增修訂公告，相關施行日另公告'),('outage2015_effective','證券市場系統異常規則'),('nifty2016_amendment','Nifty新增版本，施行日未驗'),('revision2019_attachment','2019原附件國內公式限定比對')]:
        s=have.get(key)
        if not s:continue
        versions.append({'id':key,'label':label,'publication_date':s['stated_publication_date'],'effective_date':s.get('effective_date'),
            'source_sha256':s['sha256'],'url':s['url'],'reviewed_pages':s.get('reviewed_pages',[]),'historical_availability_certified':False})
    effect=have.get('outage2015_effective')
    if effect:versions.append({'id':'material_information2016','label':'個股重大訊息指定條文','publication_date':effect['stated_publication_date'],
        'effective_date':effect['individual_stock_material_info_effective_date'],'source_sha256':effect['sha256'],'url':effect['url'],'reviewed_pages':[1],'historical_availability_certified':False})
    a=have.get('nifty2016_amendment',{});b=have.get('revision2019_attachment',{})
    left=a.get('domestic_calculation_signature',{});right=b.get('domestic_calculation_signature',{})
    clauses=[{'clause':k,'earlier_snapshot':v,'later_snapshot':right.get(k),'matches':v==right.get(k)} for k,v in left.items()]
    compared=bool(clauses) and all(r['matches'] for r in clauses) and bool(b.get('domestic_formula_comparison_verified'))
    return {'version':'market-interruption-history-v1','versions':versions,
        'rule_scope':'Historical TWSE-linked TX/MTX/TXO expiry rule regression; stock-trigger descriptors separate',
        'synthetic_boundary_examples':[{'label':'合成14:59','actual_underlying_seconds':899,'decision':'次一營業日','synthetic_only':True},
            {'label':'合成15:00','actual_underlying_seconds':900,'decision':'當日；僅實際合格指數','synthetic_only':True}] if outage_ready else [],
        'threshold_rule_evidence_complete':outage_ready,
        'observed_outage_cases':0,'observed_individual_halt_cases':0,'market_prices_recomputed':0,
        'domestic_formula_comparison':{'method':'manual visual review of hash-locked PDF pages, plus metadata consistency test',
            'source_ids':[a.get('id'),b.get('id')],'source_sha256':[a.get('sha256'),b.get('sha256')],
            'earlier_pages':[8,9],'later_pages':[13,14],'clauses':clauses,'reviewed_clauses_match':compared,
            'earlier_effective_date_verified':False,'immediately_prior_2019_version_verified':False,
            'full_attachment_verified':False,'is_TWSE_closure_evidence':False},
        'coverage_observations':{'earlier_foreign_products':['TOPIX','Nifty50'],'later_foreign_products':['TOPIX','DJIA','S&P500'],
            'domestic_legal_basis_lists_differ':True,'other_addition_removal_effective_dates_verified':False,
            'notice2019_reason':'Nifty50停止上市；不據此推定所有跨文件清單差異的發生日'},
        'price_recalculation_certified':False,'full_historical_version_chain_certified':False,
        'limitations':['15分鐘是標的證券市場的實際交易時間；不能用期貨交易時間或第一開盤至最後收盤的牆鐘差代替',
            '本批系統故障測例只及TWSE連動TX／MTX／TXO；TAIFEX自身故障、TPEX連動商品、外國指數及颱風須另證',
            '系統異常、個股重大訊息停牌、颱風休市分開；個股停牌不自動暫停整個指數期貨',
            '取樣只用實際交易區間與合格指數，最後指數為明確錨點；不填停市tick、不由301筆反推或補齊觀測',
            '合成測例不屬歷史市場、價格或前瞻樣本；真實中斷案例及價格復算仍0',
            '2016文件施行日另公告，未把發文日當生效日；2019僅覆核國內計算段落，完整版本鏈與其他附件內容未驗',
            '國內計算段落相符不表示產品法源清單相同；不把2019法令當同日TWSE颱風休市原件',
            '長區間精確左端點處理、原時間戳流、完整性及歷史tick仍需補證後才可做真實價格復算']}
