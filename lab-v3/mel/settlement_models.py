"""Exact official final-settlement history, separate from daily-close targets."""
from __future__ import annotations
from html.parser import HTMLParser
from datetime import datetime,date
import re
import numpy as np
from .core import now,day,num,digest
from .models import crps

VERSION='official-final-settlement-empirical-v1'

class OfficialTable(HTMLParser):
    def __init__(self):super().__init__();self.active=False;self.finished=False;self.depth=0;self.cell=None;self.buffer=[];self.headers=[];self.cells=[]
    def handle_starttag(self,tag,attrs):
        if tag=='table':
            if self.active:self.depth+=1
            elif not self.finished and 'table_f' in dict(attrs).get('class','').split():self.active=True;self.depth=1
        if self.active and tag in ['td','th']:
            if self.cell:self.finish_cell()
            self.cell=tag;self.buffer=[]
    def finish_cell(self):
        value=re.sub(r'\s+',' ',''.join(self.buffer)).strip()
        (self.headers if self.cell=='th' else self.cells).append(value);self.cell=None;self.buffer=[]
    def handle_endtag(self,tag):
        if self.active and tag in ['td','th'] and self.cell:self.finish_cell()
        if self.active and tag=='table':
            self.depth-=1
            if self.depth==0:self.active=False;self.finished=True
    def handle_data(self,data):
        if self.active and self.cell:self.buffer.append(data)

def parse_history(html,kind):
    parser=OfficialTable();parser.feed(html);headers=parser.headers;cells=parser.cells
    expected='TXO' if kind=='option' else 'TX/MTX/TMF'
    index=next((i for i,h in enumerate(headers) if expected in re.sub(r'\s+','',h)),None)
    if index is None or index<2:raise ValueError('official settlement product header mismatch')
    width=len(headers);rows=[]
    if width<3:raise ValueError('official settlement schema missing')
    for i in range(0,len(cells)-width+1,width):
        raw=cells[i:i+width]
        if not re.fullmatch(r'\d{4}/\d{1,2}/\d{1,2}',raw[0]) or not re.fullmatch(r'\d{6}(?:[WF]\d)?',raw[1]):continue
        value=num(raw[index])
        if value is None or value<=0:continue
        rows.append({'Date':day(raw[0]),'contract':raw[1],'final_settlement':value,'kind':kind,
          'product':'TXO' if kind=='option' else 'TAIEX_future_index','source_header':headers[index],
          'target_type':'official_final_index_settlement','historical_publication_verified':False})
    if not rows:raise ValueError('no actual official final-settlement observations')
    return sorted(rows,key=lambda r:(r['Date'],r['contract']))

def contract_class(code):return 'friday_weekly' if 'F' in code else 'wednesday_weekly' if 'W' in code else 'monthly'

def training_labels(frame,settlements,horizon,kind):
    index={d:i for i,d in enumerate(frame.date)};p=frame.close.values;rows=[]
    for s in settlements:
        i=index.get(s['Date'])
        if i is None or i<horizon or s['kind']!=kind:continue
        origin=i-horizon
        rows.append({'base_date':str(frame.iloc[origin].date),'target_date':s['Date'],'contract':s['contract'],
          'contract_class':contract_class(s['contract']),'base_price':float(p[origin]),'actual_final_settlement':s['final_settlement'],
          'return':s['final_settlement']/p[origin]-1})
    return sorted(rows,key=lambda r:r['target_date'])

def exploratory(frame,settlements,kind,horizon):
    rows=training_labels(frame,settlements,horizon,kind);holdout=str(frame.iloc[-252].date) if len(frame)>252 else str(frame.iloc[0].date);out=[];last={}
    for row in rows:
        cls=row['contract_class']
        if row['target_date']>=holdout or row['base_date']<last.get(cls,''):continue
        train=[r['return'] for r in rows if r['contract_class']==cls and r['target_date']<row['base_date']][-240:]
        if len(train)<60:continue
        samples=row['base_price']*(1+np.asarray(train));lo,hi=np.quantile(samples,[.05,.95])
        out.append({'base_date':row['base_date'],'target_date':row['target_date'],'contract_class':cls,'training_n':len(train),
          'actual_final_settlement':row['actual_final_settlement'],'absolute_error':abs(float(samples.mean())-row['actual_final_settlement']),
          'crps':crps(samples,row['actual_final_settlement']),'coverage90':int(lo<=row['actual_final_settlement']<=hi)})
        last[cls]=row['target_date']
    return {'kind':kind,'horizon':horizon,'status':'completed_exploratory' if out else 'insufficient_history','predictions':out,
      'holdout_from':holdout,'label':'official final settlement, never daily close','historical_publication_audit':False,'promotion_allowed':False}

def run(ledger,datasets,frames,calendar,options,research=False):
    frame=frames.get('TAIEX');at=now();states=[];backtests=[]
    if frame is None:return {'status':'missing_price_history','states':[]}
    base=str(frame.iloc[-1].date);spot=float(frame.iloc[-1].close)
    for kind,key in [('option','option_final_history'),('future','future_final_history')]:
        ds=datasets.get(key,{});settlements=ds.get('rows',[])
        if research:
            for h in [1,5,20]:
                fp=digest([VERSION,kind,h,settlements,list(frame.date),list(map(float,frame.close))]);prior=[r for r in ledger.records('settlement_backtest') if r['experiment_key']==fp]
                if prior:backtests.append(prior[-1]);continue
                rec=exploratory(frame,settlements,kind,h);rec.update(experiment_key=fp,version=VERSION,at=now());ledger.append('settlement_backtest',fp,rec);backtests.append(rec)
        contracts=options.get('listed_contracts',[]) if kind=='option' else sorted({r.get('ContractMonth(Week)') for r in datasets.get('futures',{}).get('rows',[]) if r.get('Contract') in ['TX','MTX','TMF']})
        for contract in contracts:
            state={'kind':kind,'contract':contract,'target_type':'official_final_index_settlement','status':'blocked'}
            try:
                target=calendar.expiry(contract);future=[calendar.advance(base,i) for i in range(1,61)]
                if target not in future:raise ValueError('expired or beyond bounded 60-session forecast range')
                if at>=future[0]+'T08:45:00+08:00':raise ValueError('first future session already started')
                h=future.index(target)+1;labels=training_labels(frame,settlements,h,kind);cls=contract_class(contract)
                train=[r for r in labels if r['target_date']<=base and r['contract_class']==cls][-240:]
                if len(train)<60:raise ValueError('insufficient exact official settlement history in matching contract class')
                forecast_key=f'{VERSION}:{kind}:{contract}:{base}'
                if not ledger.has_key('settlement_shadow',forecast_key):
                    endpoints=spot*(1+np.array([r['return'] for r in train]));quantiles=np.quantile(endpoints,[.01,.05,.1,.25,.5,.75,.9,.95,.99])
                    rec={'version':VERSION,'kind':kind,'contract':contract,'contract_class':cls,'base_date':base,'base_price':spot,'target_date':target,'remaining_sessions':h,
                      'issued_at':at,'data_cutoff':max(ds.get('retrieved_at',at),max(frame.retrieved_at)),'target_type':'official_final_index_settlement',
                      'source_record_id':ds.get('_id'),'training_n':len(train),'training_dates':[[r['base_date'],r['target_date']] for r in train],
                      'endpoint_samples':endpoints.tolist(),'expected_price':float(endpoints.mean()),'p_up':float(np.mean(endpoints>spot)),
                      'quantiles':dict(zip(['P01','P05','P10','P25','P50','P75','P90','P95','P99'],quantiles.tolist())),
                      'research_type':'true_forward_official_final_settlement_shadow','distribution_validated':False,'executable_expected_values_enabled':False,
                      'limitations':['historical release/rule audit pending','monthly/Wednesday/Friday cohorts kept separate','overlapping train origins do not imply independent samples','unseen tails unknown']}
                    ledger.append('settlement_shadow',forecast_key,rec)
                state.update(status='shadow_saved',remaining_sessions=h,training_n=len(train))
            except ValueError as e:state['reason']=str(e)
            states.append(state)
        for f in [r for r in ledger.records('settlement_shadow') if r['kind']==kind]:
            if ledger.has_key('settlement_shadow_evaluation',f['_id']):continue
            match=next((r for r in settlements if r['Date']==f['target_date'] and r['contract']==f['contract']),None)
            if not match:continue
            value=match['final_settlement'];ledger.append('settlement_shadow_evaluation',f['_id'],{'forecast_id':f['_id'],'target_date':f['target_date'],'kind':kind,
              'actual_final_settlement':value,'absolute_error':abs(f['expected_price']-value),'crps':crps(f['endpoint_samples'],value),'source_record_id':ds['_id'],'verified_at':now()})
    if not research:backtests=ledger.records('settlement_backtest')[-6:]
    return {'version':VERSION,'states':states,'forecasts':ledger.records('settlement_shadow')[-30:],'evaluations':ledger.records('settlement_shadow_evaluation'),
      'backtests':backtests,'validated_for_expected_value':False,'daily_close_substitution':False,
      'coverage':[{'kind':kind,'rows':len(datasets.get(key,{}).get('rows',[]))} for kind,key in [('future','future_final_history'),('option','option_final_history')]]}
