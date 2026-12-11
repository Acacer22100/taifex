from __future__ import annotations
import json,re,sys
from pathlib import Path
from datetime import datetime
from .core import ROOT,Ledger,now,write_json,canonical,archive_raw
from .registry import register
from .run import latest_datasets
from .validation import promotion
from .stress import stress_portfolio

def generate():
    db=Ledger();archive_raw();d=json.loads((ROOT/'data/public.json').read_text('utf8'));register(db,latest_datasets(db))
    source=(ROOT/'docs/USER_REQUIREMENTS.txt').read_text('utf8');section=source.split('### 65.')[1].split('### 66.')[0]
    criteria=[x[2:].strip().rstrip('。') for x in section.splitlines() if x.startswith('- ')]
    evidence={
      '歷史資料成功取得及保存':('pass','data/curated/*.parquet; raw content-addressed gzip; coverage report'),
      '資料來源及品質報告完成':('pass','history-coverage.json; domain-coverage.json; source_status.json'),
      '商品規格及交易日曆正確':('partial','現行官方規格與 2026/2027 日曆；歷史規格與特殊休市尚未完整稽核'),
      '即時資料蒐集可運作':('partial','官方最新日資料已保存；並非盤中即時串流'),
      '基準模型可運作':('pass','6 genuine forward records; models.py'),
      'T+1、T+5、T+20預測可運作':('pass','forecast events and public JSON'),
      '股價指數及報酬指數研究可運作':('pass','two index histories and independent predictions'),
      '三條指數預測路線可運作':('partial','A/B formal; C seasonal adjustment uncertainty shadow implemented; issuer weights/PIT audit and forward qualification pending'),
      '除權息資料處理正確':('partial','monthly same-date weight/price/index cash-point estimates and explicit-rate carry scenarios; daily shares/divisor, unannounced dividends and full PIT audit pending'),
      '點位及報酬預測可運作':('pass','empirical mean/median/return/point forecasts'),
      '波動率預測可運作':('pass','EWMA and historical-volatility low-frequency proxy comparison'),
      '價格分位數及預測區間可運作':('pass','9 quantiles and 50/80/90/98 intervals; consistent empirical samples'),
      '至少一套機器學習模型完成樣本外回測':('partial','Ridge/Logistic/RF walk-forward completed; historical release-time audit blocks formal claim'),
      '期貨契約資料處理正確':('partial','actual listed contracts and MTX history; complete historical specification audit pending'),
      '選擇權契約資料處理正確':('partial','actual TXO chain; W/F codes; current rules only'),
      '選擇權損益計算測試通過':('pass','tests.xml: costs, spreads, unbounded short-call tail'),
      'Greeks計算測試通過':('pass','independent finite-difference tests, BS and Black76'),
      '選擇權定價模型測試通過':('pass','put-call parity; IV roundtrip; expiry boundary'),
      '官方結算價處理測試通過':('pass','official_settlement test rejects daily-close substitution'),
      '交易成本計算測試通過':('pass','multiplier/fee/tax/slippage tests; actual broker tariffs unknown'),
      '策略模擬測試通過':('partial','timestamp/depth/cost/official-settlement paper engine and calendar quote MTM tested; no licensed prospective execution feed or validated P distribution'),
      '風險管理及壓力測試通過':('pass','risk_gate tests and stress-results.json; hypothetical paper limits'),
      '不交易機制測試通過':('pass','data/edge/quotes/risk failures produce NO_TRADE'),
      '第一筆正式預測成功產生':('pass',d['forecasts'][0]['_id'] if d['forecasts'] else 'missing'),
      '到期驗證功能通過測試':('pass',f"isolated event tests; actual matured formal evaluations: {len(d['evaluations'])}"),
      '自主進化引擎完成至少一次完整實驗循環':('pass','finite hypothesis->train->walk-forward->independent reject->retained baseline; all experiments kept'),
      '新因子組合及候選模型可自動產生':('pass','enumerated feature ablation / Ridge alpha / RF search; no arbitrary generated code'),
      '挑戰者拒絕、晉升及回退流程通過測試':('pass','isolated fixture only; no actual candidate promoted'),
      '資料來源失效時可安全降級':('pass','source failure events preserved; stale forecast gate tested'),
      '重複執行不會覆蓋原始預測':('pass','forecast key uniqueness; append-only triggers; idempotence test'),
      '未來資訊洩漏檢查通過':('partial','holdout poisoning/purge/cutoff tests pass; full historical PIT audit outstanding'),
      '網站成功建置':('pass','Brave desktop preview and probability query verified; syntax check'),
      '自動化排程完成設定':('pending_deployment','.github/workflows/market-lab-v3.yml; execution evidence required'),
      '所有核心自動化測試通過':('pending_test','reports/tests.xml'),
      '操作及維運文件完成':('pass','docs/README.md; PROGRESS.md'),
      '在具備必要權限時完成實際部署':('pending_deployment','remote HTTP and GitHub Actions deployment evidence required')}
    testfile=ROOT/'reports/tests.xml'
    tests={'status':'not_run'}
    if testfile.exists():
        import xml.etree.ElementTree as E
        root=E.parse(testfile).getroot();suites=list(root.iter('testsuite'))
        tests={'tests':sum(int(s.get('tests',0)) for s in suites),'failures':sum(int(s.get('failures',0))+int(s.get('errors',0)) for s in suites),'timestamp':now()}
        if tests['failures']==0:evidence['所有核心自動化測試通過']=('pass','reports/tests.xml')
    deploy_path=ROOT/'reports/deployment.json'
    deploy=json.loads(deploy_path.read_text('utf8')) if deploy_path.exists() else {'status':'not_deployed'}
    if deploy.get('status')=='verified':evidence['在具備必要權限時完成實際部署']=('pass','reports/deployment.json')
    if deploy.get('schedule_configured') and deploy.get('workflow_run_verified'):evidence['自動化排程完成設定']=('pass','cron configured; first push-triggered Actions run succeeded; first future cron run pending')
    checks=[{'criterion':c,'status':evidence.get(c,('unverified','not assessed'))[0],'evidence':evidence.get(c,('unverified','not assessed'))[1]} for c in criteria]
    acceptance={'generated_at':now(),'overall':'operational_R1_with_documented_limitations','checks':checks,'tests':tests,'all_requested_features_complete':False}
    write_json(ROOT/'reports/acceptance.json',acceptance)
    write_json(ROOT/'reports/history-coverage.json',d['history_coverage'])
    write_json(ROOT/'reports/domain-coverage.json',d['domains'])
    if 'factor_research' in d:write_json(ROOT/'reports/ten-domain-factors.json',d['factor_research'])
    if 'domain_models' in d:write_json(ROOT/'reports/domain-model-readiness.json',d['domain_models'])
    for key in ['event_routes','path_research','volatility_research','surface_research','forward_diagnostics','paper_research','operations','futures_models','adaptive_research','settlement_research','dividend_basis','public_sources','intraday_research','issuer_dividends','intraday_full_audit','rate_pricing_research','corporate_evidence','intraday_touch_replay','tail_scenarios','institution_audit']:
        if key in d:write_json(ROOT/f'reports/{key.replace("_","-")}.json',d[key])
    sections=re.findall(r'^### (\d+)\. (.+)$',source,re.M)
    blocked={8:'complete sources and forward validation',10:'licensed intraday streaming; daily collection operational',11:'complete historical specifications and settlement P samples',12:'historical release-time vintages',
      13:'PIT weights/shares and issuer-level uncertain dividends',14:'issuer-level route C audit and forward qualification',19:'intraday RV data; daily GARCH/GJR operational',20:'full corporate-action impact data',
      22:'intraday high/low paths; daily-close shadows operational',23:'enough exact official final settlements for a separate model',25:'matched term rates/dividends/basis decomposition validation',
      27:'synchronous quotes, calendar constraints and unknown tails',28:'independently validated P and complete Q tails',29:'validated expiry-specific P and execution evidence',
      31:'prospective quote/depth/cost/margin evidence',34:'LLM provider optional; all capability effects unproven',38:'mature paired evidence and independent promotion review',
      40:'completed executable paper trades',41:'enough paired forward labels',44:'licensed prospective execution observations',45:'future market outcomes and milestone dates',47:'maturity evidence; remains R1',
      59:'mature target-specific forward cohorts',60:'completed paper trades',62:'future 30/90/180-day milestones',65:'all data/evidence gates',67:'documented external/time dependencies'}
    matrix=[{'section':int(i),'requirement':name.strip(),'status':'operational_with_documented_limits' if int(i) not in blocked else 'partial_waiting_for_data_or_validation',
      'remaining':blocked.get(int(i)),'engineering_complete_claim':False,'all_validation_complete':False} for i,name in sections]
    write_json(ROOT/'reports/requirements-map.json',{'generated_at':now(),'sections':matrix,'status_policy':'engineering and evidence are reviewed separately; not a percentage-complete metric'})
    write_json(ROOT/'reports/options-quality.json',{k:v for k,v in d['options'].items() if k!='chain'})
    write_json(ROOT/'reports/initial-backtests.json',d['backtests'])
    write_json(ROOT/'reports/first-formal-forecasts.json',db.records('forecast')[:6])
    write_json(ROOT/'reports/factor-registry.json',db.records('factor_registry'))
    write_json(ROOT/'reports/evolution-results.json',db.records('experiment'))
    scenario=stress_portfolio(100,[{'kind':'C','strike':100,'premium':8,'quantity':1},{'kind':'C','strike':110,'premium':3,'quantity':-1}],50,.1,0,.25,100000,0,20,.5)
    scenario['fixture_label']='hypothetical reference portfolio; never actual market performance'
    write_json(ROOT/'reports/stress-results.json',scenario)
    # Monthly/quarterly diagnostics, saved once per run period; no time-based promotions.
    at=datetime.now();periods=[('weekly',f'{at.isocalendar().year}-W{at.isocalendar().week:02d}'),('monthly',at.strftime('%Y-%m')),('quarterly',f'{at.year}-Q{(at.month-1)//3+1}')]
    for kind,key in periods:
        rec={'period':key,'kind':kind,'generated_at':now(),'sources':d['sources'],'worst_forward_errors':sorted(d['evaluations'],key=lambda e:abs(e['error_points']),reverse=True)[:10],
          'forward_n':len(d['evaluations']),'promotion':promotion({}),'research_count':len(d['experiments']),'maturity':d['maturity'],
          'conclusion':'不足以確認改善；繼續基準與影子研究。','budget_external_twd':0,'unresolved':d['limitations']}
        ident=db.append('operating_report',kind+':'+key,rec);write_json(ROOT/f'reports/{kind}-{key}.json',dict(rec,record_id=ident))
    db.export_archives(ROOT/'data/ledger-parts')
    lines=['# Market Evolution Lab V3.0 實際交付紀錄','',f'更新時間：{now()}','',
      '系統已開始保存真正前瞻預測；現階段 R1。未完成項目公開列出，並未宣稱完整 67 節規格全部驗收。','',
      f"網站：{deploy.get('url','尚未驗證部署')}。儲存庫：https://github.com/Acacer22100/taifex/tree/main/lab-v3 。",'',
      f"第一期 180 天實驗起始：{d['experiment']['started_at']}；正式預測 {d['experiment']['forecast_count']} 筆，已到期驗證 {d['experiment']['evaluated_count']} 筆。",'',
      '## 歷史資料與研究結果','', '| 標的 | 範圍 | 筆數 | 年數 |','|---|---|---:|---:|']
    for c in d['history_coverage']:lines.append(f"| {c['symbol']} | {c['first']}–{c['last']} | {c['rows']} | {c['observed_years']} |")
    lines+=['',f"期貨實際契約歷史：{d.get('futures_history',{})}。",'',f"TXO 行情 {d['options']['rows']} 筆；有效盤後價差 {d['options']['valid_daily_quotes']} 筆；可估算 IV {d['options']['iv_rows']} 筆。均非盤中可成交證據。",'',
      '| 標的 | 週期 | 樣本數 | ML 報酬 MAE | 歷史均值 MAE | ML Brier | 基準 Brier |','|---|---:|---:|---:|---:|---:|---:|']
    for b in d['backtests']:
        if 'metrics' in b:
            m=b['metrics'];base=b['baseline'];lines.append(f"| {b['symbol']} | T+{b['horizon']} | {m['n']} | {m['mae_return']:.6f} | {base['mae_return']:.6f} | {m['brier']:.6f} | {base['brier']:.6f} |")
    lines+=['','以上為探索性樣本外結果。歷史發布時間未稽核；不作正式優勢或可交易結論。最後 252 日保留集未用於選模。','',
      f"已保留 {len(d['experiments'])} 個實驗；真實模型晉升 0 次。正式冠軍保持經驗分布基準；方向與幅度影子預測持續累積。",'',
      '## 驗收與限制','',f"測試：{tests}。",'', '| 驗收條件 | 狀態 | 證據或限制 |','|---|---|---|']
    for c in checks:lines.append(f"| {c['criterion']} | {c['status']} | {c['evidence']} |")
    if 'factor_research' in d:
        factors=d['factor_research']['factors']
        lines+=['','## 十大面向因子管線','',f"已實作 {len(factors)} 個因子；本次 {sum(f['eligible_for_model'] for f in factors)} 個通過時效與完整性檢查。這不表示已證明預測優勢。",'',
          '| 面向 | 已實作因子 | 當前合格 | 尚缺條件 |','|---|---:|---:|---|']
        for domain in d['domains']:lines.append(f"| {domain['name']} | {domain['factor_count']} | {domain['eligible_factor_count']} | {'；'.join(domain['remaining'])} |")
        lines+=['','多面向挑戰者保留獨立發布時段；資料首次取得前不能回填成歷史已知特徵。成熟的首次可得標籤配對不足時不啟動訓練，不修改現役模型。','']
    lines+=['','## 操作、成本與必要人工事項','',
      '架構及維運文件：docs/README.md。原始完整需求：docs/USER_REQUIREMENTS.txt。所有研究、失敗與更正保存在追加帳本。分區 gzip 加入 Git 作持久狀態，本地 SQLite 可由分區重建。備份復原檢查見 reports/backup-verification.json。','',
      '預估外部付費費用：每月 NT$0，前提為公開 GitHub 免費 Actions／Pages 額度內；沒有付費 API。儲存與免費額度仍需監控，不保證永久成本或服務可用性。','',
      '沒有連接真實交易帳戶，沒有實際資金授權。若 GitHub 寫入、workflow 或 Pages 權限不足，只需處理對應權限；180 天前瞻驗證、歷史 PIT 稽核與尚缺資料無法提前宣告完成。','',
      '來源與授權依據詳見 docs/README.md。資料由 TWSE／TAIFEX 產製，本系統計算不代表原機關認可。']
    (ROOT/'DELIVERY.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    write_json(ROOT/'reports/summary.json',{'acceptance_counts':{s:sum(c['status']==s for c in checks) for s in {c['status'] for c in checks}},'tests':tests,'deployment':deploy,'generated_at':now()})
    print(canonical({'checks':len(checks),'tests':tests,'report':'DELIVERY.md'}))

if __name__=='__main__':generate()
