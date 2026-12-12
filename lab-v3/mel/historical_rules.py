"""Narrow historical boundary replays, never used by the forecast calendar."""
from datetime import date,timedelta
from .reviewed_history import closure_rows


def planned_calendar_audit(sources,observed_dates):
    rows=[]
    for source in sources:
        if source['kind']!='calendar_plan':continue
        for product in ['TX','MTX']:
            observed=observed_dates.get(product,set())
            suspended={r['Date']:r for r in closure_rows(sources,source['year'],product)}
            for key,opened in [('open_dates',True),('closed_dates',False)]:
                for d in source.get(key,[]):
                    traded=d in observed;proof=suspended.get(d,{})
                    status=('planned_open_observed' if traded else 'planned_open_later_suspended' if proof else 'planned_open_unverified') if opened else ('planned_closed_but_observed' if traded else 'planned_closed_no_observed_trade')
                    rows.append({'product':product,'date':d,'planned_open':opened,'observed_trade':traded,
                        'status':status,'plan_source_id':source['id'],'plan_sha256':source['sha256'],
                        'later_closure_source_ids':proof.get('notes',[]),
                        'later_closure_sha256':proof.get('supporting_evidence_sha256',[]),
                        'historical_availability_certified':False})
    return rows


def settlement_reform_2008(sources,datasets,trade_dates,native_contract_dates):
    """Replay only November/December 2008 TX/MTX/TXO; do not price settlement."""
    source=next((s for s in sources if s['id']=='settlement_reform2008_attachment' and s['kind']=='settlement_rule'),None)
    result={'scope':'TX/MTX/TXO 200811 and 200812 boundary only','rows':[],
        'source_id':source['id'] if source else None,'source_sha256':source['sha256'] if source else None,
        'historical_price_recalculation_certified':False,'all_products_and_versions_certified':False,
        'historical_availability_certified':False,
        'limitations':['僅核對 200811／200812 日期適用邊界；不認證其他月份、商品或後續修訂',
            'TX／MTX 使用各契約實際日盤成交日期；TXO 尚無當時選擇權最後成交日實證',
            '最後結算價僅列官方結果；缺當時成分股開盤成交與分鐘指數，不宣稱獨立重算',
            '13:45／13:30 為規章文字，未以 2008 逐筆成交驗證收盤時間；現行混合商品表頭不證明 TMF 當時存在']}
    if not source:return result
    if (source.get('effective_date'),source.get('first_revised_final_price_contract'))!=('2008-11-21','200812'):
        raise ValueError('2008 reform boundary requires renewed review')
    result.update(publication_date=source['stated_publication_date'],effective_date=source['effective_date'],
        first_revised_final_price_contract=source['first_revised_final_price_contract'])
    for contract in ['200811','200812']:
        year,month=int(contract[:4]),int(contract[4:]);first=date(year,month,1)
        last_trade=first+timedelta(days=(2-first.weekday())%7+14)
        future_days=sorted(d for d in trade_dates.get('TX',set()) if d>str(last_trade))
        revised=contract>='200812'
        expected=str(last_trade) if revised else (future_days[0] if future_days else None)
        for product in ['TX','MTX','TXO']:
            key='option_final_history' if product=='TXO' else 'future_final_history'
            ds=datasets.get(key,{})
            official=[r for r in ds.get('rows',[]) if r['contract']==contract and r.get('product')==('TXO' if product=='TXO' else 'TAIEX_future_index')]
            if len(official)>1:raise ValueError('ambiguous official boundary settlement')
            row=official[0] if official else {};native=native_contract_dates.get((product,contract),set())
            observed_last=max(native) if native else None
            result['rows'].append({'product':product,'contract':contract,'regime':'revised_closing_window' if revised else 'prior_opening_window',
                'rule_last_trade_date':str(last_trade),'observed_last_trade_date':observed_last,
                'last_trade_date_matches':observed_last==str(last_trade) if observed_last else None,
                'expected_final_settlement_date':expected,'official_final_settlement_date':row.get('Date'),
                'settlement_date_matches':expected is not None and expected==row.get('Date'),
                'current_same_day_backcast_matches':str(last_trade)==row.get('Date') if row else None,
                'official_final_settlement':row.get('final_settlement'),'official_result_source_id':ds.get('_id'),
                'cutoff_taipei_from_rule':'13:30' if revised else '13:45','cutoff_observed':False,
                'product_rule_pages':source.get('product_rule_pages',{}).get(product,[]),
                'price_recalculated':False,'historical_availability_certified':False})
    result['settlement_dates_matched']=sum(r['settlement_date_matches'] for r in result['rows'])
    result['native_last_trade_dates_matched']=sum(r['last_trade_date_matches'] is True for r in result['rows'])
    return result
