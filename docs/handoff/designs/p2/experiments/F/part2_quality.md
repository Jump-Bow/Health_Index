
---

## 4. P2-2 品質預測（Ŷ）：預測力檢查、稀疏化驗值累積比對、帶寬圖例照實寫

> 來源：設計 A §2.2、§3.5–3.7、§4.4–4.6；統計紅隊 R_stat（r3 檢定力、r4 覆蓋率）。本節為定稿，與設計 A 不同處以【改】標出。

### 4.1 現況與數據（全部附腳本）

**E5 品質預測現況**（`A\exp_p22_softsensor.py` → `A\exp_p22_softsensor.json`）

| 資料 | 模型 | 訓練 Y 筆數 | 帶寬來源 | 訓練列 R² | 基準段外 R² | 段外 Ŷ 標準差／實際 Y 標準差 | 每窗 Y 筆數 | 有做比對的窗 |
|---|---|---|---|---|---|---|---|---|
| ccpp（Y 每列都有） | PLS | 3827 | 用建模資料本身校準的 conformal | 0.929 | 0.928 | 16.53／17.10 | 60 | 159/159 |
| ccpp 每 20 列留 1 筆 Y | GPR | 192 | 2×模型標準差 | 0.947 | 0.932 | 16.75／16.75 | 3 | **0/159** |
| tep_tp（基準 0–3000） | GPR | 150 | 2×模型標準差 | 1.000 | **−0.041** | 0.029／0.406（平線） | 3 | 0/60 |
| tep（預設基準） | GPR | 30 | 2×模型標準差 | 0.990 | **−0.130** | 0.000／0.376（平線） | 3 | 0/20 |

白話：可預測的資料上預測正常；「平線」出現在化驗值本來就預測不了的 TEP。真正的缺口是**沒有檢查預測力、照樣畫線**，以及**化驗值稀疏時比對永遠不跑**（窗內 ≥5 筆才比對，每窗只有 3 筆）。

**E6 預測力（依時間切 5 塊的交叉驗證 R²）**（`A\exp_p22c_skill.py`、`A\exp_p22d_skill_more.py`）：ccpp 0.929、ccpp 稀疏 0.939、tep_tp −0.001、tep −0.038、ccpp 稀疏 Y 打亂（負對照）−0.029、steel 0.910；synthetic（只有 15 筆 Y）換種子 0.224 ↔ 0.867（不穩）。

**【改】預測力閘的檢定力（小樣本）**（統計紅隊 `R_stat\r3_skill_gate.py` → `r3_skill_gate.json`；p=10、X 有時序相關、`make_soft_sensor`、40 個種子；表內＝閘判為「可用」的比例）：

| 真實 R² | n=20 | n=30 | n=50 |
|---|---|---|---|
| 0.0 | 0% | 0% | 0% |
| 0.3 | 0% | 0% | 0% |
| 0.7 | 2.5% | 12.5% | 45% |
| 0.9 | 50% | 75% | 97.5% |

白話：這個閘**不會誤放**預測不了的模型；但化驗值只有 20–30 筆時，真的可預測的模型也有一半到四分之一會被收起來。所以「可預測資料上預測不是平線」這條驗收**只宣稱到化驗值約 50 筆以上**；20–49 筆時預測可能被收起，畫面要講原因（U5）。

**【改】「conformal」帶的實際覆蓋率**（統計紅隊 `R_stat\r4_cp_insample.py` → `r4_cp_insample.json`）：`YHealthIndex.fit` 用同一批資料做 split-CP 校準（`detectors/soft_sensor.py` 自己的 docstring 寫明「in-sample 近似、非嚴格保證」）。GPR、n=300、沒有偏移、5 個種子，段外實際覆蓋率 **0.82–0.88**（名目 0.90）。所以圖例不能寫「約 90%」。

**E7 稀疏化驗值累積比對**（`A\exp_p22b_pool.py` → `A\exp_p22b_pool.json`；ccpp 每 20 列 1 筆 Y，基準段外 95 窗）：現行規則比對 0 次；累積到 5 筆比一次 → 47 次，**正常資料 0 次旗標、0 次持續告警**；只把 Y 平移 3 倍殘差標準差起，第 2 次比對就持續告警。【改】這只量了 ccpp 一份資料、一個種子；P2-Q4 的 T4-5、T4-7 改成多種子（§4.4）。

### 4.2 P2-Q1：帶寬圖例照實寫（不需裁決）

- `deploy/demo.py::score_timeline`：時間線層級新增 `yhat_band_kind`（`"conformal_insample"` 若 `yh.ss_.cp_available`，否則 `"model_std"`）與 `yhat_band_coverage`（讀 `bundle.y_model_status["prediction"]["band_oof_coverage"]`，沒有就 None；P2-Q3 之前一律 None）。
- `frontend/workbench.py` 新增純函式 `band_legend_text(kind: str, coverage: float | None, *, engineer: bool = False) -> str`，三處共用（產線頁 Ŷ 圖 `frontend/demo_app.py::_run` 的帶狀 trace `name=`、工程師視圖 `demo_app.py::_detail`、`workbench.quality_evidence`）：
  - `coverage is None`：「預測範圍（用建模資料本身校準，實際涵蓋多少化驗值**未驗證**）」；`model_std` 另加「；化驗值不到 200 筆，範圍是模型估計 ±2 個標準差」。
  - 有量測值：「預測範圍（用建模資料本身校準；建模時分段實測約 {c:.0%} 的化驗值落在範圍內，目標 90%）」。
  - `engineer=True` 時可在括號後補術語「（split-CP in-sample／GPR 2σ）」；一般視圖不出現「conformal」（G5a 禁止詞）。
  - **任何地方不得寫「約 90%」作為事實**（T4-10）。

### 4.3 P2-Q3：建模時檢查預測力、量帶寬覆蓋率、講清楚「為什麼沒有品質預測」【等裁決 U5、U6】

**新模組** `src/health_index/deploy/quality_model.py`（純函式；兩條建模路徑共用。P2-G2 再把 G1 加進同一函式）：

```python
def fit_quality_parts(X_fit, y_fit, *, config, g1_alpha: float | None = None) -> dict:
    """回傳 {"y_health": YHealthIndex|None, "y_history": None（P2-G2 起才有）, "status": dict}。
    X_fit／y_fit＝正常基準 fit 列（依生產列序）；y_fit 為 fit 結束時已到的 Y（與 acceptance 現行 yfit 同口徑）。"""

def blocked_cv(X, y, *, config, K: int = 5) -> dict:
    """只取有 Y 的列，依列序 np.array_split 成 K 塊；每塊用其他 K−1 塊以 YHealthIndex(config).fit 重建（與正式建模同程序，
    含 in-sample 校準），對留出塊算 ŷ（yh.ss_.predict）與帶寬半寬（yh._band_half）。
    回傳 {"skill_r2": 1−SSE/SST（SST 用全部有 Y 列的平均）, "oof_coverage": mean(|y−ŷ| ≤ 半寬), "n": 有 Y 筆數, "K": K}。"""
```

規則（只用正常基準的 fit 列）：
1. 沒有 Y → `status.prediction={"built": False, "reason": "no_y"}`；Y 筆數 < p+1 → `"too_few_y"`（附 `n_y`、`need=p+1`）；fit 拋例外 → `"fit_failed"`＋例外訊息（不再只 warn）。
2. 建得出來 → `blocked_cv`：
   - Y 筆數 < `config.y_skill_min_obs`（20，**結構下限**：5 塊每塊至少 4 筆才算得出交叉驗證，不是依檢定力訂的）→ `usable` 依 U5（建議 False，`reason="skill_unverified"`）。
   - `skill_r2 < config.y_skill_min`（0.5，暫定）→ `usable=False`、`reason="low_skill"`。
   - 否則 `usable=True`。
   - `status.prediction = {"built": True, "usable", "reason", "skill_r2", "skill_method": "blocked_cv_5", "skill_min", "n_y",
     "band_kind", "band_oof_coverage", "band_target": 0.90}`。【改】`band_oof_coverage` 是統計紅隊要求的量測（只量，不改 `y_health` 數學）。
3. `y_health` 物件一律保留在 bundle（不因 usable=False 丟掉）；「不可用」只影響評分與畫面。
4. 呼叫端：`deploy/demo.py::build_and_save_model`（Y 段，約 L397–407）與 `deploy/acceptance.py::acceptance_from_dataset`（約 L627–645）都改呼叫 `fit_quality_parts`；`ModelBundle`（`deploy/bundle.py`）新增類別屬性 `y_model_status: dict | None = None`（與 `fwer_rule` 同慣例；**不入指紋**）。`build_and_save_model` 回傳 dict 加 `"y_model_status"`。
5. 計算成本：E6 實測 0.02–0.45 秒／模型（建模時一次）。

`score_timeline`（`usable is False` 時；新私有函式 `_prediction_usable(bundle)`；舊 bundle 沒有 `y_model_status` → 視為 True 並在時間線標 `prediction_check="not_checked_old_model"`）：
- 每窗 `yhat_mean=None`、`yhat_band=None`，另存 `yhat_mean_untrusted`（只給工程師展開，U6）。
- 【U6 建議 (a)】`yhat_drift_z=None`、`y_map_health=None`、`y_flagged=None`、`y_quality_raw=False`、`quality_status="prediction_unusable"`；時間線層級 `prediction_usable=False`、`prediction_reason`。品質種類待辦因此不會由這類模型開出；化驗值本身改由 G1 看。
- 驗收：`acceptance._y_holdout_fpr`（約 L238）在 `usable is False` 時回 None，報告加 `y_fpr_reason="prediction_unusable"`；驗收卡寫「品質預測不可用（預測力不足），不量品質側誤報」。

**自家資料線（U8）**：`score_timeline` 遇到資料的 Y 欄全部 NaN（`workspace_datasets.build` 現況一律如此）→ 時間線層級 `quality_source = {"available": False, "reason": "no_y_source"}`；產線頁品質區顯示「這條線的資料沒有化驗值，化驗值偏移檢查與品質預測不適用（自家資料的化驗值路徑另案，見 §13）」。資料流（stream）線的產線頁同樣顯示這句（依線的來源模式判斷）。**不得默默空白**（T4-12）。

### 4.4 P2-Q4：化驗值稀疏時累積比對（不需裁決）

照設計 A §4.5 原樣採用，重點如下（實作細節以設計 A §4.5 為準）：
- 同一段內（`segs` 相同；換產品、停機即清空），依窗序把這一窗內已到的有效化驗值列放進待比對池；池內 ≥ `y_map_min_obs`(5) 筆就用池內這些列呼叫既有 `YHealthIndex.map_health`／`y_flagged`（數學不變），然後清空池。越域窗與預測不可用的模型不放進池、不比對。
- 每窗新增 `y_compare`＝`{"done": True, "rows": [first,last], "n", "ts": [起,迄], "y_actual_mean", "yhat_mean"}`（【改】多存池內實際值平均與預測平均，給 P2-N2 判偏高偏低用）或 `{"done": False, "pending": 池內筆數}`；沒比對的窗沿用上一次比對結果（`y_compare.carried=True`）。
- 持續告警按「比對次數」計（沿用的窗不重算計數）；`y_quality_persisted = (Ŷ 水準連續 k 窗) or (殘差連續 k 次比對)`。
- 新純函式 `demo.quality_comparisons(frame, segs, window, y_avail, *, k_min, skip_rows)`，`score_timeline` 與 `window_detail` 共用；`window_detail` 新增選填參數 `stop_gap_minutes`（給了才算段號；不給＝舊行為，`soft_sensor.compare_scope="window_only"`）。呼叫端（`demo_app.py::_detail`、待辦證據頁、`demo.incident_detail`）傳入這條線的停機門檻。
- 化驗值密（每窗 ≥5 筆）的資料結果與現行逐位相同（T4-6）。

### 4.5 畫面文字（白話）

- 預測力不足（`low_skill`）：「沒有畫預測線：這些製程參數預測不了化驗值（建模時用前後分段測試，預測力 {r2:.2f}，至少要 0.5）。化驗值改由『化驗值偏移』檢查看。」
- 化驗值太少（`skill_unverified`）：「沒有畫預測線：正常基準段只有 {n} 筆化驗值，至少要 20 筆才能確認預測準不準。」【改】n 在 20–49 筆且 `low_skill` 時另加：「化驗值只有 {n} 筆時，這項測試容易低估預測力（模擬上，真的很準的模型也有約一半會被判不足）；累積更多化驗值後重新建模可能就會有預測線。」
- 沒有品質預測（`too_few_y`）：「沒有品質預測：正常基準段只有 {n} 筆化驗值，少於監控參數數＋1（{need} 筆）。可以選較長的正常基準段，或減少監控參數。」（取代「此模型無 Y 軟量測標的」）
- 累積比對：「化驗值較少，每累積 5 筆比對一次預測（這次比對：{起}～{迄}，{n} 筆）。」；尚未湊滿：「比對中：已累積 {k}/5 筆化驗值。」

### 4.6 測試（`tests/test_quality_prediction.py`，新）

共用夾具 `tests/p2_fixtures.py`（新；見 §12.1）。

| 編號 | 測試 | WHY | 拿掉功能會紅 |
|---|---|---|---|
| T4-1 | 可預測資料（`predictable_frame`，Y 每 20 列 1 筆、**基準段 Y ≥ 60 筆**）→ `usable True`、`skill_r2 ≥ 0.8`；基準段外各窗 `yhat_mean` 與窗內實際 Y 的相關 ≥ 0.8，`std(yhat)/std(y) ≥ 0.5` | 驗收原文「可預測資料上預測不是平線」；也鎖住「預測力檢查不誤殺好模型」 | 預測力改用訓練列 R² 或正負號錯 → usable 錯 → 紅 |
| T4-2 | Y 與 X 無關的資料 → `usable False`、`reason "low_skill"`、所有窗 `yhat_mean is None`、時間線 `prediction_reason` 有值 | TEP 平線讓人以為有預測 | 現行無檢查 → 紅 |
| T4-3 | `data/ccpp` 存在才跑（skip 訊息寫明）：ccpp → usable、段外相關 ≥ 0.8 | 真實資料佐證 | 同 T4-1 |
| T4-4 | p=22、基準 18 筆 Y → `reason "too_few_y"`、`need 23`；建模結果卡含「18 筆」「23 筆」 | 建不出預測卻不講原因 | 現行無 `y_model_status` → 紅 |
| T4-5 | 【改】稀疏 Y（每 20 列 1 筆、窗 60）、**種子 80000–80009**：每個種子基準段外 `y_compare.done` 窗數 ≥ 1/3；10 個種子合計正常資料持續告警 0 | 稀疏時比對從沒跑過；正常不亂報要多種子 | 拿掉累積 → 0 次比對 → 紅 |
| T4-6 | 密集 Y（`tests/test_y_quality.py::broken_xy`）：每窗 `y_map_health`、`y_flagged`、`y_quality_persisted` 與改前逐位相同（期望值先用改前程式算好寫進測試） | 既有行為不被累積規則改掉 | 跨窗併池 → 紅 |
| T4-7 | 【改】稀疏 Y、單一筆化驗值 +10 倍殘差，種子 80000–80009 → 每個種子最多 1 次比對旗標、`y_quality_persisted` 全 False | 一筆壞化驗值不能變成持續告警 | 改成重疊的最近 5 筆 → 紅 |
| T4-8 | 稀疏 Y，Y 平移 4 倍殘差標準差 → 第 2 次比對內持續告警 | 比對要真的抓得到映射斷裂 | 拿掉累積 → 紅 |
| T4-9 | 同一窗 `score_timeline` 的 `y_compare` 與 `window_detail(..., stop_gap_minutes=...)` 的相同 | 三處同一口徑（P0-9） | `window_detail` 只用本窗 → 紅 |
| T4-10 | 【改】帶狀 trace 名稱：不含「約 90%」；`band_oof_coverage is None` 時含「未驗證」；有值時含該百分比；一般視圖不含「conformal」 | 圖例暗示有保證、實際覆蓋 0.82–0.88（r4） | 現行寫死「conformal 帶（近似覆蓋）」→ 紅 |
| T4-11 | 預測不可用的模型驗收：`y_holdout_fpr is None`、`y_fpr_reason == "prediction_unusable"`、卡片不寫「未量測」 | 不可用的預測不拿來量誤報，也不能被說成「量不到」 | — |
| T4-12 | 【新】`workspace_datasets` 建的線（Y 全 NaN）：`score_timeline` 的 `quality_source.reason == "no_y_source"`；產線頁品質區文字含「沒有化驗值」 | 自家資料線看不到品質功能時要被告知，不能默默空白（現場紅隊） | 不加 `quality_source` → 紅 |
| T4-13 | 【新】`blocked_cv` 的 `oof_coverage`：iid、GPR、n=300 的夾具上落在 [0.70, 0.97]，且 `status.prediction.band_oof_coverage` 等於它 | 圖例上的覆蓋率必須是量出來的，不是名目值 | 把 coverage 寫死 0.9 → 與量測不符 → 紅（夾具 r4 實測 0.82–0.88） |
| T4-14 | 【新】小樣本閘行為紀錄：真實 R²=0.9、n=20 的夾具，種子 80000–80019，`usable` 比例落在 [0.2, 0.8]（r3 實測 0.5） | 把「小樣本時常被收起」寫成可見的已知行為，日後改閘時會被看到 | 把 `y_skill_min_obs` 拉到 1 或拿掉閘 → 比例 ≈1 → 紅 |
| 既有 | 下列檔案引用 `yhat_mean`／`y_quality_*`／`has_y_health`／`y_map_health`／`yhat_drift`：`test_a13_yhat_extrapolation`、`test_api`、`test_batch_onboarding`、`test_ccpp`、`test_demo`、`test_fit_plan`、`test_incident_episodes`、`test_line_stop_gap`、`test_model_consistency`、`test_monitor_static`、`test_p1_fusion`、`test_policy`、`test_quality_incident`、`test_steel`、`test_workbench_ui`、`test_y_health`、`test_y_quality`（`grep -lE` 於 92a666c）。**P2-Q2、P2-Q3 開工第一步**：在 repo 複本套用新行為、跑這 17 檔，列出會紅的測試寫進該批 devlog；斷言 Ŷ 數值或品質告警的測試改用 `predictable_frame`（Y ≥ 60 筆）並寫明原因，不得刪意圖（Rule 9） | 避免一批變成收不了尾的大批（簡單性紅隊） | — |

---

## 5. P2-3 預測超出經驗範圍時收起數字、列出超出的參數

> 來源：設計 A §2.3、§3.8、§4.6、§5.3；現場與簡單性紅隊（批次報告也要收）。

### 5.1 現況（E8，`A\exp_p23_domain.py` → `A\exp_p23_domain.json`）

tep_tp 模型（基準 0–3000、產品 A）：時間線不評其他產品的窗（P0-8 後正確），**但下鑽 `window_detail(3000, 3060)`（產品 B）仍回 `soft_sensor.yhat_mean=48.8464`、帶寬 0.8403**，可信度 0.0，沒有「不可信」字樣；同一窗 xmeas22 整窗 100% 低於基準最小值。

### 5.2 P2-Q2 改法【等裁決 U6】

照設計 A §4.6 採用，另加下列【改】：
- 越域判定沿用 `confidence < y_extrap_confidence_min`（0.6），不改門檻與 confidence 數學。其他產品＝`window_detail` 用 `model_grades_of(bundle, frame, window)` 與該窗 `GRADE_LABEL` 判斷。
- `score_timeline` 越域窗：`yhat_mean=None`、`yhat_band=None`、`yhat_mean_untrusted=<原值>`、`yhat_drift_z=None`；`quality_status="out_of_domain"`、`y_quality_raw=False`；`episodes._quality_unknown` 加 `p.get("prediction_status") == "out_of_domain"` → 不結束、不計數。
- `window_detail.soft_sensor`：越域、其他產品或預測不可用 → `prediction_hidden ∈ {"other_product","prediction_unusable","out_of_domain"}`（判斷順序同此），`yhat_mean=None`、`band_half_mean=None`、`map_health=None`、`y_flagged=None`，實際值照給；越域與不可用另給 `yhat_mean_untrusted`；**其他產品一律不給任何預測數字**。
- 新函式 `demo.out_of_range_params(bundle, X, *, tag_map=None, top=3) -> dict`（描述性、確定性）：每個參數 `z_j=(窗平均−mspc_.mean_[j])/mspc_.std_[j]`、`outside_j`＝窗內落在正常基準 `bundle.health._golden_[:, j]` 的 [min, max] 以外的比例；`outside_j ≥ 0.5` 或 `|z_j| ≥ 3` 列入，依 |z| 取前 3。【改】每項文字用**實際值與正常範圍**（現場紅隊）：「{參數}：這段平均 {value}{單位}，正常基準段的範圍 {lo}～{hi}（整窗 {outside:.0%} 超出）」，波動倍數只放工程師視圖；單位取法與 P1 UI-L3（uiflow §3.1）的 `direction_text` 相同（自家資料有宣告單位就附，示範資料寫「（未宣告單位）」）。沒有任何參數達標 → `combination_only=True`，文字「沒有單一參數超出正常範圍，是參數之間的組合跟正常時不一樣」。
- 【改】**批次報告一樣收**（簡單性與現場紅隊；與 U6 同一題）：見 §6.6 P2-B3 的 `report_view`。

### 5.3 畫面文字

- 下鑽品質區（越域）：「預測不可信：操作條件超出建模時的範圍，不顯示預測值。超出的參數：① xmeas22：這段平均 2.31（未宣告單位），正常基準段的範圍 75.1～75.9（整窗 100% 超出）② … 實際化驗值：48.72。」工程師視圖另有收合鈕「仍要查看不可信的預測值（僅供參考）」（U6 (a)）。
- 其他產品：「這段是產品 B，不在這個模型的適用範圍，不提供預測值。」
- 只有組合不同：「預測不可信：沒有單一參數超出正常範圍，是參數之間的組合跟正常時不一樣。最接近超出的：…」
- 時間線圖：越域段灰底，標「預測不可信（超出建模範圍）」。

### 5.4 測試（`tests/test_prediction_domain.py`，新）

| 編號 | 測試 | WHY | 拿掉功能會紅 |
|---|---|---|---|
| T5-1 | tep_tp 模型 `window_detail(3000, 3060)` → `yhat_mean is None`、`prediction_hidden == "other_product"`、沒有 `yhat_mean_untrusted`、`json.dumps(d)` 不含 `48.846` | 驗收原文「產品 B 的時段不顯示預測數字」 | 現行 → 紅 |
| T5-2 | 可預測夾具，基準段後把第 2 個參數 +8σ → 該段 `prediction_status out_of_domain`、`yhat_mean None`、`out_of_range[0].variable` 為第 2 參數、文字含「正常基準段的範圍」與實際值 | 數字看似正常會誤導；要指出哪個參數、用現場看得懂的數字 | 拿掉收起或排名 → 紅 |
| T5-3 | 每個參數都在範圍內但相關結構改變、confidence 低 → `combination_only True` | 隱性越域不能空白或亂指 | — |
| T5-4 | 操作員視圖與待辦證據頁輸出的字串不含 `yhat_mean_untrusted` 的值；工程師視圖預設收合 | 預設收起要在畫面層成立 | 畫面直接印 untrusted → 紅 |
| T5-5 | 品質期間中出現越域窗 → 期間不結束、越域窗不累計 | 越域時品質訊號不可信 | 拿掉 `_quality_unknown` 新條件 → 紅 |
| T5-6 | 在域內的窗 `yhat_mean`、`yhat_band` 與改前相同 | 不能誤收正常預測 | — |
