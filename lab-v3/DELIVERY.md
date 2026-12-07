# Market Evolution Lab V3.0 實際交付紀錄

更新時間：2026-12-07T22:22:24.353232+08:00

系統已開始保存真正前瞻預測；現階段 R1。未完成項目公開列出，並未宣稱完整 67 節規格全部驗收。

網站：https://acacer22100.github.io/taifex/lab-v3/。儲存庫：https://github.com/Acacer22100/taifex/tree/main/lab-v3 。

第一期 180 天實驗起始：2026-12-07T21:43:39.178660+08:00；正式預測 6 筆，已到期驗證 0 筆。

## 歷史資料與研究結果

| 標的 | 範圍 | 筆數 | 年數 |
|---|---|---:|---:|
| TAIEX | 2006-01-02–2026-12-07 | 5143 | 20.93 |
| TAIEX_TR | 2006-01-02–2026-12-07 | 5143 | 20.93 |

期貨實際契約歷史：{'continuous_series': 'research factors only; unadjusted/difference/ratio separated', 'contracts': 787, 'execution_backtest_enabled': False, 'first': '2006-01-02', 'historical_spec_audit': False, 'last': '2026-12-07', 'nonpositive_settlement_rows_excluded_from_continuous': 16850, 'products': ['MTX'], 'rolls': 251, 'rows': 47648}。

TXO 行情 6646 筆；有效盤後價差 925 筆；可估算 IV 697 筆。均非盤中可成交證據。

| 標的 | 週期 | 樣本數 | ML 報酬 MAE | 歷史均值 MAE | ML Brier | 基準 Brier |
|---|---:|---:|---:|---:|---:|---:|
| TAIEX | T+1 | 756 | 0.008576 | 0.008553 | 0.246677 | 0.246596 |
| TAIEX | T+5 | 152 | 0.019658 | 0.019567 | 0.240853 | 0.242106 |
| TAIEX | T+20 | 38 | 0.051722 | 0.051633 | 0.234424 | 0.235766 |
| TAIEX_TR | T+1 | 756 | 0.008585 | 0.008566 | 0.246032 | 0.245951 |
| TAIEX_TR | T+5 | 152 | 0.019759 | 0.019632 | 0.239158 | 0.237309 |
| TAIEX_TR | T+20 | 38 | 0.051822 | 0.051457 | 0.228076 | 0.223419 |

以上為探索性樣本外結果。歷史發布時間未稽核；不作正式優勢或可交易結論。最後 252 日保留集未用於選模。

已保留 8 個實驗；真實模型晉升 0 次。正式冠軍保持經驗分布基準；方向與幅度影子預測持續累積。

## 驗收與限制

測試：{'tests': 28, 'failures': 0, 'timestamp': '2026-12-07T22:22:20.210337+08:00'}。

| 驗收條件 | 狀態 | 證據或限制 |
|---|---|---|
| 歷史資料成功取得及保存 | pass | data/curated/*.parquet; raw content-addressed gzip; coverage report |
| 資料來源及品質報告完成 | pass | history-coverage.json; domain-coverage.json; source_status.json |
| 商品規格及交易日曆正確 | partial | 現行官方規格與 2026/2027 日曆；歷史規格與特殊休市尚未完整稽核 |
| 即時資料蒐集可運作 | partial | 官方最新日資料已保存；並非盤中即時串流 |
| 基準模型可運作 | pass | 6 genuine forward records; models.py |
| T+1、T+5、T+20預測可運作 | pass | forecast events and public JSON |
| 股價指數及報酬指數研究可運作 | pass | two index histories and independent predictions |
| 三條指數預測路線可運作 | partial | A/B active; C calculation tested but missing weights and dividend uncertainty |
| 除權息資料處理正確 | partial | cash/other actions and ETF separation; missing PIT weights and unannounced-dividend model |
| 點位及報酬預測可運作 | pass | empirical mean/median/return/point forecasts |
| 波動率預測可運作 | pass | EWMA and historical-volatility low-frequency proxy comparison |
| 價格分位數及預測區間可運作 | pass | 9 quantiles and 50/80/90/98 intervals; consistent empirical samples |
| 至少一套機器學習模型完成樣本外回測 | partial | Ridge/Logistic/RF walk-forward completed; historical release-time audit blocks formal claim |
| 期貨契約資料處理正確 | partial | actual listed contracts and MTX history; complete historical specification audit pending |
| 選擇權契約資料處理正確 | partial | actual TXO chain; W/F codes; current rules only |
| 選擇權損益計算測試通過 | pass | tests.xml: costs, spreads, unbounded short-call tail |
| Greeks計算測試通過 | pass | independent finite-difference tests, BS and Black76 |
| 選擇權定價模型測試通過 | pass | put-call parity; IV roundtrip; expiry boundary |
| 官方結算價處理測試通過 | pass | official_settlement test rejects daily-close substitution |
| 交易成本計算測試通過 | pass | multiplier/fee/tax/slippage tests; actual broker tariffs unknown |
| 策略模擬測試通過 | partial | theoretical same-expiry multileg payoff tested; executable paper strategy not validated |
| 風險管理及壓力測試通過 | pass | risk_gate tests and stress-results.json; hypothetical paper limits |
| 不交易機制測試通過 | pass | data/edge/quotes/risk failures produce NO_TRADE |
| 第一筆正式預測成功產生 | pass | 5e5fd55c4e365f1f6a22cf017b0ae6c200363b6a3ba7300cc208cedc2c2739cd |
| 到期驗證功能通過測試 | pass | synthetic isolated fixture; no real target has matured yet |
| 自主進化引擎完成至少一次完整實驗循環 | pass | finite hypothesis->train->walk-forward->independent reject->retained baseline; all experiments kept |
| 新因子組合及候選模型可自動產生 | pass | enumerated feature ablation / Ridge alpha / RF search; no arbitrary generated code |
| 挑戰者拒絕、晉升及回退流程通過測試 | pass | isolated fixture only; no actual candidate promoted |
| 資料來源失效時可安全降級 | pass | source failure events preserved; stale forecast gate tested |
| 重複執行不會覆蓋原始預測 | pass | forecast key uniqueness; append-only triggers; idempotence test |
| 未來資訊洩漏檢查通過 | partial | holdout poisoning/purge/cutoff tests pass; full historical PIT audit outstanding |
| 網站成功建置 | pass | Brave desktop preview and probability query verified; syntax check |
| 自動化排程完成設定 | pass | cron configured; first push-triggered Actions run succeeded; first future cron run pending |
| 所有核心自動化測試通過 | pass | reports/tests.xml |
| 操作及維運文件完成 | pass | docs/README.md; PROGRESS.md |
| 在具備必要權限時完成實際部署 | pass | reports/deployment.json |

## 操作、成本與必要人工事項

架構及維運文件：docs/README.md。原始完整需求：docs/USER_REQUIREMENTS.txt。所有研究、失敗與更正保存在追加帳本。分區 gzip 加入 Git 作持久狀態，本地 SQLite 可由分區重建。備份復原檢查見 reports/backup-verification.json。

預估外部付費費用：每月 NT$0，前提為公開 GitHub 免費 Actions／Pages 額度內；沒有付費 API。儲存與免費額度仍需監控，不保證永久成本或服務可用性。

沒有連接真實交易帳戶，沒有實際資金授權。若 GitHub 寫入、workflow 或 Pages 權限不足，只需處理對應權限；180 天前瞻驗證、歷史 PIT 稽核與尚缺資料無法提前宣告完成。

來源與授權依據詳見 docs/README.md。資料由 TWSE／TAIFEX 產製，本系統計算不代表原機關認可。
