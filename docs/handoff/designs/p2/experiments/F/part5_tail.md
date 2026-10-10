
---

## 10. 資料格式變更與相容（彙總）

| 位置 | 變更 | 舊資料怎麼辦 | 批次 |
|---|---|---|---|
| `ModelBundle.y_model_status` | 新增 dict（`prediction`：built／usable／reason／skill_r2／band_kind／band_oof_coverage…；`g1`：built／reason／n_y／calibration／y_interval_median_hours） | 舊 joblib 沒有 → 預測照舊顯示、時間線 `prediction_check="not_checked_old_model"`；不入指紋 | P2-Q3、P2-G2 |
| `ModelBundle.y_history` | 新增（fitted `YHistoryMonitor`） | 舊 joblib 為 None → `g1.reason="old_model"` | P2-G2 |
| `YHistoryMonitor` | 新屬性 `calibration_`；`h_eff_` 改為校準門檻；`points[].z` 改常態分數；`ks_D`；`summary.alarm_now／n_alarm_episodes／calibration`；`fit(horizon=)`、`score(reset_at=)` | `g1_calibration="legacy"` 可重現舊值；舊 pickle 沒有 `calibration_` → 視為 legacy | P2-G1 |
| `config.Config` | `g1_calibration`、`g1_fa_alpha`、`g1_fa_horizon`、`g1_calib_reps`、`g1_ar_max_order`、`g1_ar_se_margin`、`g1_dependence_model`、`y_skill_min`、`y_skill_min_obs`、`batch_heldout_folds`、`batch_heldout_min_golden`、`batch_spe_outlier_ratio` | frozen dataclass 只增；舊 bundle 的 config 缺欄位 → 一律 `getattr(cfg, name, DEFAULT.name)` | 多批 |
| 時間線 points | `g1_state`、`g1_alarm`、`g1_new_y`、`g1_evidence_id`、`g1_cusum_ratio`、`yhat_mean_untrusted`、`y_compare`（含池內 `y_actual_mean`、`yhat_mean`）、`out_of_range`；越域／不可用時 `yhat_mean`、`yhat_band` 為 None | 監控已存的舊分數沒有 → 讀取端一律 `.get()` | P2-Q2～Q4、P2-G2 |
| 時間線層級 | `g1`（`alarm`＝目前狀態）、`prediction_usable`、`prediction_reason`、`prediction_check`、`yhat_band_kind`、`yhat_band_coverage`、`quality_source` | `.get()` | 同上 |
| `score_timeline` 參數 | 新增選填 `g1_resets` | 不給＝不重設 | P2-G2 |
| `window_detail` | 新增選填 `stop_gap_minutes`；`soft_sensor` 加 `prediction_hidden`、`yhat_mean_untrusted`、`out_of_range`、`compare_scope`、`y_compare` | 不給＝舊行為（只用本窗） | P2-Q2、Q4 |
| 待辦 kind | 新增 `"g1"`；品質待辦 `direction` 由 None 變 dict（只有新開或嚴重度更新的） | 舊待辦不變；降版程式讀到未知 kind：明講不支援（同 P1 降版裁決） | P2-G3、P2-N2 |
| 新檔 `<DATA_DIR>/g1_resets.json` | schema_version 1（§3.5） | 沒有檔＝沒有重設；損壞＝拋例外不覆寫 | P2-G2／G3 |
| `policy.SETTINGS` | `g1_fa_alpha`（scope=model） | 舊 policy 檔沒有 → 預設 10% | P2-G4 |
| 驗收報告 | `y_fpr_reason`；`groups["spc_ref"]` 存列號（`row_runs`） | 舊報告沒有 → 卡片照舊；成績單對舊報告不適用 | P2-Q3、P2-S2 |
| `IncidentStore.stats()` | 平均處理時間只算完成處置；新增鍵 `mttr_n`、`ignore`、`process_deleted`、`backfill` | 鍵名不變，數字變小（畫面寫明排除規則） | P2-K1 |
| `demo.event_overview()` | 多回 `kpi` | 純加法 | P2-K1 |
| `timeline_to_csv()` | 開頭 BOM | 程式讀要用 `utf-8-sig` | P2-K1 |
| 批次 transform | v2：`batch_rule`、`y_rule`；batch_id 時 `batch_minutes=None` | v1 視為 minutes＋mean | P2-B2 |
| 批次報告 | `schema_version=2`（每批 `label`、`cause`；summary `spe_space`、`spe_note`、`golden_hint`、`spe_limit_excluded`、`golden_cv_flag_rate`） | 新程式讀 1 與 2；舊程式讀 2 停下明講 | P2-B1、B3 |
| `BatchAvmModel`／`ApplicabilityDomain` | 新屬性（§6.3） | `getattr` 預設；舊模型照舊算法 | P2-B1 |
| `registry` | 新增 `_BATCH_BUILDERS`、`batch_available()`；`available()` 不變 | — | P2-B2 |
| adapters | `synthetic.generate`／`tep.generate` 加 `n_holdout=0`、`holdout_gap_minutes=120`；`TEPGroundTruth.holdout_pool_rows`；`instrument_drift.generate` 加 `phi=0.0`、`meas_noise=0.0` | 預設值下輸出逐位元不變（TS-1、TS-11 鎖） | P2-S1 |
| 新模組 | `deploy/quality_model.py`、`deploy/notices.py`、`deploy/g1_resets.py`、`validation/scorecard.py` | — | — |
| 成績單輸出 | `scorecard.json`（schema 1）、`scorecard.md`（UTF-8 BOM）；`.gitignore` 加 `scorecard_output/` | — | P2-S2 |

---

## 11. 實作批次與順序

- **預設在 P1 剩餘 20 批（`docs/handoff/README.md` §2.1）全部完成後開始**。若要提前，「P1 前置」欄列出每批真正依賴的 P1 批；畫面落點以**後端欄位與函式語意**為準，函式被 P1 搬家時依名稱或欄位找新位置，**不得回退 P1 的改動**。
- 每批照 `batch_protocol.md`，另加 §12 的 P2 規則。commit 訊息帶批次編號（例如「（P2-G1）」）。
- 「等裁決」的批次在使用者回覆 §15 之前不能動工；其餘可先做。

| 順序 | 批次 | 原設計 | 範圍（檔案＋函式） | 驗收測試 | 依賴 | P1 前置 | 等裁決 | 風險 |
|---|---|---|---|---|---|---|---|---|
| 1 | **P2-Q1** 帶寬圖例照實寫 | A P2-2c | `deploy/demo.py::score_timeline`（`yhat_band_kind`、`yhat_band_coverage`）；`frontend/workbench.py::band_legend_text`（新）、`quality_evidence`；`frontend/demo_app.py::_run`、`_detail` | T4-10 | — | — | 不需 | 低 |
| 2 | **P2-Q2** 越域與其他產品收起預測 | A P2-3 | `demo.score_timeline`（越域窗）；`demo.window_detail`（產品檢查、`prediction_hidden`）；`demo.out_of_range_params`（新）；`deploy/episodes.py::_quality_unknown`；`demo_app` 下鑽與工程師展開；`workbench.quality_evidence` | T5-1～T5-6；開工先做 §4.6 的 17 檔試跑清單 | Q1 | UI-L3（`direction_text` 帶實際值與單位）、UI-L1 | U6 | 中（既有測試多） |
| 3 | **P2-Q3** 預測力、覆蓋率、為什麼沒有預測 | A P2-2a | `deploy/quality_model.py`（新：`fit_quality_parts`、`blocked_cv`）；`demo.build_and_save_model`；`deploy/acceptance.py::acceptance_from_dataset`、`_y_holdout_fpr`；`deploy/bundle.py::ModelBundle.y_model_status`；`demo.score_timeline`（`_prediction_usable`、`quality_source`）；`workbench.acceptance_card`；`config`（`y_skill_min`、`y_skill_min_obs`） | T4-1～T4-4、T4-11～T4-14 | Q2 | UI-L1 | U5、U6、U8 | 中高 |
| 4 | **P2-Q4** 稀疏化驗值累積比對 | A P2-2b | `demo.quality_comparisons`（新）；`demo.score_timeline`（池、`y_compare`、按比對次數計持續）；`demo.window_detail(stop_gap_minutes=)`；呼叫端 `demo_app._detail`、證據頁、`demo.incident_detail` | T4-5～T4-9 | Q3 | UI-L1 | 不需 | 中 |
| 5 | **P2-K1** 主管數字後端 | C1 | `deploy/events.py`（`MTTR_REASONS`、`mttr_included`、`mttr_excluded_reason`、`kpi_summary`、`IncidentStore.stats`）；`demo.event_overview`、`demo.timeline_to_csv` | TK-1～TK-7、TK-10～TK-14 | — | — | U11 | 低 |
| 6 | **P2-K2** 主管數字畫面 | C2 | `workbench.event_kpis`（新）；`demo_app._events_body`；效益設定 Details 標題 | TK-8、TK-9 | K1 | UI-G1 | U11 | 低 |
| 7 | **P2-N1** 通知內容與預覽 | C3 | `deploy/notices.py`（新：`KIND_ZH`、`incident_notice` 等）；`workbench.event_list`（展開時才組預覽）；`frontend/fleet.py`、`workbench.py` 種類文字改讀 `KIND_ZH` | TN-1、TN-2、TN-4～TN-9、TN-11 | — | UI-L3；P1-6 B（TN-10，後落地者補） | U11 | 中 |
| 8 | **P2-N2** 品質待辦偏高偏低 | C4 | `demo.quality_direction`（新，讀 `y_compare`）；`demo.incident_plans` 品質分支 | TN-3 | Q4、N1 | — | 不需 | 低 |
| 9 | **P2-G1** G1 門檻模擬校準 | A P2-1a | `src/health_index/y_history.py`（`fit(horizon=)`、常態分數、AR／ARMA、校準、`score(reset_at=)`、`alarm_now`、`n_alarm_episodes`）；`config`；`frontend/batch_wizard.py::monitor_y_channel`、`batch_avm/residual.py::fit_residual_monitor`（`horizon`）；`tests/p2_fixtures.py`（新） | T1-1～T1-12（含 `HEALTH_INDEX_FULL_GRID=1` 一次） | — | — | **U1、U2** | 高（判斷數學；批次 G1／G2 一起變） |
| 10 | **P2-G2** G1 接到連續製程 | A P2-1b | `quality_model.fit_quality_parts`（加 G1）；`ModelBundle.y_history`；`demo.score_timeline(g1_resets=)`、`_g1_annotate`（新）；`deploy/g1_resets.py`（新：`for_line`、`add`）；`deploy/monitor.py::_static_line` 傳 resets；產線頁 G1 顯示；`workbench.acceptance_card` | T2-1～T2-9 | G1、Q3 | UI-L1 | U3、U8 | 中 |
| 11 | **P2-G3** G1 待辦與重新累計 | A P2-1c | `episodes._FIELDS["g1"]`、`evidence_of`、`_severity_key`；`demo.incident_plans`（kinds 加 g1）；`frontend` 關案 callback（勾選→`g1_resets.add`）；產線頁「重新開始累計」按鈕；證據頁 g1 | T3-1～T3-7、TN-9 的 g1 部分 | G2、N1 | UI-G1（姓名來源、危險動作樣式） | U3、U4 | 中 |
| 12 | P2-G4（選）G1 誤報設定進判斷規則 | A P2-1d | `deploy/policy.py::SETTINGS`；建模讀 policy 快照 | TG4-1：改設定只影響之後建的模型、留稽核；模型 `calibration_.alpha` 等於建模當下設定 | G2 | — | U2 選放進設定 | 低 |
| 13 | **P2-B1** 批次三個計算修正 | B4-1 | `batch_avm/mapping.py`（`spe_space_`、`_spe_x`、`_heldout_spe`、`_robust_spe_limit`、`golden_hint_`、`golden_cv_flag_rate_`、`domain()`、`score_batches`）；`batch_avm/applicability.py`；`attribution.py`、`residual.py` 域閘；`config` batch_*；`batch_wizard._bw_fit`、`_bw_detail`、`score_figure` | T-D1～T-D10、T-D12～T-D14（T-D11 移到 B2） | — | — | **U9** | 高（判斷數學） |
| 14 | **P2-B2** IndPenSim＋依批號切批 | B4-2 | `adapters/indpensim.load_process`；`adapters/registry.py`；`deploy/catalog.py`；`batch_avm/selection.cut_batches`；`batch_wizard`（`batch_sources`、`do_cut`、第 ④ 步、`convert_cells` v2、`score_test_interval`、`batch_rule_text`、`batch_range_to_time`、批號標籤、虛擬時間標示）；`batch_onboarding`；`batch_analysis` | T-I1～T-I9、T-I11、T-D11 | B1 | — | U10 | 中 |
| 15 | **P2-B3** 報告指名參數、產品過濾、收起 Ŷ | B4-4 | `batch_wizard.batch_cause`（新）、`score_test_interval`（cause、label、產品過濾）、`monitor_y_channel`（同產品）、`result_summary`；`batch_analysis.make_report`（schema 2）、`report_view` | T-R1～T-R7、T-I10 | B1、B2、G1 | — | U6、U10 | 中 |
| 16 | P2-B4 自家資料 | B4-3 | `deploy/workspace_datasets.quality_y`（新）；`batch_wizard.load_dataset`、`_data_time`；`frontend/data_workspace.py` 說明文字 | T-O1～T-O7 | B2 | — | U8、U10 | 中 |
| 17 | P2-B5 批次結果進首頁 | B4-5 | `batch_analysis.home_summary`（新）；`demo_app._home_view`、`_home_batch`、開啟報告 callback | T-H1～T-H5 | B3 | UI-L2、UI-G3 | U10 | 低 |
| 18 | **P2-S1** 沒用過的正常資料 | C5 | `adapters/synthetic.generate`、`adapters/tep.generate`（不放回）、`TEPGroundTruth.holdout_pool_rows`；`adapters/instrument_drift.generate`（`phi`、`meas_noise`） | TS-1、TS-2；`test_benchmark`、`test_tep`、`test_synthetic` 照過 | — | — | 不需 | 低 |
| 19 | **P2-S2** 連續製程成績卡 | C6 | `validation/scorecard.py`（新）；`deploy/acceptance.py::spc_reference_rows`（新）＋報告存 `groups["spc_ref"]`；`.gitignore` | TS-3～TS-10、TS-13～TS-15 | S1 | P1-6 A1（已完成） | U11 | 中 |
| 20 | **P2-S3** G1 卡與 IndPenSim DTW 卡 | C7 | `scorecard.g1_card`、`indpensim_card` | TS-11、TS-12 | S2、G1 | — | U2 | 中 |
| 21 | **P2-S4** 批次 AVM 成績卡 | 新 | `scorecard.batch_avm_card` | TS-16 | S2、B1、B2、B3 | — | — | 低 |
| 22 | **P2-S5** 第一次完整成績單與文件 | C8 | 跑完整成績單；devlog；`docs/design/README.md`、`functional_design.md` | 無新測試 | 全部 | — | — | 低 |
| 延後 | B4-1b、B4-6、B4-7、B4-8 | B | §6.8 | 設計 B §6 | — | B4-7 等 UI-G5a | U10 | — |

**驗收最小集與可停點**（算力不夠時照此停）：

| 審查報告項目 | 驗收最小集 | 補齊 |
|---|---|---|
| P2-1 | P2-G1、G2、G3 | P2-G4、P2-S3 |
| P2-2 | P2-Q1、Q3、Q4 | — |
| P2-3 | P2-Q2（＋批次部分在 P2-B3） | — |
| P2-4 | P2-B1、B2、B3（「IndPenSim 不用轉檔就能跑完、正常批誤標明顯下降」在此成立） | P2-B4（自家資料）、B5（進首頁） |
| P2-5 | P2-K1、K2 | — |
| P2-6 | P2-N1、N2 | TN-10（等 P1-6 B） |
| P2-7 | P2-S1、S2、S3 | P2-S4、S5 |

每一組做完都是可交付的停點；若必須砍，建議保留順序：Q（品質）→ K、N（主管數字與通知，改動小）→ G（G1）→ B 最小集 → S（成績單）。

---

## 12. 測試總則（P2 專用，補 `batch_protocol.md`）

### 12.1 共用夾具 `tests/p2_fixtures.py`（新，P2-Q3 或 P2-G1 先到者建立）

- `ar_noise(rng, n, phi)`：phi 為數字＝AR(1)、tuple＝AR(p)，邊際變異 1（以長模擬標準化，見 `F\exp_f1_g1.py::ar_unit`）。
- `slow_plus_noise(rng, n, phi=0.95)`：AR(1) 加等變異白雜訊，除以 √2（統計紅隊的誤設情境）。
- `gamma_marginal(x)`：常態分數轉成 Gamma(2) 邊際（右偏）。
- `y_only_frame(seed, n, y_every, phi, shift_at=None, shift_sigma=0, products=None)`：X 與 Y 無關、Y 每 y_every 列一筆；經 `dataframe.from_frame` 暫時註冊到 registry，用完 `registry._BUILDERS.pop`（比照 `tests/test_y_quality.py::broken_xy`）。
- `predictable_frame(seed, y_every, n_golden_y=60)`：Y＝X·w＋小雜訊，正常基準段 Y ≥ 60 筆（避開小樣本閘，§4.1）。
- `full_grid() -> bool`：讀 `HEALTH_INDEX_FULL_GRID`。
- 信賴界一律 `from health_index.deploy.activation import fpr_upper95, fpr_lower95`。

### 12.2 變異測試（每批至少這些；注意 `batch_protocol.md` §5 的 pythonpath 陷阱）

- P2-Q1：圖例改回「conformal 帶（近似覆蓋）」。P2-Q2：拿掉 `window_detail` 產品檢查；拿掉 `_quality_unknown` 越域條件。P2-Q3：預測力改用訓練列 R²；`band_oof_coverage` 寫死 0.9。P2-Q4：池改成重疊最近 5 筆；拿掉累積。
- P2-K1：`mttr_included` 改回只排除 false_alarm；拿掉 backfill 排除。P2-N1：kind 改回「非 quality 一律製程」。P2-N2：`quality_direction` 改讀窗內平均。
- P2-G1：拿掉常態分數；校準改回固定 h；忽略 `horizon`；拿掉 `reset_at`；`alarm_now` 改回 `alarm`。P2-G2：拿掉 `segs>=0` 過濾；不傳 `g1_resets`。P2-G3：關案勾選不寫 resets。
- P2-B1：SPE 改回 Z 空間；leverage 改回 pinv；拿掉離群批排除。P2-B3：拿掉產品過濾；主表照印 Ŷ。
- P2-S1：holdout 改有放回。P2-S2：DoD3 改成只看乾淨段；`reentries` 回空清單時不判未通過；多種子改成「任一通過即通過」。P2-S3：G1 判準寫死 5%。

### 12.3 執行時間預估（Rule 6 揭露；實測寫 devlog）

| 測試群 | 預設 | 完整網格 |
|---|---|---|
| T1（G1 校準） | 約 1–2 分鐘 | 約 6–10 分鐘（約 1500 次 fit × 0.3 秒） |
| T2、T3 | 約 2–4 分鐘（建模＋時間線，20 種子的 T2-3 最久） | — |
| T4、T5 | 約 1–3 分鐘 | — |
| T-D、T-I（IndPenSim 需資料） | 約 1–2 分鐘 | — |
| TS（成績單單元） | 約 1 分鐘 | 完整成績單 10–20 分鐘（只在 P2-S5 跑） |

現有全套約 25 分鐘（`batch_protocol.md` §3）；P2 全部做完預估再加 8–15 分鐘（NOT VERIFIED，實作時量）。

---

## 13. 暫定值總表（真實產線資料上線後都要重校；併入 `docs/handoff/README.md` §2.3「重新校正所有暫定值」）

| 值 | 暫定 | 出處 | 位置 |
|---|---|---|---|
| G1 誤報設定 α（每 200 筆化驗值） | 10% | U2；F1／設計 A E3 | `config.g1_fa_alpha`（U2(b) 時也在判斷規則設定） |
| G1 校準長度 | 連續 200 筆；批次＝同產品測試批數 | F1 short | `g1_fa_horizon`、呼叫端 `horizon` |
| G1 模擬次數 | 1000 | 設計 A（約 0.3 秒） | `g1_calib_reps` |
| G1 AR 安全量 | 1 個標準誤 | 設計 A E1b（C7 vs C8 vs C9） | `g1_ar_se_margin` |
| G1 ARMA 採用規則 | AIC 比 AR 小 | F1（C8A vs C8G） | `g1_dependence_model` |
| G1 測試／成績單容許倍數 | 1.5·α | 統計紅隊建議、本檔寫定 | 測試與 `scorecard` 常數 |
| 預測力門檻 | R² 0.5 | 設計 A E6（可預測 ≈0.9、不可預測 ≈0，0.5 居中） | `y_skill_min` |
| 預測力最少化驗值 | 20 筆（結構下限，非檢定力） | §4.3 | `y_skill_min_obs` |
| 越域列參數 | 整窗 ≥ 50% 超出正常基準範圍或 |z| ≥ 3；前 3 名 | 設計 A | `out_of_range_params` |
| 批次關係檢查離群批倍數 | 10 倍 | 設計 B 提示倍數；F2 | `batch_spe_outlier_ratio` |
| 批次留出折數上限／最少基準批 | 20／5 | 設計 B §2.3 | `batch_heldout_folds`、`batch_heldout_min_golden` |
| 成績單誤報目標 | 5%（沿用 `activation.TARGET_FPR`） | P0 裁決 | `scorecard.FPR_TARGET` |
| 成績單抓到門檻 | CP 下限 > 0.5 | 統計紅隊 | `scorecard.RECALL_MIN` |
| 同等誤報管制圖 | 建模列滑動窗 max|z| 的 95 百分位 | 設計 C | `SPC_MATCHED_QUANTILE` |
| 成績單種子 | synthetic／pgn 0–19、tep／tep_tp 0–4、G1 500 次 | 統計紅隊 | `DEFAULT_CARDS` |

---

## 14. 已知限制與 NOT VERIFIED

**偵測能力的限制（照實揭露，不得美化）**
1. G1：化驗值「慢製程＋化驗雜訊」時，C8A 守住誤報但 1σ 階躍 200 筆內約 64% 抓不到、2σ 約 29%；C8 抓得到但誤報約 3.7 倍（F1）。這是統計本質，U1 二擇一。
2. G1：正常基準化驗值只有 60 筆時，強相依誤報 0.16–0.26、慢製程＋雜訊 0.39–0.56（任何做法都一樣）；20–59 筆只量了獨立資料的批次情境（F1 short、RT_field）。
3. G1：化驗值亂序／晚到不處理（lifecycle §8「首階段限固定快照」，M4 再做）；KS 層的實際貢獻未量（P2-G1 附帶量測）。
4. 預測力閘在化驗值 20–49 筆時常把可預測的模型收起（r3：真實 R²=0.9、n=20 只有 50% 判可用）；門檻 0.5 只在 6 份資料上看過。
5. 稀疏累積比對約要 3 倍殘差標準差才穩定告警（`y_health.map_health` 規則，本輪不改）；更小的純 Y 偏移由 G1 負責。
6. 帶寬覆蓋率量的是「4/5 資料建模、1/5 驗證」的程序，不是保證；名目 90%、實測 0.82–0.88（r4）。
7. 批次：修正後正常批仍約 27%（IndPenSim 隨機切分）～33%（合成）被標「需確認」；Ŷ 範圍規則有約 2/(n+1) 的結構性誤標。
8. TEP 保時序的沒用過正常資料最多約 30 段 → 誤報那一格永遠「證據不足」（上限約 8.7–9.8%）；TEP 打散版不放回後約 33 段 → 也是證據不足。
9. 自家資料（檔案、API、資料管理）的線沒有化驗值（§2.7、U8）。

**NOT VERIFIED（尚未實測或未查證）**
- `blocked_cv` 的 `oof_coverage` 本身未實測；T4-13 的容許範圍 [0.70, 0.97] 是依 r4 的段外覆蓋推估，實作者第一次跑要記錄實測值，落在範圍外要回報、不得放寬。
- 批次 `golden_cv_flag_rate_` 在基準 60 批以上的耗時；留出界線 n=300、p=400 約 0.8 秒（設計 B 換算）。
- Q1r 在 TEP 簡易示範上的數字（基準無離群批時應與 Q1 相同，未另跑）。
- 設計 B 的 exp1／exp4／exp8／exp11 已由紅隊或總設計者核對；其餘（exp2、3、5、6、7、9、10、12）未經第二人重跑。
- 設計 C 的 holdout 經 `acceptance_from_dataset` 整合路徑（`groups["outside"]`）只在實驗中以另外評分驗證（exp4）；四組資料都要在 P2-S2 第一次實作時實測。synthetic_pgn 加 holdout 後改成整段建模的數字未實測。
- 成績單 DoD3 走 `score_timeline` 找回歸段的做法未實跑；多種子成績單的耗時未實測。
- 新批 F 分配界線公式是否出自 Nomikos & MacGregor 1995；IndPenSim 欄位語意與 91–100 的控制方式（Goldrick 原文）。
- P2 全部測試加入後的全套耗時。

**文獻 NOT FOUND**（`docs/literature_crossref.md` 沒有登錄，本設計不引用）：CUSUM、ARL、Shewhart 個別值管制圖、EWMA、常態分數轉換、AR／ARMA 配適與 AIC、Newey–West、Clopper–Pearson、Bonferroni、QSAR leverage 3(p+1)/n、PLS 潛在空間 leverage、留出（交叉）殘差界線、Sakoe–Chiba 帶、同等誤報比較。

---

## 15. 需要使用者決定的事（白話；依重要性排序，每題附建議）

> 互相牽動的題目已合併（原 Q-A2＋Q-C7；Q-A4＋通知種類；Q-A6＋Q-A7＋批次報告收數字）。全部照建議時，可以只回「照建議」。

**U1　化驗值偏移檢查（G1）的門檻要不要改？化驗值本身會慢慢起伏時怎麼辦？**（會動到判斷數學）
- 現況：門檻是固定規則，沒有偏移時每 200 筆化驗值有 37%（前後無關）到將近 100%（前後相關）的機會誤報；批次歷史 20 批時 40 批內誤報 27.5%。
- 改法：建模時依這條線化驗值的起伏方式，用電腦模擬算門檻，讓誤報接近您設定的值；**算門檻用的長度＝實際要看的長度**（連續製程每 200 筆；批次＝這次測試幾批）。全系統一套（批次精靈、殘差監控一起變）。
- 其中一個要您選的取捨：化驗值「製程慢慢變＋化驗本身有誤差」時（工廠常見），
  - (a-i) **把這種起伏當正常（建議）**：誤報守在設定值附近（模擬 7%）；代價是這類線上 1 倍標準差的跳動 200 筆內約三分之二抓不到、2 倍約三成抓不到。畫面會在這類線上明講。
  - (a-ii) 把這種起伏當可疑：小偏移抓得到（1 倍跳動約八成抓到），但誤報會是設定值的約 4 倍（模擬 37%）。
- 其他選項：(b) 只有連續製程用新門檻、批次維持舊的；(c) 不改。
- 建議 **(a) 全系統一套＋(a-i)**：同一份化驗值不該在兩個畫面判得不一樣；「設定值說話算話」，弱點逐線揭露。不管選哪個，正常基準化驗值少於 100 筆時誤報都可能偏高（畫面會講）。

**U2　G1「沒有偏移時多常誤報」設多少？成績單用同一個標準嗎？**
- 說法改成實際算得出來的量：「每 200 筆化驗值內，沒有偏移卻誤報的機率」（以每 4 小時一筆化驗換算，200 筆約 33 天）。選項：5%／**10%**／20%。10% 時：1 倍標準差的跳動約 13 筆抓到（前後相關高時約 58 筆）；5% 時會再慢一些。
- 放哪：(a) 程式固定；(b) **放進「判斷規則設定」**（要填姓名、理由，有稽核；建模時存進模型，只影響之後建的模型）。
- 成績單的 G1 誤報標準**自動讀這個設定**：實測誤報的信賴上限 ≤ 設定值的 1.5 倍才算通過（取代原設計 C 的「≤ 5%」——那會讓照設計做好的 G1 永遠不通過）。
- 建議 **10%、(b)**。

**U3　G1 的累計什麼時候重新開始？**
- (a) **建議**：換產品、停機都接著累計（只略過其他產品的化驗值，跨好幾次換線慢慢偏的儀器也抓得到）；**由人宣告才重新開始**——關 G1 待辦時勾「儀器已校正／已處置，重新累計」，或在產線頁按「以目前的化驗值重新開始累計」（都要填姓名、理由，有紀錄）。
- (b) 每次換產品或停機回來都重新累計（與製程告警規則一致，但每段化驗值少時幾乎抓不到慢偏）。
- (c) 接著累計，不提供重新開始。**不建議**：實測偏移修好後警報還會再亮約 95–260 筆（每 4 小時一筆＝16–43 天），關案後會一直出現「關案後又異常」。

**U4　G1 偏移要不要自動開待辦？**
- (a) **建議**：開，種類「化驗值偏移（只看化驗值）」、嚴重度「警告」；通知與主管數字把它當獨立一類（不會被寫成「製程參數異常」）。前提是 U1 先改門檻，否則待辦會被誤報淹沒。
- (b) 只在產線頁顯示，不開待辦。

**U5　品質預測「準不準」怎麼判？化驗值少時怎麼辦？**
- 建模時用前後分段測試量「預測力」（0＝等於猜平均，1＝完全準）。實測：發電廠 0.93、鋼廠 0.91、TEP 示範約 0。門檻 **0.5**（暫定）。
- 代價（新量測）：化驗值只有 20–30 筆時，真的很準的模型也有一半到四分之一會被判「不足」而收起預測線；50 筆以上幾乎都判得對。預測不了的模型不會被誤放。
- 化驗值少於 20 筆時：(a) **不畫預測線**，寫「化驗值太少，無法確認預測準不準」（建議）；(b) 照畫，但標「預測準不準未驗證」。
- 建議 **0.5、(a)**；被收起時畫面講原因，化驗值本身仍由 G1 看。

**U6　預測不可信時（預測力不足、超出建模範圍、其他產品），品質告警與數字怎麼處理？**（連續製程與批次報告同一規則）
- (a) **建議**：這些時段的品質告警當作「無法判讀」（不開品質待辦，也不把進行中的品質待辦當成已解除）；預測數字預設收起、寫「預測不可信」與超出的參數（用實際值與正常範圍）；工程師視圖可以按「仍要查看（僅供參考）」；其他產品完全不給數字。
- (b) 完全不給任何預測數字（工程師也看不到）。
- (c) 照舊判、照舊顯示。

**U7　預測範圍那條帶子要不要換算法？**
- 現況：圖例寫「conformal 約 90%」，實測只有 82–88%（帶子是用建模資料本身校準的）。
- (a) **建議**：本輪不改算法，圖例照實寫，並在建模時量出實際覆蓋率顯示出來（量不到就寫「未驗證」）。
- (b) 改用專案批次分析已在用的 CV+ 方法（Barber 等 2021，文獻已查證）算帶子：覆蓋率有理論保證（最差約 80%，實務常接近 90%），但會改到品質預測的判斷數學與時間線數字，需另一批與獨立複審。

**U8　自家資料（檔案、API、資料管理）的線要不要這一輪就接化驗值？**
- 現況：這些線**完全沒有化驗值資料**，所以 G1、品質預測、越域收數字都碰不到。
- (a) **建議**：這一輪先只在示範資料上做完，自家資料線的產線頁明寫「這條線的資料沒有化驗值，化驗值偏移檢查與品質預測不適用」；把「自家資料的化驗值路徑」（資料版本保存化驗值與化驗時間、檔案／API 來源宣告化驗欄、資料流裡化驗值晚到與更正的處理）列為下一階段（P3）另外設計——化驗值晚到的處理在設計文件中本來就排在 M4。
- (b) 這一輪讓「資料管理的資料版本」帶出化驗值（與批次分析共用同一個讀取函式），資料管理套用的線與舊方式建的線也評 G1 與品質預測；檔案／API 資料流仍不做。工作量約多 1–2 批，化驗值晚到仍不處理。

**U9　批次分析的三個計算修正要不要做？**（會動到批次的判斷數學，連續監控不受影響）
- 這三個是「算錯」不是「設太嚴」：預測不可信的距離在批數少時失真；「參數之間關係」的檢查在模型壓縮後算不出來卻拿雜訊判；界線用建模批自己考自己。
- (a) **建議**：做，而且關係檢查的界線**先排除明顯離群的基準批**（例如 IndPenSim 的批 7，畫面會指出來並說明它沒用來定界線）：正常批 8/10 → 2/10、示範 10/15 → 2/15、故障 9/10；IndPenSim 上關係檢查從「等於關掉」變成單獨就抓到 8/10 故障批；基準混進一批離群批時，「每支參數都正常、只有關係變了」的偏移仍抓到 86%（不排除只剩 12%）。
- (b) 做，但不排除離群基準批：IndPenSim 上關係檢查實際上關掉，畫面要寫明「目前失效」。
- (c) 不做。
- 不管選哪個：修正後正常批仍約 27–33% 會被標「需確認」，畫面會寫「需確認不等於異常」，並顯示建模時量到的比例。

**U10　批次分析的其他小題（全部照建議即可）**
- IndPenSim 的三種控制方式（配方、操作員、APC）當成三種「產品」：**是**（基準不混；其他控制方式的批標「其他產品，未評」）。註：91–100 批屬配方控制只依專案文件，原論文未查證。
- 依批號切批時每批品質值用：**批內最後一筆化驗**。
- 自家資料品質欄遇到 -9999、-99999、99999：**一律當未量測並列出筆數**。
- 批次結果進首頁：**只列報告摘要與「開啟報告」，不亮燈、不開待辦**。
- 延後：新批 F 分配界線（先查證文獻）、整批曲線形狀比對、簡易設定帶入逐步設定、用語批（等 P1 用語批）。
- 「預測超出建模時見過的範圍」規則不改，畫面寫明「基準 20 批時，正常批也約有 10% 會落在範圍外」。

**U11　主管數字、通知、成績單的小題（全部照建議即可）**
- 平均處理時間只算「完成處置」：不算確認誤報、已知情境忽略、刪產線自動關、缺開案時間的舊紀錄、**補評歷史資料**；同時顯示**中位數與件數**。
- 從某條產線進待辦頁：數字顯示這條線的；全廠時另有各產線小表。
- 「本月」：依台灣時間、系統開案時間；補評歷史資料另列件數。
- 通知：只在卡片預覽，不存待寄清單（Email 接上時再一起設計）。
- 成績單「比管制圖早」：與「誤報對等」的管制圖比判通過，現場常見的 ±3σ 逐點畫法只列數字對照。
- 成績單三態（通過／未通過／證據不足）；**多個種子全部通過才算通過**；抓到率用信賴下限判。
- TEP 保時序的「正常不亂報」只能證據不足：**接受**（要變通過需另下載 Rieth 2017 的 TEP 補充資料，格式未查證）。
- 成績單先用命令列一行指令產出（不做畫面按鈕）。

---

## 16. 紅隊意見處理表

狀態：✅ 接受並已改進本檔；◐ 部分接受（理由）；✗ 不接受（理由）。

### 16.1 統計嚴謹度紅隊

| # | 意見 | 處理 | 本檔位置 |
|---|---|---|---|
| S-M1 | G1 在「慢製程＋化驗雜訊」誤設下誤報 0.36；實驗與測試只用 AR(1–3) | ✅ 實驗加誤設格並評估兩種改法（AR 階數放寬 C8P、ARMA 候選 C8A／C8G）；C8A 守住誤報但小偏移漏抓多 → 交 U1 二擇一（建議 C8A）；測試加誤設格（涵蓋或 strict xfail 已知限制）與 T1-12；Newey–West 標 NOT FOUND 未採用；成績單 G1 卡加誤設格、照實列 | §3.2(b)、§3.3、§3.8、§9.4、§15 U1 |
| S-M2 | 「平均每 2000 筆一次」不是實際校準量；告警後怎麼辦沒定義 | ✅ 設定改「每 200 筆化驗值內誤報機率 α」；`score(reset_at=)`＋人為重新累計；時間線 `alarm`＝目前狀態，另給 `n_alarm_episodes`；T1-9～T1-11 | §3.3、§3.5、§3.8 |
| S-M3 | 圖例「約 90%」誇大（實測 0.82–0.88） | ✅ 量 out-of-fold 覆蓋率存 `band_oof_coverage`，圖例照實寫或「未驗證」；CV+ 交 U7 | §4.2、§4.3、§15 U7 |
| S-M4 | 預測力閘小樣本檢定力沒量；最少 20 筆無根據 | ◐ 檢定力表寫進設計與 U5；驗收只宣稱到約 50 筆；T4-14 記錄小樣本行為。**20 筆保留**，但改稱「結構下限」（5 塊每塊至少 4 筆才算得出交叉驗證），不宣稱是依檢定力訂的；置換檢定版的閘未量誤放與誤收率，**不採用**（Rule 2；要用須先量） | §4.1、§4.3、§4.6、§15 U5 |
| S-M5 | 成績單 G1 判準與 A 的設定矛盾；資料只有獨立；管制圖比較誤報不對等 | ✅ 判準讀 `config.g1_fa_alpha`、CP 上限 ≤ 1.5α、每格 500 次；`instrument_drift.generate` 加 `phi`、`meas_noise`（預設逐位元不變）；DoD2 改與誤報對等的個別值管制圖、同種子比 | §9.4、TS-11 |
| S-M6 | 成績單沿用挑過的單一種子 | ✅ synthetic／pgn 0–19、tep／tep_tp 0–4；全部種子過才通過，列出沒過的種子；v1 單種子只放舊判定欄 | §9.3 |
| S-M7 | tep 打散版 holdout 重複抽樣（假重複） | ✅ 不放回、上限 2001 列、超過 ValueError；TS-2 斷言不重複；notes 加「時段不獨立時上限偏樂觀」 | §9.2、§9.3 |
| S-M8 | IndPenSim 正常批定義兩份設計矛盾；recall 用點估計 | ✅ DoD1 只用 21–30；31–90 另列「其他控制方式」；recall 改 CP 下限；連續卡同規則；批次 AVM 卡（P2-S4）同樣只用 21–30 | §9.3、§9.4、§9.5 |
| S-M9 | 留出 SPE 界線＝最大值，一批離群基準批讓關係檢查失效 | ✅ 選穩健界線（排除倍數 ≥ 10 的離群批）並附合成與 IndPenSim 數字（F2）；T-D10、T-D11 改 | §6.2、§6.3、§15 U9 |
| S-S1 | T1 容許值現在就依 CP 寫死、用新種子 | ✅ 容許值改 CP 規則；測試種子 80000+；F1 用 70000+ 重現 C8 數字 | §2.3、§3.8 |
| S-S2 | m=60 強相依與 m=20–59 未測：驗收「多組都通過」不成立 | ✅ m=60 強相依列 strict xfail 與成績單；m=20／30 在批次情境補量（F1 short）；畫面揭露 | §3.2、§3.8、§14 |
| S-S3 | T2-3 只 5 種子 ≥4/5 太弱 | ✅ 改 20 種子＋CP 規則，寫明預期誤判率約 0.2% | §3.8 T2-3 |
| S-S4 | 延續累計使老線越來越容易響，要和重置規則一起交裁決 | ✅ U3 合併延續與重新累計；`alarm` 改目前狀態後，舊誤報衰減後不再永久點亮 | §15 U3 |
| S-S5 | 批次正常批仍 27–33% 被標，建模時用留一量並顯示 | ✅ `golden_cv_flag_rate_`＋第 ⑦ 步顯示；T-D14 | §6.3 第 4 點 |
| S-S6 | B §1.2「見 Q6」指錯題號；Ŷ 範圍規則結構性誤標 | ✅ 更正；規則不改、畫面寫明下限（U10 末項） | §6.3 第 7 點 |
| S-S7 | 單側／雙側 CP 不一致 | ✅ 全案統一單側 95%；2/10 上限更正為 50.7% | §2.2、§6.2 |
| S-S8 | HEAD 過時、reentry 已提交 | ✅ 基準 92a666c；刪「reentry 未合併→不適用」 | 開頭、§9.3 第 5 點 |
| S-S9 | 「至少早 180 筆」是截斷值 | ✅ 改寫「管制圖到段尾仍未確認（資料到此為止）」 | §9.3 第 4 點 |
| S-S10 | 處理時間顯示中位數與件數 | ✅ | §7.2、§7.3、TK-11 |
| S-S11 | 稀疏累積比對只測 ccpp 一個種子 | ✅ T4-5、T4-7 改 10 個種子 | §4.6 |

### 16.2 現場落地紅隊

| # | 意見 | 處理 | 本檔位置 |
|---|---|---|---|
| F-M1 | 自家資料線完全沒有化驗值 | ✅ 摘要與 U8 明列；本輪建議 (a) 並強制畫面寫「不適用」（T4-12、T2-9）；(b) 為可選 | §1、§2.7、§15 U8 |
| F-M2 | CUSUM 修好後仍持續告警，沒有重設基準 | ✅ `g1_resets.py`（關案勾選＋產線頁按鈕，姓名理由稽核）、`score(reset_at=)`、三處同一清單；U3 加 (a) 建議版；T1-9、T2-8、T3-6 | §3.3、§3.4、§3.5 |
| F-M3 | G1 誤報標準兩份設計矛盾 | ✅ 合成一題 U2；成績單讀設定（採統計紅隊的 1.5 倍容許，而非「上限 ≤ α」——後者在 α 剛好達標時多半判證據不足，對照 500 次的信賴寬度後擇 1.5 倍並印在成績單；Rule 7 擇一） | §9.4、§15 U2 |
| F-M4 | g1 待辦被通知與主管數字歸錯類；品質偏高偏低跟累積比對對不上 | ✅ `KIND_ZH` 全站一張表、未知 kind 不歸製程；`quality_direction` 讀 `y_compare` 池內平均、預測收起時回 None；TN-3、TN-9、TK-14；先後關係寫進批次表 | §2.5、§8.2、§8.3、§11 |
| F-M5 | 批次測試區間沒排除其他產品的批 | ✅ 產品過濾（不評、不進 G1／G2、不進首頁）；T-I10 | §6.5 第 1 點 |
| F-M6 | 批次報告收起數字沒人負責 | ✅ 歸到 P2-B3，與 U6 同題；T-R7 | §2.6、§6.5 第 2 點 |
| F-M7 | DoD3 繞過產品的回歸段判定、依據過時 | ✅ 改走 `score_timeline` 的 `reentries`，找不到就未通過；刪不適用後備；TS-7 變異檢查 | §9.3 第 5 點 |
| F-M8 | tep 打散版重複抽樣卻算通過 | ✅ 同 S-M7 | §9.2 |
| F-M9 | IndPenSim 卡量的是另一個偵測器，與畫面數字打架 | ✅ 卡片標題改名；新增「批次 AVM 卡」P2-S4 為正式批次 | §9.4、§9.5 |
| F-S1 | 誤報與延遲換算成時間 | ✅ 建模存化驗間隔中位數，畫面換算天數 | §3.4、§3.7 |
| F-S2 | 越域參數用實際值、單位、正常範圍 | ✅ 文字改實際值與正常基準範圍；通知沿用 P1 UI-L3 的 `direction_text`（排在 UI-L3 之後） | §5.2、§8.2 第 3 點 |
| F-S3 | 批次短歷史（m=20、30）要進 T1；「每 200 筆」對批次沒意義 | ✅ 批次校準長度＝測試批數；T1-8 | §3.2(c)、§3.3、§3.8 |
| F-S4 | T1 多跑 4–5 分鐘，slow 規則要明文 | ✅ 預設縮小網格、`HEALTH_INDEX_FULL_GRID=1` 完整網格、規定哪些批必跑；不用 skip | §2.4 |
| F-S5 | IndPenSim 虛擬時間要標明；可直接輸入批號 | ✅ | §6.4 |
| F-S6 | 自家資料只涵蓋資料版本；搬家要帶走原檔 | ✅ 範圍明寫；T-O7 | §6.6 |
| F-S7 | 91–100 控制方式 NOT VERIFIED；「需確認不等於異常」；首頁附測試批數 | ✅ | §6.4、§6.7、§15 U10 |
| F-S8 | 主管數字：中位數、件數、backfill、誤報比例、各產線簡表 | ✅ backfill 從處理時間排除並另列 | §7.2、§7.3 |
| F-S9 | 通知補：回歸段、目前是否仍異常、實際值與範圍、效能未驗證 | ✅（回歸段依 P1-6 B 欄位，後落地者補 TN-10） | §8.2 |
| F-S10 | holdout 整合路徑只經實驗驗證 | ✅ 標 NOT VERIFIED | §14 |
| F-S11 | HEAD 過時、工作樹另有改動 | ✅ | 開頭 |
| F-S12 | 25 題裁決太多，要合併、排序、附預設與先後表 | ✅ 合併成 U1–U11，附建議；跨設計先後見 §11 | §11、§15 |

### 16.3 簡單性、可實作性與可交接紅隊

| # | 意見 | 處理 | 本檔位置 |
|---|---|---|---|
| P-M1 | Q-A1 全系統一套在批次短歷史下沒量過、偵測退步 | ✅ 補量（F1 short）並找出原因（校準長度不對，不是常態分數飽和）；採 (a′)：校準長度由呼叫端給，常態分數不改；T1-8；T-R4 改人工注入 | §3.2(c)、§3.3、§6.5 第 3 點 |
| P-M2 | G1 兩把尺 | ✅ 同 F-M3 | §9.4 |
| P-M3 | 通知種類 | ✅ 同 F-M4 | §2.5 |
| P-M4 | DoD3 自己重組判定、前提過期 | ✅ 同 F-M7 | §9.3 |
| P-M5 | 批次報告收數字沒人負責 | ✅ 同 F-M6 | §6.5 |
| P-M6 | 自家資料化驗值範圍沒交使用者；B 的 T-O2 鎖死相反方向 | ✅ U8；T-O2 依 U8 寫期望值 | §6.6、§15 U8 |
| P-M7 | 三份設計共用檔案，沒有合併批次與依賴 | ✅ 合併批次表（22 批＋延後）、依賴邊、P1 前置、可停點；採紅隊建議順序，調整兩處：P2-N2 移到 P2-Q4 之後（要讀 `y_compare`），P2-B3 排在 P2-G1 之後（要用 `horizon`） | §11 |
| P-S1 | A 的既有測試影響清單不完整 | ◐ 用 grep 列出 17 檔寫進 §4.6，並規定 P2-Q2／Q3 開工第一步在複本試跑列出會紅的測試；本設計者唯讀、未在複本實跑（避免在設計階段做實作者的工作） | §4.6 |
| P-S2 | T1 時間與 slow 規則 | ✅ 同 F-S4 | §2.4 |
| P-S3 | KS 層貢獻要量 | ◐ 列為 P2-G1 的附帶量測與揭露，不在設計階段量（不影響門檻決定方式） | §3.8 |
| P-S4 | B 的 469/500 只在合成資料成立，IndPenSim 上關係檢查失效要寫進白話 | ✅ 採穩健界線後 IndPenSim 上關係檢查恢復作用；U9 白話寫明 (b) 會失效 | §6.2、§15 U9 |
| P-S5 | `spc_ref_rows` 在成績單重算會分岔 | ✅ `acceptance.spc_reference_rows` 公開函式＋報告存列號 | §9.3 第 4 點 |
| P-S6 | `stats()` 與 `kpi_summary` 兩處算處理時間 | ✅ docstring 寫明畫面只讀 `kpi_summary` | §7.2 第 6 點 |
| P-S7 | B 範圍大，標驗收最小集與可停點 | ✅ | §11 |
| P-S8 | 暫定值總表 | ✅ | §13 |
| P-S9 | 通知預覽每張卡都組，要限成本 | ✅ 展開時才組，否則限前 50 張 | §8.2 第 7 點 |

### 16.4 總設計者自行加的改動（未經紅隊，需在下一輪獨立複審時重推）

- G1 依賴模型選擇 C8A（不加守門）與 C8G 的比較（F1）；ARMA 候選的實作規格。
- 批次關係檢查穩健界線的具體規則（F2）：反覆排除「最大／第二大 ≥ 10」、至少留 3 批。
- G1 測試與成績單的容許倍數 1.5·α（統計紅隊提議的例子，本檔定為正式值）。
- 成績單 DoD1 的分母合併規則（synthetic 合併、TEP 不合併）。
- 補評歷史資料不算進處理時間（現場紅隊二擇一中的「排除」）。

---

## 附錄 A：實驗腳本、輸出與重跑方式

所有腳本開頭都把 `HEALTH_INDEX_DATA_DIR`、`HEALTH_INDEX_MODELS_DIR` 設到各自暫存資料夾並 assert；repo 唯讀；IndPenSim 唯讀讀 `data/indpensim/process_only.csv`。直譯器 `D:\奇美\PIMS資料分析\.venv\Scripts\python.exe`，`PYTHONDONTWRITEBYTECODE=1`、`PYTHONIOENCODING=utf-8`。暫存區根目錄＝`C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad\p2design\`（放進 repo 後在 `docs/handoff/designs/p2/experiments/`）。

| 資料夾 | 腳本 → 輸出 | 內容 |
|---|---|---|
| `F\`（總設計者） | `exp_f1_g1.py 100 fa` → `exp_f1_fa.json`；`… det` → `exp_f1_det.json`；`… short` → `exp_f1_short.json`；`… fa_g`／`det_g` → `exp_f1_fa_g.json`、`exp_f1_det_g.json`（`g1_variants.py` 為 C8／C8P／C8A／C8G 原型；需 `A\g1_proto.py`） | G1 誤報、偵測、短歷史；各約 5–15 分 |
| `F\` | `exp_f2_spe_robust.py` → `exp_f2_spe_robust.json`（需 `B\pen_bridge.py`） | 批次關係檢查穩健界線；約 2 分 |
| `A\` | 見設計 A 附錄 A（`exp_p21_*`、`exp_p22*`、`exp_p23_domain.py`、`g1_proto.py`） | G1 E1–E4、品質預測 E5–E7、越域 E8 |
| `B\` | 見設計 B §2（exp1–exp12、`pen_bridge.py`） | 批次現況與方案 |
| `C\` | 見設計 C 附錄 A（exp1–exp5、exp2b） | KPI、成績單、G1／IndPenSim 現況 |
| `R_stat\`（統計紅隊） | `r1_g1_misspec.py`、`r2_g1_order.py`、`r3_skill_gate.py`、`r4_cp_insample.py` → 同名 json | 誤設與長期誤報、AR 階數、預測力閘檢定力、in-sample CP 覆蓋率 |
| `RT_field\`（現場紅隊） | `rt_g1_field.py` → `rt_g1_field.json` | 短歷史誤報、修好後持續告警 |
| `RT_simp\`（簡單性紅隊） | `rt_g1_m20.py` → `rt_g1_m20.json` | 批次 m=20／30 的漏抓 |
