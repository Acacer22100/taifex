"""Read-only historical fee/tax research; never an order or broker cost model."""
import json
from datetime import date
from decimal import Decimal
from .core import ROOT


def catalog():return json.loads((ROOT/'config/historical-cost-versions.json').read_text('utf8'))


def fee_component(sources,product,trade_date,purpose):
    date.fromisoformat(trade_date);c=catalog()
    if c['fee_effective_date']!='2013-04-01':raise ValueError('fee effective date requires renewed source review')
    if trade_date not in c['fee_boundary_dates'] or product not in ['TX','MTX'] or purpose not in ['transaction','clearing','delivery']:return None
    source=next((s for s in sources if s['id']==c['fee_source_id'] and s['kind']=='fee_rule'),None)
    if not source:return None
    regime='after' if trade_date>=c['fee_effective_date'] else 'before'
    return {'version_id':'fee2013_'+regime,'purpose':purpose,'value_twd':float(Decimal(c['fees'][regime][product][purpose])),
        'unit':c['fee_unit'],'source_id':source['id'],'source_sha256':source['sha256'],
        'broker_commission':False,'automatically_added_to_a_close':False,'historical_availability_certified':False}


def equity_tax_version(sources,product,trade_date,purpose='trade'):
    date.fromisoformat(trade_date)
    if product not in ['TX','MTX'] or purpose!='trade':return None
    available={s['id']:s for s in sources}
    for version in catalog()['equity_futures_tax_versions']:
        if trade_date<version['valid_from'] or trade_date>(version['valid_to'] or version['applicability_verified_through']):continue
        if any(s not in available for s in version['source_ids']):return None
        return dict(version,rate=float(Decimal(version['rate'])),
            tax_twd_per_million_contract_amount_per_side=float(Decimal(version['rate'])*Decimal('1000000')),
            tax_base='contract amount for an equity future trade, per side',
            source_sha256=[available[s]['sha256'] for s in version['source_ids']],
            actual_tax_paid_known=False,historical_availability_certified=False,evidence_available=True)
    return None


def boundary_audit(sources,month_sources):
    c=catalog();rows=[]
    for product in ['TX','MTX']:
        for d in c['fee_boundary_dates']:
            sid,ds=month_sources.get((product,int(d[:4]),int(d[5:7])),(None,{}))
            observed=[r for r in ds.get('rows',[]) if r['date']==d and r['contract']=='201304' and r['session']=='一般' and (r.get('volume') or 0)>0]
            if len(observed)>1:raise ValueError('ambiguous observed boundary trade')
            native=observed[0] if observed else {}
            components={p:fee_component(sources,product,d,p) for p in ['transaction','clearing','delivery']}
            tax=equity_tax_version(sources,product,d)
            rows.append({'product':product,'date':d,'contract':'201304','observed_trade':bool(native),
                'observed_daily_close':native.get('close'),'observed_volume':native.get('volume'),'trade_source_id':sid,
                'fee_components_by_purpose':components,'tax_version':tax,
                'delivery_fee_automatically_included':False,'aggregate_customer_cost':None,'actual_tax_paid':None,
                'broker_commission_known':False,'historical_multiplier_assumed':False,
                'status':'observed_trade_boundary_research' if native and all(components.values()) and tax else 'evidence_missing'})
    versions=[]
    for v in c['equity_futures_tax_versions']:
        observed=equity_tax_version(sources,'TX',v['valid_from'])
        versions.append(observed or dict(v,rate=None,evidence_available=False))
    return {'version':c['version'],'scope':'TX/MTX 2013-03-29 and 2013-04-01 research only','boundary_rows':rows,
        'observed_trade_rows':sum(r['observed_trade'] for r in rows),
        'fee_components_supported':sum(v is not None for r in rows for v in r['fee_components_by_purpose'].values()),
        'tax_versions':versions,'full_historical_costs_certified':False,'original_2008_2013_tax_approvals_obtained':False,
        'limitations':['交易經手、結算、交割費按用途分列，均為每口每邊交易所費用；不把三者機械加成一般平倉成本',
            '不是券商手續費，也未驗證使用者實際付費、稅額、歷史乘數或捨入；不回填到交易或紙上成交模型',
            '稅額示例僅每一百萬元契約金額、每邊的數學換算；日表收盤不是本人的實際成交價',
            '2008／2013 核准原函未取得；官方回顧、政府手冊及公會轉述分類保留，不能認證完整制度',
            '同為0.00002的2013、2016、2019版本仍分列；2019僅核對起始日，未向後推定所有後續日期',
            '只及TX／MTX股價類期貨；TXO權利金、交割稅與其他商品未知，不填零']}
