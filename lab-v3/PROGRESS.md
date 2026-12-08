# 持久化進度

目標：依 USER_REQUIREMENTS.txt 建立可驗證的市場研究實驗室；不得以測試或理論研究冒充獲利證據。

已完成實作：官方日資料／歷史指數蒐集、實際 MTX 契約歷史、SQLite 追加帳本、可重建的 gzip 分區、基準與機器學習研究、正式前瞻與影子預測、定價／Greeks／損益／風險、繁體中文網站及免費 Actions 工作。

本次首次正式前瞻發布時間：2026-12-07 21:43:39 Asia/Taipei。T+1 目標 2026-12-08；T+5 為 2026-12-14；T+20 為 2027-01-06。這些原始預測不能重算覆寫。

目前成熟度 R1，策略決策 NO_TRADE。首輪候選不晉升。歷史資料發布時間、商品規格變動、股利完整性、結算分布與可成交證據未完成，不能將回測或 Q 分布冒充實戰機率。

復原順序：讀本檔與 DELIVERY.md；檢查 reports/deployment.json 及 GitHub Actions；執行 `python -m pytest tests -q`；`python -m mel.run --collect --research`；`python -m mel.report`。找不到 SQLite 時會檢查分區校驗碼並自動重建。

待進行：必要資料的合法存取與 PIT 稽核、更多市場面向、除息與路線 C、結算 P 分布、路徑與觸及、經成本與流動性驗證的紙上策略、完整十二項進化能力、長期影子驗證。不得為達成表面驗收而補假資料。

完整檢查結果：reports/acceptance.json。遇中斷保留所有原始快照、失敗實驗、前瞻與更正紀錄。

2026-12-08：十大面向新增官方資料適配器、46 個有公式／版本／首次可得時間的因子及品質封鎖；新增多面向影子候選的 200 起點門檻。不得將這次修訂歷史資料當作過去已知，也不得宣稱十大面向已驗證完成。每輪因子與模型狀態由 reports/ten-domain-factors.json 及 reports/domain-model-readiness.json 產生。

2026-12-08 持續升級：event_routes/path_research/volatility/surface/futures_models/paper/diagnostics/adaptive/operations 已建立並整合；55 項測試通過。正式預測與憲章不改。最新資料與實際執行結果以雲端報告為準；後續優先核對歷史回補、網站、時序與正式紀錄。

2026-12-08 15:25 復原修正：一次長回補逾時後暴露舊匯出並行缺口；已改一致性 SQLite 快照、不可覆寫雜湊分區、跨程序清單鎖與原子寫入。最新遠端 12,917 筆紀錄、1,097 個原始快照及原始 6 筆預測已從乾淨檢查點核對；68 項測試通過。臺灣 M1B/M2、CPI、GDP 及失業率已接原始來源；資料品質逐輪計算。尚待最後雲端完整跑通及私人網站同步，不可提前宣告完成。
