from .core import now,digest

def register(ledger,datasets):
    definitions=[('r1','技術分析','一日動能可能延續或反轉','log(Pt/Pt-1)','U'),
      ('r5','技術分析','一週動能可能具增量預測價值','log(Pt/Pt-5)','U'),
      ('r20','技術分析','月動能可能具狀態相依性','log(Pt/Pt-20)','U'),
      ('vol20','市場情緒','波動群聚','sample_std(log_returns,20)','U'),
      ('vol60','市場情緒','中期波動基準','sample_std(log_returns,60)','U'),
      ('ma20','技術分析','均值回歸或趨勢偏離','Pt/mean(Pt-19:Pt)-1','U')]
    for fid,category,hypothesis,method,kind in definitions:
        rec={'factor_id':fid,'name':fid,'category':category,'hypothesis':hypothesis,'source':'official TAIEX / TAIEX_TR daily close',
          'publication_time':None,'acquisition_time':'see source price records','method':method,'observation_period':fid,
          'markets':['TAIEX','TAIEX_TR'],'horizons':[1,5,20],'quality':'historical release audit pending; forward snapshots timestamped',
          'missing_values':'exclude training rows; block forecasts when insufficient; never zero-impute','version':'price-only-v1',
          'out_of_sample_results':'backtest events by data/model hash','forward_results':'shadow evaluation events',
          'incremental_value':'ablation experiment events; not presumed positive','computational_cost':'O(n)','variable_class':kind}
        ledger.append('factor_registry',fid+':v1',rec)
    return ledger.records('factor_registry')
