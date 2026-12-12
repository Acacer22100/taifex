'use strict';
function engineeringPanel(){
 const a=D.intraday_full_audit||{},r=D.rate_pricing_research||{},c=D.corporate_evidence||{},p=D.intraday_touch_replay||{},t=D.tail_scenarios||{},h=D.institution_audit||{};
 const root='https://acacer22100.github.io/taifex/lab-v3/';
 const link=(path,label)=>`<a href="${root}${esc(path)}" target="_blank" rel="noopener">${esc(label)}</a>`;
 return `<div class="section-head"><h2>工程驗收與資料邊界</h2><span>研究功能與完整模型驗收分開</span></div>`+
 notice('排程已加入提前發布與補救；實際延遲仍須跨日核對。'+link('reports/scheduler-latency.json','批次準備延遲紀錄')+'。這是提交前的準備時間，並非網站可見時間。')+
 `<h2>所有已保存日期的完整對帳</h2><div class="grid three">${metric('已查核交易日',n(a.audited_days,0),'全部已保存契約、履約價與日夜盤')}${metric('契約／時段組合',n(a.series_checked,0),'包含官方零成交列')}${metric('待審價格或資料組合',n(a.review_series,0),'差異保留；已查核不等於全相符')}</div>`+
 notice(`來源待補 ${n(a.source_pending_files,0)}；${esc(a.status||'尚未啟用')}。成交量另扣指定日期官方鉅額；單式委託簿價格與分配腿價分列。`)+
 table(['交易日','組合','成交量相符','零成交','價格／資料待審'],(a.days||[]).map(x=>[x.trade_date,n(x.series,0),n(x.regular_volume_matches,0),n(x.inactive_series,0),n(x.review_series,0)]))+
 `<p>${link('data/curated/intraday-full-audit.parquet','完整逐列對帳')} · ${link('reports/intraday-full-audit.json','差異與來源報告')}</p>`+
 `<p>${link('reports/unpriced-series-diagnosis.json','12 組無單式成交價格的逐案補證')}：已找到官方行情參考值規則，仍保留日表對應與每組開盤參考價待驗；參考值不視為實際成交價。</p>`+
 `<h2>期限利率定價情境</h2><p>已算出 ${n(r.iv_rows,0)} 筆情境 IV；選擇權鏈可切換零利率與觀測信用利率。這不是無風險曲線。</p>`+
 table(['商品／契約','利率日','期限年率','持有成本','已公告除息到期值','殘差','完整股利'],(r.carry_scenarios||[]).map(x=>[esc(x.product+' '+x.contract),x.rate_reference?.observation_date,pct(x.rate_reference?.annual_rate,4),n(x.carry_points),n(x.announced_dividend_future_value_points),n(x.residual_points),'未知']))+
 notice((r.limitations||[]).map(esc).join('；'))+
 `<h2>月末缺價與股數異動證據</h2>`+
 table(['公司','月末','官方月表結果','當日成交股數','前次有收盤價日期','前次價格（不代填）'],(c.missing_anchor_prices||[]).map(x=>[esc(x.code+' '+x.name),x.anchor_date,esc(x.status),n(x.official_anchor_row?.volume_shares,0),x.prior_observed_close?.Date,n(x.prior_observed_close?.close)]))+
 table(['公司','先前普通股數','新普通股數','前次觀測','本次觀測','指數生效日'],(c.observed_share_changes||[]).map(x=>[esc(x.code+' '+x.name),n(x.before,0),n(x.after,0),fmt(x.observed_after),fmt(x.observed_by),'未證實']))+
 notice((c.limitations||[]).map(esc).join('；'))+
 `<h2>多門檻首次觸價與缺口</h2><p>已處理 ${n(p.audited_trade_dates,0)} 日；${esc(p.status)}。下表為最早可見月份的歷史樣本，固定早／晚切分日 ${esc(p.fixed_split_date)}，兩段都屬歷史重播。</p>`+
 table(['商品','時段','門檻','歷史區段','樣本數','向上觸價比例','向下觸價比例','同分鐘雙向'],(p.summary||[]).map(x=>[x.product,x.session,pct(x.threshold,1),x.historical_split==='earlier'?'較早':'較晚',x.sessions,pct(x.up_frequency),pct(x.down_frequency),x.ambiguous_same_minute]))+
 table(['最新交易日／商品','契約','時段','門檻','首次上觸分鐘','首次下觸分鐘','先後','同契約前日缺口'],(p.latest_front_rows||[]).map(x=>[x.trade_date+' '+x.product,x.contract,x.session,pct(x.threshold,1),x.up_first_minute,x.down_first_minute,esc(x.order),pct(x.open_gap_from_previous_day_close)]))+
 notice((p.limitations||[]).map(esc).join('；'))+`<p>${link('data/curated/intraday-touch-replay.parquet','完整觸價明細')}</p>`+
 `<h2>假設 Q 尾端情境</h2><p>通過節點重定價、質量與均值檢查的曲線：${n(t.validated_slices,0)}；完整市場 Q、P 與可成交期望值仍未啟用。</p>`+
 table(['契約','時段','狀態','通過情境','最大節點誤差','右尾二次動差上界'],(t.slices||[]).map(x=>[x.contract,x.session,esc(x.status),(x.scenarios||[]).length,n(Math.max(0,...(x.scenarios||[]).map(s=>s.max_node_repricing_error)),8),x.right_tail_second_moment_unbounded_under_assumption?'無有限上界':'依情境／未通過']))+
 notice((t.limitations||[]).map(esc).join('；'))+
 `<h2>歷史日曆、規格與結算稽核</h2>`+
 table(['年度','實際價格日期數','日曆／價格比較','原年表缺價格日','補公告後缺價格日','表列休市但有價格','歷史發布版本'],(h.calendar_matrix||[]).map(x=>[x.year,x.actual_dates,esc(x.status),(x.annual_only_calendar_only_dates||x.calendar_only_dates||[]).length,(x.calendar_only_dates||[]).length,(x.calendar_missing_dates||[]).length,'未認證']))+
 table(['商品','目前設定乘數','規格首次觀測','歷史規格生效日'],(h.product_versions||[]).map(x=>[x.product,x.current_config_multiplier,fmt(x.observed_at),'未知']))+
 table(['期貨商品','年度','實際日盤日期數','日曆／成交日比較','原年表差異日','補公告後差異日'],(h.futures_calendar_matrix||[]).filter(x=>x.actual_dates).map(x=>[x.product,x.year,x.actual_dates,esc(x.status),(x.annual_only_calendar_only_dates||x.calendar_only_dates||[]).length+(x.annual_only_calendar_missing_dates||x.calendar_missing_dates||[]).length,(x.calendar_only_dates||[]).length+(x.calendar_missing_dates||[]).length]))+
 `<p>已驗證 ${n((h.reviewed_history_sources||[]).filter(x=>x.official_source!==false).length,0)} 份官方歷史原檔與 ${n((h.reviewed_history_sources||[]).filter(x=>x.official_source===false).length,0)} 份研究鎖定輸入；後者不是官方原件。依市場區分證據，原年表及補充公告結果分列。較早年度與完整制度版本仍待查。</p>`+
 table(['證據','適用年度','種類／性質','原稿標示日期','實際取得時間','來源原頁／鎖定檔'],(h.reviewed_history_sources||[]).map(x=>[esc(x.id),x.year,esc(x.kind)+(x.official_source===false?'（研究者衍生）':''),esc(x.stated_publication_date||x.stated_publication_month||'未標示'),fmt(x.observed_at),`<a href="${esc(x.url)}" target="_blank" rel="noopener">來源</a>`]))+
 `<h3>計畫開市與後續實際停市</h3><p>年表與開休市調整公告保留原定安排；後續颱風原公告及實際日盤成交另列。政府補行上班不直接視為交易證據。</p>`+
 table(['商品','日期','原定安排','當日成交','後續休市原公告','核對結果'],(h.planned_calendar_audit||[]).map(x=>[x.product,x.date,x.planned_open?'交易':'非交易',x.observed_trade?'有':'未觀測',(x.later_closure_source_ids||[]).map(esc).join('、'),esc(x.status)]))+
 `<h3>2008 年結算改制邊界</h3><p>公告 2008/11/7、施行 11/21，新最後結算價自 200812 契約適用。僅驗證 TX／MTX／TXO 的 200811、200812 日期；不代表所有歷史制度已齊。</p>`+
 table(['商品','契約','實際最後成交日','規則最後交易日','官方最後結算日','規則最後結算日','結算日期相符','官方結算值（未重算）'],(h.settlement_reform_2008?.rows||[]).map(x=>[x.product,x.contract,x.observed_last_trade_date||'未取得',x.rule_last_trade_date,x.official_final_settlement_date,x.expected_final_settlement_date,x.settlement_date_matches?'是':'待驗',n(x.official_final_settlement)]))+
 notice((h.settlement_reform_2008?.limitations||[]).map(esc).join('；'))+
 `<h3>2013 費用與期交稅版本</h3><p>使用 3/29、4/1 真實日盤日期；交易所交易、結算與交割費逐用途分列，均為每口每邊，不加總為一般平倉費或個人券商手續費。</p>`+
 table(['商品／日期','日表收盤（非本人成交）','日盤量','交易經手費','結算費','交割費（用途另列）','稅率版本','每百萬元契約金額每邊稅額示例'],(h.historical_cost_boundary?.boundary_rows||[]).map(x=>[x.product+' '+x.date,n(x.observed_daily_close),n(x.observed_volume,0),n(x.fee_components_by_purpose?.transaction?.value_twd),n(x.fee_components_by_purpose?.clearing?.value_twd),n(x.fee_components_by_purpose?.delivery?.value_twd),esc(x.tax_version?.id||'缺證據'),n(x.tax_version?.tax_twd_per_million_contract_amount_per_side)]))+
 table(['稅率版本','生效起日','迄日／核對範圍','契約金額稅率','證據層級','原始部令'],(h.historical_cost_boundary?.tax_versions||[]).map(x=>[esc(x.id),x.valid_from,x.valid_to||('僅核對 '+x.applicability_verified_through),pct(x.rate,4),esc(x.evidence_class),x.evidence_available===false?'原檔未驗':x.primary_order_obtained?'已取得':'尚缺核准原函']))+
 notice((h.historical_cost_boundary?.limitations||[]).map(esc).join('；'))+
 `<h3>2012／2014 指數取樣版本</h3><p>公告日、施行日、公告指定首個契約與本批觀測契約分列。僅驗證規則文字及契約日期；未取得當時時間戳指數，未復算結算價格。</p>`+
 table(['版本','公告日','施行日','取樣方式','公告指定首個契約','本批觀測後續月契約'],(h.index_sampling_history?.rules||[]).map(x=>[esc(x.id),x.publication_date,x.effective_date,x.definition?.mode==='fixed_15_second'?'固定15秒；本版非首次切換證據':'每次發布；當時10秒，未倒填5秒',x.first_expiry_explicit_in_notice?esc(x.first_expiry_explicit_in_notice.products.join('/')+' '+x.first_expiry_explicit_in_notice.contract+' '+x.first_expiry_explicit_in_notice.date):'公告未明列',esc(x.first_observed_post_monthly_cohort.products.join('/')+' '+x.first_observed_post_monthly_cohort.contract+' '+x.first_observed_post_monthly_cohort.date)]))+
 table(['修訂年度／階段','商品','契約','預期契約結算日','官方結算日','實際最後日盤成交日','日期相符','官方結算值（未復算）'],(h.index_sampling_history?.boundary_rows||[]).map(x=>[x.revision_year+' / '+esc(x.phase),x.product,x.contract,x.expected_contract_settlement_date,x.official_settlement_date,x.observed_last_native_day||'未取得',x.contract_date_matches?'是':'待驗',n(x.official_final_settlement_not_recomputed)]))+
 notice((h.index_sampling_history?.limitations||[]).map(esc).join('；'))+
 (h.index_sampling_history?.later_revision_lead?`<p><a href="${esc(h.index_sampling_history.later_revision_lead.url)}" target="_blank" rel="noopener">2019 法令修訂線索</a>：2019/1/31 公告、9/30 施行；${h.index_sampling_history.later_revision_lead.domestic_formula_comparison_verified?'原附件已取得，國內計算段落限定比對通過；完整附件與立即前版未驗':'附件尚未驗'}，不是颱風休市證據。</p>`:'')+
 `<h3>2010／2011 取樣切換與單日資料探測</h3><p>公告 ${esc(h.sampling_transition_history?.publication_date||'待驗')}；生效 ${esc(h.sampling_transition_history?.effective_date||'待驗')}；揭示切換 ${esc(h.sampling_transition_history?.disclosure_rollout_date||'待驗')}；首個到期 ${esc(h.sampling_transition_history?.first_expiry_date||'待驗')}。指定十一種契約由分鐘26筆改15秒101筆，仍向下取適用期貨tick；臺灣50／MSCI及個股分開。</p>`+
 table(['商品','契約','取樣版本','官方日期','最後日盤成交日','日期相符','官方結果（未復算）'],(h.sampling_transition_history?.boundary_rows||[]).map(x=>[x.product,x.contract,esc(x.sampling_mode),x.official_date||'待驗',x.observed_last_native_day||'未取得',x.contract_date_matches?'是':'待驗',n(x.official_final_settlement_not_recomputed)]))+
 `<p>2011/1/19 官方歷史資料取得 ${n(h.sampling_transition_history?.day_probe?.timestamp_rows_obtained,0)} 筆；合格窗口 ${n(h.sampling_transition_history?.day_probe?.eligible_regular_rows,0)} 筆及獨立收盤 ${n(h.sampling_transition_history?.day_probe?.closing_rows,0)} 筆。歷史tick原件未驗，價格復算仍0；不以今日規格或官方結算結果反推。</p>`+
 notice((h.sampling_transition_history?.limitations||[]).map(esc).join('；'))+
 `<h3>2011年5月取位修訂與單日研究復算</h3><p>公告 ${esc(h.settlement_rounding_history?.publication_date||'待驗')}；適用 ${esc(h.settlement_rounding_history?.effective_date||'待驗')}。固定15秒101筆，改取最接近適用期貨tick，中點向上。簡報只標2011年5月；TX／TXO結算取位1點，MTX未單列，不回填1月或4月。</p>`+
 `<p>真實研究復算 ${n(h.settlement_rounding_history?.unique_market_dates_recomputed,0)} 個日期、相符 ${n(h.settlement_rounding_history?.unique_market_dates_matched,0)} 個日期；TX／TXO共用同日指數，不計成兩個獨立日期。狀態：${esc(h.settlement_rounding_history?.status||'待驗')}。</p>`+
 `<p>鎖定樣本 ${n(h.settlement_rounding_history?.sample_count,0)} 筆（100＋官方收盤1）；合計 ${esc(h.settlement_rounding_history?.sum||'待驗')}，均值 ${esc((h.settlement_rounding_history?.mean_decimal||'待驗').slice(0,22))}。獨立收盤 ${esc(h.settlement_rounding_history?.independent_closing_index||'待驗')}；十進位及整數分數算術交叉核對。</p>`+
 table(['商品','同一到期日','結算取位tick','獨立計算','官方值','有號差','相符'],(h.settlement_rounding_history?.checks||[]).map(x=>[x.product,x.date,x.tick,x.computed,x.official,x.signed_difference,x.matches?'是':'待驗／不一致']))+
 `<p>${link('docs/evidence/history-rounding-samples-20110518.csv','鎖定的完整101筆樣本')} · ${link('docs/evidence/history-rounding-independent-20261212.json','獨立推算證據')}。本日向下取位亦同，不能由相符反推修訂版本。</p>`+
 notice((h.settlement_rounding_history?.limitations||[]).map(esc).join('；'))+
 `<h3>系統中斷與個股停牌版本</h3><p>系統故障是標的證券市場的故障規則，與期交所自身故障、個股重大訊息停牌及颱風分開。真實中斷案例 ${n(h.market_interruption_history?.observed_outage_cases,0)}；價格復算 ${n(h.market_interruption_history?.market_prices_recomputed,0)}。</p>`+
 table(['原件／條款','公告日','施行日','覆核頁','官方來源'],(h.market_interruption_history?.versions||[]).map(x=>[esc(x.label),x.publication_date||'未標示',x.effective_date||'另公告／尚未驗證',(x.reviewed_pages||[]).join('、'),`<a href="${esc(x.url)}" target="_blank" rel="noopener">來源</a>`]))+
 table(['合成回歸（不是市場案例）','標的實際交易秒數','到期處理'],(h.market_interruption_history?.synthetic_boundary_examples||[]).map(x=>[esc(x.label),x.actual_underlying_seconds,esc(x.decision)]))+
 `<p>2016／2019 文件的國內計算段落：${h.market_interruption_history?.domestic_formula_comparison?.reviewed_clauses_match?'已查核段落相符':'尚待核對'}。這是原件目視與雜湊覆核，完整版本鏈未驗；產品／法源清單另有差異，不把全部差異歸到2019。</p>`+
 table(['計算段落','2016文件頁','2019文件頁','限定比對'],(h.market_interruption_history?.domestic_formula_comparison?.clauses||[]).map(x=>[esc(x.clause),'8–9','13–14',x.matches?'相符（非價格復算）':'待驗／不一致']))+
 notice((h.market_interruption_history?.limitations||[]).map(esc).join('；'))+
 table(['期貨／選擇權','年度','結算日比較','筆數'],(h.settlement_date_summary||[]).map(x=>[x.kind,x.year,esc(x.status),x.rows]))+
 notice((h.limitations||[]).map(esc).join('；'))+
 `<p>${link('reports/corporate-evidence.json','公司行動證據')} · ${link('reports/tail-scenarios.json','尾端壓力及數值檢查')} · ${link('reports/institution-audit.json','歷史制度矩陣')} · ${link('reports/settlement-date-audit-detail.json','完整結算日差異')}</p>`;
}
