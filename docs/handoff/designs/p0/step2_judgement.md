# P0-8／P0-9 修訂設計（final）：換產品與停機後告警計數歸零、三處畫面同一套告警定義

設計者：step2 designer（唯讀，未改 repo）。日期：2026-10-06。
來源：原設計 `step2/design.md`，加上兩份紅隊意見（偵測語意與 DoD；簡單性與相容性）。逐條處理結果見檔尾的「紅隊意見處理表」。
依據的程式：`runner.py`（poll_once、RunnerState、alarm_episodes）、`sources.py`、`demo.py`（score_timeline、timeline_status、_score_current、assets_overview、monitoring_overview、ingest_incidents）、`acceptance.py`（acceptance_report.score_runs）、`data_workspace.score_snapshot`、`candidate_workspace.suggest／發布候選`、`replay_workspace.asset／_capture_legacy`、`frontend/fleet.py`（line_detail_data、realtime_figure、_line_card、_realtime_view）、`frontend/demo_app.py`（_timeline_fig、_run）、`frontend/workbench.py`（overview），以及相關測試。
基準：第一步（P0-1～P0-4）**尚未收尾**時的工作樹。本文用函式名稱定位，不寫行號。第一步若改到 `assets_overview`、`_run` 開頭（storage 檢查）、`deploy_guide.md`，本設計只動這些函式的其他部分；**實作一律在第一步收尾之後**。
實測腳本：原型在 `step2/designer/`（proto.py、proto_out_*.json、timing.log）；紅隊實測在 `step2/redteam_dod/`（exp.py、exp_out_synthetic.json）。本修訂沒有再跑新實驗，引用的數字都標了出處。

---

## 0. 結論（先看這段）

| 問題 | 決定 |
|---|---|
| 分段規則 | 新增純函式 `sources.segment_starts()`／`segment_ids()`。**產品類欄位**（機台／產品／模式／campaign）變了就分段，規則與資料管理相同。**時間**的規則和資料管理**不同**，並且明講：時間差至少一個窗長（`STOP_GAP_WINDOWS × 窗長 × 取樣間隔`，暫定 1.0）才算停機並分段；比這短的缺口（掉一兩筆）不分段，但會計數並揭露。理由是紅隊實測：用「1.5 倍取樣間隔」當門檻時，掉筆率 1% 就有 6/10 個 seed 完全漏報。 |
| 資料管理、候選建議 | **不改**（Rule 3：現有程式沒壞而且有測試）。它們維持「差一筆就分段」的嚴格規則。兩套時間規則的差異寫進文件與測試，要不要統一交使用者決定（Q3）。 |
| 計數歸零放在哪 | `runner.poll_once` 加選填參數 `segments`（每列一個段號，`-1`＝不適用此模型）。窗跨段或含不適用列時：不評分、標 `not_applicable`、計數歸零。窗是新段的第一窗時：計數先歸零。**不傳＝今天的行為。** |
| 非模型產品的窗 | 不評分、不算告警、不進事件、不畫點。改列在 `excluded_windows`，**依原因分開計數**：其他產品、跨換線、停機。 |
| 回歸段太短 | 段已結束、最後一窗仍只是單次超標時，列入 `unconfirmed_segments`，畫面寫「N 段回到 A 後太短，未能確認」。不能只顯示 0 告警。 |
| P0-9 窗長 | `fleet.line_detail_data` 與 `demo.ingest_incidents` 都改用模型自己的窗長（`window=None`）。 |
| P0-9 首頁燈號 | 舊登錄線改成「最後一個可評分窗是否為持續告警」，與工作區綁定線、時間線同一口徑。**這是審查報告推論出來的，不是使用者裁決，交使用者確認（Q2）。** 狀態仍只有 healthy／alarm，排序、篩選、計數都不動。另外帶 `pending` 旗標：最後一窗單次超標、還沒達到持續時，卡片顯示「待確認：最後一段單次超標」。首頁也附上該窗的資料時間。 |
| 驗收（P0-5） | 跨步驟契約：凡是用持續口徑計數的路徑（P0-5 驗收、排程）**必須**傳 `segments`。本步驟不改 `acceptance.py`（P0-5 會重寫它），由 P0-5 實作者接上並補對帳測試（§7）。 |
| 口徑說明 | `workbench.alarm_rule_note()` 一個函式產生白話說明，首頁、產線明細、異常證據三處共用。首頁版本另外說明「首頁只標已確認的持續告警，單次超標標『待確認』」。 |

### 0.1 代價（量化，不隱藏）

| 代價 | 數字 | 出處 |
|---|---|---|
| 首頁第一次示警變晚（從「最後 w 列單次超標」改成「格線上的持續告警」） | synthetic：窗長 60 晚 82 列，窗長 30 晚 41 列；TEP 窗長 60 晚 79 列。取樣 60 秒時約晚 0.7～1.4 小時。理論值：最多晚 (k−1)·w ＋ (w−1) 列（後者是格線對齊損失）。補償：首頁同時顯示「待確認」，單次超標當下就看得到 | 紅隊 E2（只測階躍型偏移；緩坡型 NOT VERIFIED） |
| 回到 A 之後確認殘留偏移變晚 | 每遇到一個邊界（換產品或停機），最多晚 k·w ＋ (w−1) 列。邊界剛好在格線上時晚 k·w 列（停機在窗中間：第一次持續告警從第 720 列延到第 840 列，持續窗 4→2）。synthetic 窗長 60：持續窗 5→4；窗長 70：4→2，第一次確認從第 1260 列延到第 1400 列；tep 窗長 45：7→5 | 原型 proto_out_*.json；紅隊 E3 |
| 回歸段太短時結構上確認不了 | 段內完整格線窗少於 k 個就不可能確認：段長 < k·w 一定確認不了；段長 < (k+1)·w − 1 可能確認不了，要看對齊。偏移期間每 1.5 窗停一次機：3 個單次超標窗，0 個持續告警。**改後會用 `unconfirmed_segments` 明講，不會無聲** | 紅隊 E3 |
| 告警或待確認的線，首頁每次刷新的成本 | 評 1+k 窗，k=2 時約為今天的 2～3 倍（§4.3） | timing.log |

這些代價來自使用者裁決的語義（換產品、停機要歸零）。本設計不放鬆歸零規則，而是把延後與可能漏報量化，並顯示在畫面上（與紅隊 1 的立場相同）。

---

## 1. 分段規則

### 1.1 現況

- `data_workspace.score_snapshot`：產品／模式／campaign 任一改變就分段；有宣告取樣間隔 `cadence`，`|Δt − cadence| > 1e-6` 秒也分段（差一筆就分段，沒有容忍度）。資料先篩成單一機台，每段用新的 `RunnerState()`。`candidate_workspace.suggest` 有一份相同的兩行副本。
- 舊時間線（`score_timeline` → `run_replay` → `poll_once`）不讀時間戳，也不讀產品欄。`poll_once` 的 `if st > w: cons = 0` 只處理抽樣跳列。
- 內建資料只有 `timestamp`、`grade_label`，`tep_fleet` 另有 `machine_id`，沒有 `mode`、`campaign_id`。沒有宣告取樣間隔，全部等距（synthetic／tep／tep_tp 60 秒，ccpp／uci 3600 秒，steel 900 秒）。唯一的跳動是 `tep_fleet` 換機台時的 2,570,460 秒（紅隊逐一確認）。所以**時間規則在內建舊時間線上實際上碰不到**，主要影響排程路徑和日後的真實資料。

### 1.2 新函式（`src/health_index/deploy/sources.py`，FrameSource 旁邊）

```python
SEGMENT_KEYS = ("machine_id", "grade_label", "mode", "campaign_id")
STOP_GAP_WINDOWS = 1.0   # 暫定：時間缺口至少幾個「窗的時長」才算停機；未經現場標定，待使用者裁決（Q1）
SHORT_GAP_FACTOR = 1.5   # 只用來「計數揭露」短缺口（Δt > 1.5 倍取樣間隔），不分段

# segment_starts 的回傳碼（int8）
SEG_CONTINUE, SEG_START, SEG_STOP, SEG_SHORT_GAP = 0, 1, 2, -1

def segment_starts(frame, *, window: int, sample_seconds: float | None = None) -> np.ndarray:
    """每列的分段碼。碼 > 0 表示「這一列開始一個新段」。
    SEG_START（1）：第一列，或 SEGMENT_KEYS 中資料裡有的欄和上一列不同（沒有的欄不參與判斷）。
    SEG_STOP（2）：時間差 ≥ STOP_GAP_WINDOWS × window × 取樣間隔（停機），分段。
    SEG_SHORT_GAP（-1）：時間差 > SHORT_GAP_FACTOR × 取樣間隔，但還不到停機門檻；不分段，只計數揭露。
    取樣間隔：有宣告用宣告值；沒宣告用整份資料相鄰時間差的中位數。
    時間倒退或重複：raise ValueError（fail loud）。沒有 timestamp 欄：不做時間判斷。"""

def segment_ids(frame, *, window: int, sample_seconds=None, applicable=None) -> np.ndarray:
    """每列的段號（int；0,1,2…）。applicable（bool 陣列）為 False 的列設為 -1（不適用此模型）。
    applicable 從 True 變 False、或從 False 變 True 的位置，也是分段點。"""
```

- **實作**用向量化寫法：`ts = pd.to_datetime(frame["timestamp"])`、`dt = ts.diff().dt.total_seconds()`，再用 `(dt <= 0).any()` 檢查時間倒退或重複並丟錯。不用 `preprocess.temporal.time_index`，因為它是逐值的 Python 迴圈（紅隊 2）。
- **為什麼停機門檻用「一個窗長」**：比一個窗還短的缺口，最多只少掉不到一窗的資料，前後接起來評分，對窗內統計量的影響有限。一個窗長以上，就可能有一整段「沒看到的製程狀態」，前後不該當作連續證據。這是把門檻綁在模型的時間尺度上，**不是現場標定**，所以標「暫定」並交使用者裁決（Q1）。
- **為什麼不用原設計的 1.5 倍取樣間隔**：紅隊實測（synthetic，窗長 60，整段隨機刪列，10 個 seed）：掉筆率 1% 時，平均 50% 的偏移窗不評分，6/10 完全不出持續告警；3% 時 82% 不評分，10/10 漏報；窗長 30、掉筆 3% 時 5/10 漏報。現場只要偶爾掉筆就會無聲漏報，違反 Rule 12。另外，宣告取樣間隔時用 1e-6 秒容忍度，毫秒級抖動會把每一列都切成新段，排程就會無聲地 0 告警。新規則下抖動與掉一兩筆都不會切段。
- **已知限制**：沒宣告時，中位數用整份資料算，資料變長時不同次 poll 的值可能略有不同，停機門檻也會跟著變。排程路徑應宣告 `sample_seconds`（部署指南寫明）。
- 資料沒有 `timestamp` 欄時：只看類別欄，結果揭露 `time_gaps_checked=False`。內建資料都有時間欄。
- **和資料管理的關係（更正原設計）**：產品類欄位規則相同；時間規則不同。資料管理是「宣告取樣間隔、差 1e-6 秒就分段」，時間線與排程是「至少一窗長才分段」。原設計寫「和資料管理完全相同」，這是錯的，已刪除。
- 命名注意：`tests/test_segment_view.py` 禁止 `score_timeline` 原始碼出現 `segment_view`、`segment_drift`、`segment_statistics` 等字串。本設計的名稱（`segment_starts`、`segment_ids`、`_timeline_segments`、`unconfirmed_segments`、`excluded_windows`）都沒有撞到，實作時也不要取到類似 `segment_drift` 的變數名。

### 1.3 資料管理、候選建議不改

原設計要把 `data_workspace.score_snapshot`、`candidate_workspace.suggest` 的兩行改成呼叫共用函式。**撤回**：兩者現在是對的、有測試，而且時間規則現在本來就不同，改了只是動沒壞的程式（Rule 3）。改用測試鎖住關係（§5 T1）：

- 在資料管理的資料上（沒有時間缺口），`segment_starts` 的「碼 > 0」和原本兩行公式逐列相同（產品類規則一致）。
- 少一筆時，資料管理分段，`segment_starts` 回 `SEG_SHORT_GAP`、不分段。兩邊的差異寫成斷言，日後要統一時，改的人必須有意識地改這條測試。

### 1.4 計數歸零機制（`runner.poll_once`）

新增選填關鍵字參數 `segments: np.ndarray | None = None`，`run_replay` 照樣往下傳。

```python
if segments is not None:
    seg = np.asarray(segments)
    if seg.ndim != 1 or len(seg) < n:          # n = len(source)
        raise ValueError("segments must label every source row")
...
while cur + w <= n:
    ...（max_windows_per_poll 判斷不變）
    if segments is not None:
        ids = seg[cur:cur + w]
        if ids.min() < 0 or ids.min() != ids.max():
            cons = 0
            reason = "different_product" if (ids < 0).any() else "segment_boundary"
            out.append(WindowScore(cur, cur + w, None, {}, {}, None, False, 0,
                                   status="not_applicable", reasons=[reason], model_version=bundle.created_at))
            cur += st
            continue
        if cur > 0 and seg[cur - 1] != ids[0]:
            cons = 0                                # 新段第一窗：不繼承前段計數
    ...（原本的抽樣跳列、評分邏輯不動）
```

- 原設計是「全部列都 < 0 才算 different_product」。修訂成「**含**不適用列就算 different_product」：窗裡只要摻到其他產品，就是因為其他產品而不評分。`segment_boundary` 只代表「適用列之間跨段」（換成另一個適用產品，或停機）。
- 格線不重新對齊，維持從第 0 列起每 w 列一窗。所以窗的位置、`evidence_id` 都和改前相同，下鑽與既有事件的去重不受影響。**更正原設計**：資料管理以 anchor 為格線，同樣丟掉段頭不足一窗的列，但遇到非整窗的缺口之後，兩邊窗的位置可能不同，不是「結果相同」。
- 跨 poll：`seg[cur-1]` 讀資料源中游標前一列；現有設計每次重讀完整歷史，`RunnerState` 不需要加欄位。
- identity：**只在傳了 segments 時**，在 identity 清單尾端加 `"segments-v1"`。不傳時 identity 和今天完全相同，已存的狀態檔不會失效。
- fail loud（紅隊 1）：傳了 segments、本次 poll 處理了至少一窗、而且**全部**都是 `not_applicable` 時，`warnings.warn(..., RuntimeWarning)`，訊息寫「本次 N 窗全部未評分（其他產品／跨換線／停機）」。排程端的 log 會看到，不會無聲 0 告警。回傳值形狀不變。
- `alarm_episodes`：`status == "not_applicable"` 時和 `unavailable` 一樣標 `interrupted`，不標 `cleared`。換產品不等於異常已解除。
- 不動：偵測器、`health.py`、`hi.score`、`lifecycle`、`window_detail`（只評單一指定窗）、`monitoring_overview`（§4.2）。

### 1.5 為什麼不在 `poll_once` 內判斷產品

`poll_once` 只拿到資料源，不知道模型屬於哪個產品。所以由呼叫端決定哪些列適用：舊時間線用訓練列的產品，資料管理用宣告的產品，排程用部署者設定的產品。`poll_once` 只負責機制。

---

## 2. 舊時間線（`demo.score_timeline`）

### 2.1 模型產品（私有函式 `_timeline_segments(bundle, frame, window)`）

```python
grade = frame["grade_label"] if "grade_label" in frame else None
rows = getattr(bundle, "training_rows", None)
if grade is None or not rows or max(rows) >= len(frame):
    applicable, model_grades, thin = None, None, []      # 未知 → 全部視為適用，並揭露
else:
    counts = grade.iloc[rows].value_counts()
    model_grades = sorted(counts.index)
    thin = sorted(g for g, c in counts.items() if c < window)   # 訓練列中不足一窗的產品
    applicable = grade.isin(model_grades).to_numpy()
segs = segment_ids(frame, window=window, applicable=applicable)
return segs, model_grades, thin
```

- 用 bundle 凍結的訓練列，不用 `gt.golden_mask`：回播時換了 ground-truth 標籤，也不能改變模型的判定（與 `test_y_reference_is_frozen_at_training_and_replay_labels_cannot_change_it` 同理）。
- **`training_rows` 的語義限制**（紅隊 2）：舊登錄模型（`acceptance`／`build_and_save_model`）存的是 `ds.frame` 的列號；工作區候選模型存的是原始檔案的列號（`plan['training']['source_rows']`，含表頭偏移）。工作區綁定的模型不會走 `score_timeline`，所以目前碰不到。`_timeline_segments` 的 docstring 要註明「只適用舊登錄模型的 `ds.frame` 列號」，不能套用到工作區候選模型。
- **`model_grades` 一律揭露**（紅隊 1）：畫面寫「此模型適用產品：A」。`thin` 不是空的時加警告：「訓練資料含少量產品 B（不足一窗），B 的時段也會被評分；請確認正常基準段沒有圈到其他產品」。**不自動排除**這類產品，因為那會是一條新的判斷規則；本步驟只揭露。
- 未知時（舊 bundle 沒有 `training_rows`、沒有產品欄、列號超出範圍）不排除任何產品，回 `model_grades=None`，畫面寫「此模型未記錄訓練產品，無法排除其他產品的時段」。只要有產品欄，換產品仍然分段、歸零。
- 多機台資料（例如 `tep_fleet`）：換機台會分段、歸零，但適用範圍只看產品、不看機台；資料管理則會先選定單一機台。**兩者規則不同**，在 docstring 與部署指南中揭露，不寫成同一套。

### 2.2 `score_timeline` 的改動

1. `segs, model_grades, thin = _timeline_segments(bundle, ds.frame, w)`，然後 `run_replay(..., segments=segs)`。
2. `status == "not_applicable"` 的窗不放進 points，改放進 `excluded_windows`（欄位：`start`、`end`、`ts`、`end_ts`、`reason`）。`reason` 細分成三種：`different_product`；窗內有 `SEG_STOP` 的是 `time_gap`；其餘是 `product_change`。
3. 每個 point 加 `segment`（`int(segs[s.start])`）。
4. 品質（Y）持續告警的 `run` 迴圈：`segment` 和上一點不同時 `run = 0`。不這樣做的話，拿掉 B 之後，品質告警會跨 B 接起來。
5. `subsampled` 改用實際評分窗數判斷：`len(all_points) > max_windows`。
6. **回歸段未能確認**：逐段看最後一個已評分窗。若 `raw_alarm` 為真但 `persisted_alarm` 為假，列入 `unconfirmed_segments`（欄位：`segment`、`start`、`end`、`closed`）。`closed=True` 表示這段之後還有資料（其他產品、停機或下一段），也就是「回歸段在確認前就結束」；`closed=False` 是最後一段，屬於「最後一段待確認」，不算漏。
7. 回傳值新增：`excluded_windows`、`n_excluded_windows`、`n_excluded_by_reason`（dict：`different_product`／`product_change`／`time_gap`）、`n_short_gaps`（`SEG_SHORT_GAP` 的個數）、`time_gaps_checked`、`model_grades`、`thin_training_grades`、`unconfirmed_segments`、`warnings`（list[str]）。
8. `warnings`：`time_gap` 造成的不評分窗超過可評分窗的 `GAP_WARN_FRAC = 0.2`（暫定）時，加一句「有 N 段因資料中斷未評分，比例偏高，請檢查資料連續性或取樣間隔設定」。
9. `coverage_frac` 公式不變（`len(all_points)*window/n`）。synthetic 從 1.0 變成 0.6，B/C 那 40% 確實沒評。
10. `timeline_status`：最後附上（每項為 0 就不顯示）「另有 N 段為其他產品、M 段跨換線、K 段因資料中斷（停機）未評分」「另有 S 處短暫掉筆，未切段」「N 段回到 A 後太短，未能確認」，以及 `warnings`。全部用 `.get(..., 預設值)` 讀，相容舊 dict 與測試裡的假 dict。

`persistence_spans_gaps: False` 保留，現在實際上也成立了。

### 2.3 對各處的影響

| 地方 | 影響 | 處理 |
|---|---|---|
| 結果頁圖 `_timeline_fig` | B/C 不畫點；x 軸是時間戳，空白看得出來 | 不改圖，狀態列的文字交代 |
| `fleet.realtime_figure` | x 軸是窗序號，拿掉 B/C 後，前後的 A 看起來是連續的 | **加**：相鄰點的 `segment` 不同時，在兩點中間 `fig.add_vline(x=i+0.5, line_dash="dot")`。只加形狀，不改 trace 陣列，所以 hover、customdata、既有測試都不受影響 |
| 門檻試算 `_recolor`、下鑽 `_detail` | 只看得到已評分窗 | 不改 |
| 匯出 CSV | 只有已評分窗 | P0 不改；把排除窗列進稽核用 CSV 屬 P1 |
| `ingest_incidents` | 候選只剩模型產品的持續告警 | 預設 `window=60` 改成 `window=None`（P0-9 同類缺陷，兩位紅隊都指出） |
| `replay_workspace._capture_legacy` | 原本把每一點的 `segment` 一律覆寫成 0，工作區圖會把被拿掉的 B/C 前後的 A 連成一條線 | **改**：`'segment': point.get('segment', 0)`。只影響新的封存，已封存的舊快照不追溯 |
| benchmark／DoD harness | `validation/*.py` 不呼叫 poll_once、run_replay、score_timeline（紅隊 1 grep 確認） | 無影響，偵測器數學也沒動 |
| 驗收（acceptance） | 本步驟不改 | **P0-5 必接**（§7） |
| 資料管理、候選建議 | 不改 | T1 鎖住兩者關係 |

### 2.4 期望值會改變的既有測試

| 測試 | 現在的斷言 | 為什麼要改 | 改成 |
|---|---|---|---|
| `tests/test_demo.py::test_score_timeline_reports_subsample_coverage` | sub 和 full 的 `coverage_frac >= 0.9` | B/C 不評分後，synthetic 實際只評到 60% 的列。這條測試的 WHY（圖表少畫點不能讓覆蓋率變低，也不能假裝全程評過）仍然成立 | `sub["coverage_frac"] == full["coverage_frac"]`；`full["coverage_frac"] == round(full["n_evaluated_windows"]*60/1500, 3)`；`full["n_evaluated_windows"] + full["n_excluded_windows"] == 25` |

判斷**不需要改**的測試（實作後以實際 pytest 為準）：
- runner 層：`test_runner.py`、`test_alarm_unify.py`、`test_alarms.py`、`test_monitoring_safety.py` 的 runner 測試。理由：沒傳 segments，行為不變。
- `test_score_timeline_reflects_dod`：drift 仍是 5/5 單次超標。
- 其他時間線測試：`_carries_confidence`、`_mspc_metrics`、`_yhat_vs_actual_y`、`_has_wall_clock_ts`、`_subsamples_when_capped`、`test_persistence_disclosure.py`、`test_model_consistency.py`、`test_fleet.py`、`test_y_quality.py`、`test_a13_yhat_extrapolation.py`。
- `test_p2_backend.py::test_ingest_incidents_and_event_overview`。
- `test_data_workspace.py`：程式沒改。
- **UI 假 dict 測試**（紅隊 2）：
  - `test_monitoring_safety.py::test_ui_rereading_alarm_retains_summary_without_reopening`、`::test_ui_unavailable_has_no_green_quality_or_status`：它們的假 tl 沒有 `window`、`n_excluded_windows`；後者還斷言 `status.children[1].children[0].style["color"]`。
  - `test_storage_safety.py::_tl`：有 `window`，但沒有 `n_excluded_windows`。
  - 這三條靠 §4.4 的兩條實作約束保持相容：新欄位一律 `.get`；說明插在 msg Span 之後。
- `test_storage_safety`、`test_storage_ui`、`test_replay_workspace` 對 `_score_current` 的 monkeypatch：回傳 3-tuple 不變，新參數 `extra` 用關鍵字傳，假函式都是 `*a, **k`，所以相容（§4.2）。

**NOT VERIFIED**：未改 repo，沒有實跑改後的 pytest。

`test_runner.py::test_replay_timeline_reflects_dod` 的 docstring 寫「換產品／殘留飄移窗告警」。那是核心層（不傳 segments）的行為，保留。

---

## 3. 舊結果頁開事件（`demo_app._run`）

- 代表窗＝持續告警窗中健康度最低的一窗。改後時間線不含 `not_applicable` 窗，所以代表窗**結構上**不會落在非模型產品。事件邏輯不改（Rule 3）；T10 用真資料鎖住。
- 已存在、代表窗落在 B 的舊事件**不自動結案、不遷移**（不改使用者資料）。改後重新回播不會再對 B 開新案，舊案要工程師手動結案。部署說明寫明。
- 「一段異常開一案」屬 P1。

---

## 4. P0-9

### 4.1 產線明細與事件的窗長

- `fleet.line_detail_data`：`score_timeline(..., window=window, ...)` 改成 `window=None`。函式的 `window` 參數保留，只當沒有 `bundle.window` 的舊模型的退路，傳給 `fleet_overview`。舊模型兩邊都退回 60，結果一致。
- `demo.ingest_incidents`：預設 `window: int | None = None`。

### 4.2 首頁燈號：持續口徑＋待確認旗標

**口徑來源要講清楚**：使用者裁決的是「驗收誤報率預設用持續口徑，可改成單次」。「首頁燈號也用持續口徑」是審查報告推論出來的（理由：首頁、產線明細、異常證據要同一套定義，而工作區綁定線本來就用持續口徑）。交使用者確認（Q2）。使用者把驗收口徑改成「單次」時，**首頁燈號仍然用持續口徑**，因為那個設定只影響驗收報告。

- 工作區綁定線（`ReplayWorkspace.asset`）已經是持續口徑。**加** `pending = bool(last['raw_alarm']) and not last['persisted_alarm']`（只在已設定 health／status 的分支裡加）。
- 舊登錄線：`demo._score_current(models_dir, model_rec, window, extra=None)`。**回傳 3-tuple `(health, alarm, status)` 不變**；有傳 `extra`（dict）時，成功評分後填入 `pending`、`evidence_time`（該窗的結束時間戳）、`window_start`、`window_end`。既有 monkeypatch 都是 `lambda *a, **k`，不受影響。
- `assets_overview`：`extra = {}`；`a["health"], a["alarm"], a["status"] = _score_current(models_dir, cur, window, extra=extra)`；接著 `a.update(pending=extra.get("pending", False), evidence_time=extra.get("evidence_time"))`。狀態、排序、篩選、`n_alarm` 計數都不動。
- 新私有函式 `_current_window(b, frame, w)`：

```python
def _current_window(b, frame, w):
    """首頁燈：與 score_timeline 同格線、同分段、同一個 poll_once 計數的「最後一個可評分窗」。"""
    segs, _, _ = _timeline_segments(b, frame, w)
    m = len(frame) // w                                     # 時間線的格線：[j*w, (j+1)*w)
    def ok(j):
        ids = segs[j * w:(j + 1) * w]
        return ids.min() >= 0 and ids.min() == ids.max()
    last = next((j for j in range(m - 1, -1, -1) if ok(j)), None)
    if last is None:
        raise ValueError("no applicable complete window")   # → data_unavailable
    end = (last + 1) * w
    src = FrameSource(frame.iloc[:end], b.x_columns)
    def run(first):
        return poll_once(b, src, RunnerState(cursor=first * w), window=w, segments=segs[:end])[0][-1]
    s = run(last)                                           # 快速路徑：只評最後一窗
    k = <與 poll_once 相同的 persistence_k 解析>               # 不另寫一套；建議抽成 runner 的私有函式共用
    if s.raw_alarm and k > 1:
        s = run(max(0, last - k + 1))                       # 單窗超標才補評前 k-1 窗（最後一窗重評，共 1+k 窗）
    return s
```

  `_score_current` 回傳 `(round(s.health_index, 3), s.persisted_alarm, "alarm" if s.persisted_alarm else "healthy")`，並填 `extra["pending"] = bool(s.raw_alarm) and not s.persisted_alarm`。`s.status == "unavailable"` 時沿用今天的處理，回 `data_unavailable`。
- **為什麼和整段回播相同**：持續告警 ⇔ 該窗的連續計數 ≥ k ⇔ 最後 k 窗都單次超標、都在同一段、中間沒有不可評分的窗。從第 last−k+1 窗、計數 0 開始跑，「計數是否 ≥ k」和從頭跑相同（兩位紅隊都重推過）。只評最後一窗、結果沒超標時，計數＝0，也相同。由 T7 用整段回播逐一比對；**原型驗的是一律評 k 窗的版本，不是快速路徑本身**。
- **沒採用 k 窗的優化**（紅隊 2 建議先評最後一窗、再評前 k−1 窗後合併）：合併時要在 `poll_once` 之外手算「前一窗計數＋1 ≥ k」，還要另外處理段邊界、不可評分窗、抽樣跳列。這等於第二套計數邏輯，正是 P0-9 要消滅的東西。所以維持全部由 `poll_once` 算，代價是告警或待確認的線多評一窗（§4.3 已量化）。
- **格線改了**：今天的首頁評「最後 w 列」（`iloc[-w:]`）。改後評時間線的最後一個完整格線窗，最後不足一窗的列等下次。這和線上 runner「不完整的窗等下次」一致，也是 §0.1 首頁延後的來源之一。
- 健康度改用該窗 `poll_once` 的 `health_index`，和時間線同一點的數值相同。
- `monitoring_overview`：**不改**（紅隊 2）。它只被 `plant_overview`／`plant_hierarchy` 呼叫，frontend 沒有呼叫端，不在畫面上。在 docstring 註明它仍用單窗口徑、不是首頁燈號的來源。
- 資料結尾是其他產品時：燈號反映最後一個可評分的 A 窗。現在 `evidence_time` 會顯示在首頁，看得出是哪個時段（取代原設計的風險 6）。

### 4.3 計算成本（Rule 6）

`timing.log` 實測（每條線每次刷新，平均 3 次，`compute_fwer=False`）：

| 資料 | 今天（health_index＋評 1 窗） | 評 2 窗 | 分段計算 |
|---|---|---|---|
| synthetic，p=10 | 0.84 秒 | 1.64 秒 | 0.007 秒 |
| tep，p=22 | 3.39 秒 | 6.07 秒 | 0.009 秒 |
| tep_tp，p=22 | 0.37 秒 | 0.55 秒 | 0.016 秒 |

- 健康的線（最後一窗沒超標）：評 1 窗，**和今天同一量級、不會更高**。更正原設計「比今天少」的說法：每窗約 0.8 秒，省下的那次 `health_index` 不明顯。
- 告警或待確認的線：評 1+k 窗，k=2 時約為今天的 2～3 倍（tep 約 9 秒）。
- **和 P0-7（D1）的交互**：D1 會讓部分模型開 FWER。iid 路徑每窗 FWER 上限 2 秒（使用者裁決）；自相關路徑 FX7 實測約 0.48 秒／窗。最壞估計：tep 告警線約 3 窗 ×（3＋2）秒 ≈ 15 秒。首頁每 60 秒刷新、各線依序計算，**4 條以上開 FWER 的 tep 告警線就會超過 60 秒節拍**。今天約 12 條 tep 線就會超過，這是既有問題，本設計會讓它更容易發生。依 Rule 6 在此 surface；建議 P1 加快取（以模型 sha256＋資料列數為鍵，資料沒變就不重算），本步驟不做。**NOT VERIFIED**：上面是用分開量測的數字推估，沒有實測開 FWER 的首頁刷新。
- 分段是 O(n) 向量運算，4200 列約 16 毫秒。

### 4.4 畫面說明與顯示（三處共用）

`frontend/workbench.py` 新增 `alarm_rule_note(window=None, k=2, *, home=False, counts=None) -> html.P`（`className="pg-help"`）。文字：

> 「需要確認」＝同一產品、連續 {k} 段（每段 {window} 筆，依模型設定）都超出正常範圍，也就是會變成待辦的持續告警；只超標一段標「待確認」，還不算告警。換產品，或停機超過一段的時間，就重新計算，不會把前一段的次數帶過來；其他產品的時段不評分。首頁、產線明細、異常證據用的是同一套規則。

- `home=True`：不帶 window，改寫「每段筆數依各模型設定」，再加一句「首頁只把已確認的持續告警列為『需要確認』；最後一段只超標一次的線，會在狀態旁標『待確認』，細節請到產線明細查看。」
- `counts`：帶 `n_excluded_by_reason`、`n_short_gaps`、`unconfirmed`（closed 的段數），只列不為 0 的項目，例如「本次：其他產品 10 段、因資料中斷 2 段未評分；1 段回到 A 後太短，未能確認」。

**放置位置與實作約束**（紅隊 2 必改）：
1. 讀新欄位一律用 `.get`，給預設值：`window` 預設 `None`（文字改成「依模型設定」），`n_excluded_windows` 預設 0，`n_excluded_by_reason` 預設 `{}`，`unconfirmed_segments` 預設 `[]`，`warnings` 預設 `[]`，`model_grades` 預設 `None`。範圍包括 `_run`、`fleet.line_detail_data`、`fleet._realtime_view`、`timeline_status`、`workbench.overview`、`fleet._line_card`。
2. `_run`：說明放在 status Div 中 **msg Span 之後、`worst_line` 之前**，不能放在「① 健康指標」和 msg Span 之間，以免 `status.children[1]` 的位置變掉。
3. 首頁 `workbench.overview`：「製程狀態」標題下放 `alarm_rule_note(home=True)`。表格的「狀態」格：`a.get("pending")` 為真時，在狀態標籤後加 `html.Small("待確認：最後一段單次超標")`。「資料末窗」那一行的顯示條件，從「`workspace_revision` 不是 None」改成「`workspace_revision` 不是 None，或有 `evidence_time`」，讓舊登錄線也看得到時段。
4. `fleet._line_card`：`a.get("pending")` 為真時加同一句「待確認：最後一段單次超標」。
5. 產線明細 `fleet._realtime_view`：head 下方放 `alarm_rule_note(rt.get("window"), counts=...)`，並顯示「此模型適用產品：…」或未記錄的警告，還有 `thin_training_grades` 警告與 `warnings`。`line_detail_data` 的 realtime 要多帶 `n_excluded_windows`、`n_excluded_by_reason`、`n_short_gaps`、`unconfirmed_segments`、`model_grades`、`thin_training_grades`、`warnings`，每個點也要帶 `segment`。
6. 結果頁 `_run`：帶 `tl.get("window")` 與 counts。

文件：
- `docs/guides/deploy_guide.md`（等第一步收尾後再改）要寫四件事：
  - 排程呼叫 `poll_once` 時要傳 `segments=segment_ids(frame, window=w, sample_seconds=宣告取樣間隔, applicable=產品欄 == 模型產品)`，否則換產品、停機後不會歸零。
  - 應宣告取樣間隔。
  - 改了適用產品要開新狀態檔（identity 只帶旗標，不帶產品內容）。
  - 收到「本次全部未評分」警告時要檢查資料。
- `docs/design/data_model_lifecycle.md` §6.3 後補一段：2026-10 P0-8 起，舊時間線、首頁燈號、排程 runner 用 `sources.segment_ids`。產品類規則和資料管理相同；時間規則不同（一窗長以上才算停機，資料管理是差一筆就分段），待使用者裁決是否統一。

---

## 5. 要補的測試（先紅後綠；每條寫 WHY）

| # | 測試（建議檔案） | 內容 | WHY（這條不成立時，會漏掉哪個真實失敗） |
|---|---|---|---|
| T1 | `test_segments.py::test_category_rule_matches_data_workspace_and_gap_rule_differs_explicitly` | 用 `test_data_workspace` 的 frame 產生器造產品／campaign／模式邊界（沒有時間缺口），斷言 `segment_starts(...) > 0` 與 `score_snapshot` 原本的兩行公式逐列相同。少一筆時：原公式分段，`segment_starts` 回 `SEG_SHORT_GAP` | 產品類規則必須一套。時間規則的差異要寫成斷言，日後統一或改動時不能悄悄發生 |
| T2 | `test_segments.py::test_stop_gap_splits_but_dropout_and_jitter_do_not` | 60 秒等距、w=60：中間 3 天空白 → `SEG_STOP`；少一筆（120 秒）→ `SEG_SHORT_GAP`、不分段；宣告 60 秒但有 ±5 毫秒抖動 → 全部 `SEG_CONTINUE`；時間倒退 → ValueError | 停機 3 天的計數照樣累加（FX7 a3）；掉筆或抖動把資料切碎，會讓偏移無聲漏報（紅隊 E4） |
| T2b | `test_demo.py::test_random_dropout_does_not_silence_drift` | synthetic、seed 固定，整段隨機刪 3% 列：drift 段持續告警 ≥ 1、`n_short_gaps > 0` 有揭露、`n_excluded_by_reason["time_gap"] == 0` | 紅隊實測舊門檻下 10/10 漏報。這條測試把「掉筆不能讓偵測無聲失效」編進去 |
| T3 | `test_runner.py::test_segments_reset_count_and_skip_cross_segment_windows` | 假 bundle（每窗都超標），`segments=[0]*8+[-1]*8+[0]*8`、w=4：B 的窗是 `not_applicable`、`raw_alarm is None`、`persisted is False`；回到 A 的第一窗 `consecutive == 1`；窗起點偏移 2 時，摻 B 的窗 reason 是 `different_product`；`[0]*8+[1]*8` 的跨段窗 reason 是 `segment_boundary` | 回到 A 的第一窗 consecutive=6～7 的根因（t9、FX7 v1[E]） |
| T4 | `test_runner.py::test_segments_count_survives_poll_boundary` | 同一份資料拆兩次 poll（游標停在 A 段中間，或剛好停在 B→A 邊界），結果與一次跑完相同；不傳 segments 時 identity 與改前相同（以固定值比對） | 排程每次都是新呼叫，重啟後也要正確歸零；不能讓既有狀態檔失效 |
| T4b | `test_runner.py::test_poll_warns_when_every_window_not_applicable` | 傳 segments、全部 -1 → 發出 RuntimeWarning；不傳 segments → 不發 | 排程整次 poll 都沒評分卻 0 告警，就是無聲失效 |
| T5 | `test_demo.py::test_timeline_excludes_other_product_and_rebuilds_persistence` | synthetic、seed=5、w=60：`all_points` 都落在 grade A；`excluded_windows` 涵蓋 [300,600)、[900,1200)，reason 是 different_product；第 1200 列那一窗 `consecutive == 1`、`persisted_alarm is False`；drift 持續告警 ≥ 1；golden 與 clean_reentry 0 告警 | DoD#3 在使用者可見層：乾淨換線不能因 B/C 開案，殘留飄移仍要抓到 |
| T6 | `test_demo.py::test_timeline_model_scope_frozen_from_training_rows` | 把 `gt.golden_mask` 換成最後 300 列，`model_grades` 與排除窗不變；`training_rows=None` → `model_grades is None`，但換產品仍歸零；訓練列含 5 列 B → `thin_training_grades == ["B"]`，`timeline_status` 含警告 | 適用範圍跟著回播標籤走，等於 ground truth 改寫了模型判定；圈到少量 B 會讓整段 B 悄悄被評分 |
| T7 | `test_demo.py::test_home_light_equals_last_timeline_window` | 參數化窗長 60／70、persistence_k 2／3：`_score_current` 的 alarm／health 等於 `score_timeline` 最後一點的 `persisted_alarm`／`health_index`；`extra["pending"]` 等於最後一點的 `raw_alarm and not persisted_alarm`；資料最後幾窗改成產品 B → 等於最後一個 A 窗，`evidence_time` 是那一窗的時間；最後一窗設 NaN → `data_unavailable` | 首頁原本有兩套規則（單次對持續、最後 w 列對格線）；快速路徑算錯時，首頁會和時間線不一致 |
| T8 | `test_demo.py::test_home_light_fast_path_scores_one_window_when_quiet` | 計數用的假 `hi.score`：最後一窗沒超標時呼叫 1 次，超標時呼叫 1+k 次 | Rule 6：不能變成每次刷新重算整段 |
| T9 | `test_fleet.py::test_line_detail_uses_model_window_and_matches_home` | 窗長 30 的模型，呼叫 `line_detail_data(..., window=60)`：`realtime["window"] == 30`；`n_alarms` 等於 `score_timeline(window=None)`；`asset["alarm"]` 等於時間線最後一點的 `persisted_alarm` | 實測 13 對 23 個告警窗；產線明細忽略 `bundle.window` 違反 A20 單一真相 |
| T10 | `test_p2_backend.py::test_ingest_incident_anchor_is_model_product_and_uses_model_window`（真資料） | synthetic 與 tep：事件窗落在 grade A，不在 [300,600)／[900,1200)；窗長 30 的模型開出的事件，窗長是 30 | 事件錨在產品 B，工程師會查錯時段；寫死 60 會蓋掉模型窗長 |
| T11 | `test_demo.py::test_quality_persistence_does_not_bridge_excluded_product` | Y 偏移橫跨 A→B→A：B 前最後一窗與 B 後第一窗都 `y_quality_raw`，後者 `y_quality_persisted is False` | 拿掉 B 後，品質告警最容易把前後 A 接起來 |
| T12 | `test_monitoring_safety.py::test_episode_interrupted_by_product_change` | `alarm_episodes` 遇到 `not_applicable` → `interrupted`，`cleared_at is None` | 換產品不等於異常解除 |
| T13 | `test_workbench_ui.py::test_alarm_rule_note_on_three_pages` | 首頁 overview、`fleet._realtime_view`、`_run` 的 status 都含「連續」「換產品」「同一套規則」；首頁版本另含「待確認」 | 使用者裁決口徑要寫在畫面上；三處文字不同步就是新的兩套說法 |
| T14 | `test_demo.py::test_short_reentry_segment_is_reported_unconfirmed` | from_frame 小資料：A（偏移）長 1.5w，夾在兩段 B 之間 → `unconfirmed_segments` 有一筆 `closed=True`，`timeline_status` 含「未能確認」；同一段長 3w → 有持續告警、不在清單中 | 回歸段太短時，結構上確認不了；只顯示 0 告警等於無聲漏報（DoD3 在使用者可見層） |
| T15 | `test_workbench_ui.py::test_home_shows_pending_when_last_window_single_exceedance` | `assets_overview` 的一條線，最後一窗單次超標、還沒持續：`status == "healthy"`、`pending is True`，overview 的輸出含「待確認：最後一段單次超標」；工作區綁定線同樣帶 `pending`；`n_alarm` 與排序不變 | 首頁改持續口徑後，單次超標不能只顯示綠色「健康」（Rule 12） |
| T16 | `test_demo.py::test_timeline_warns_when_time_gaps_exclude_many_windows` | 造多次停機，讓 time_gap 不評分窗 > 20% → `warnings` 不是空的，`timeline_status` 含提示 | 資料中斷造成大量不評分時要明講 |
| T17 | `test_replay_workspace.py::test_capture_legacy_keeps_timeline_segments` | 封存的 reference points 的 `segment` 等於時間線的 `segment`，B/C 前後的段號不同 | 段號被覆寫成 0，工作區圖會把被拿掉的 B/C 前後連成一條線 |
| T18 | `test_fleet.py::test_realtime_figure_marks_segment_breaks_without_changing_traces` | 段號改變處有 vline；`fig.data[0].x` 的長度等於點數 | 換線處要看得出斷開，又不能讓下鑽的 index 錯位 |

T3、T4、T4b、T8、T12 用假 bundle（同 `test_monitoring_safety._bundle` 的寫法）。T5、T7、T9、T10、T2b 用 synthetic，每條約 3～10 秒。

---

## 6. 風險與不做的事

### 風險（皆 surface）

1. **畫面上會有紅燈變綠**：tep_tp auto 的首頁從「告警」變「健康＋待確認」（最後一窗 raw=True、HI 0.606，前一窗沒超標）；tep_tp (0,3000) 模型的時間線從 8 個告警變 0 個。之前的紅燈有一部分是單次超標，有一部分是其他產品造成的。後者暴露出「這個模型抓不到殘留飄移」（drift 0/5 超標），屬於 P0-5／P0-6 的偵測力問題。交付說明要講清楚，避免被當成退步。
2. **確認變晚與短回歸段確認不了**：數字見 §0.1。畫面會用「待確認」與「N 段太短未能確認」揭露。核心層 DoD（benchmark）不受影響（紅隊 1 grep 確認；`test_score_timeline_reflects_dod` 推論仍會通過，NOT VERIFIED）。
3. **停機門檻（一窗長）是暫定值**：沒有現場標定。比一窗短的停機會被接起來評分，前一段的計數可能帶過來。交使用者裁決（Q1）。
4. **時間線／排程與資料管理的時間規則不同**：資料管理差一筆就分段。同一份有掉筆的資料，在兩處可能得到不同的可評分窗。已揭露，是否統一見 Q3。
5. **多產品模型會被切得很碎**：例如 uci_gas_drift，窗長 60 時可評窗從 231 降到 67。它不在舊精靈可選的資料集裡，影響有限。
6. **舊事件不追溯**：已開在 B 窗的舊事件要人工結案。
7. **identity 只帶旗標**：改了適用產品後沿用舊狀態檔不會被擋，部署指南要寫明。
8. **首頁刷新成本**：告警或待確認的線約為今天的 2～3 倍；開 FWER 時可能超過 60 秒節拍（§4.3）。
9. **檔案衝突**：`demo.py`、`fleet.py`、`demo_app.py`、`workbench.py`、`replay_workspace.py`、`deploy_guide.md` 第一步都改過。實作在第一步收尾之後，以函式名稱定位。

### 不做的事

- P1：一段異常開一案、代表窗排除低可信度窗、嚴重度升級、首頁排序依嚴重度、排除窗列進匯出 CSV、首頁計算快取、結果頁圖畫灰底、「需注意」篩選是否納入待確認的線。
- P0-5 的驗收口徑改寫（但要遵守 §7 的契約）。
- 不改偵測器數學、`interface.py`、bundle schema、`data_workspace`、`candidate_workspace`、`monitoring_overview`。
- 不新增首頁燈號狀態（`pending` 是旗標，不是狀態）。

---

## 7. 跨步驟契約（P0-5 實作者必接）

使用者裁決：驗收與上線用同一套規則，誤報預設用持續口徑。所以：

- 任何用**持續口徑**計數的路徑（P0-5 的驗收、日後的排程），呼叫 `poll_once` 時**必須**傳 `segments`。`segments` 由 `sources.segment_ids(frame_rows, window=w, sample_seconds=..., applicable=...)` 產生，`frame_rows` 是送進驗收的那些列在原始資料中的對應列。
- 目前 `acceptance_report.score_runs` 只依列號連續段（`_runs`）重開 `RunnerState`，不讀產品欄或時間缺口。P0-5 改成在基準段外的正常資料上量之後，資料可能跨換線或停機，必須接上 segments，否則驗收的持續計數會跨段累加，和線上不同口徑。
- P0-5 要補的對帳測試：`test_acceptance_persisted_count_matches_timeline_across_product_change_and_stop`。同一段資料含換產品與停機，驗收的持續告警窗數必須等於 `score_timeline`（或帶相同 segments 的 `run_replay`）的持續告警窗數。
- 本步驟不改 `acceptance.py`，因為 P0-5 會重寫 `score_runs`，先改只會被覆蓋；契約寫在這裡，並交主代理轉給 P0-5。

---

## 8. 檔案異動清單

| 檔案 | 改動 |
|---|---|
| `src/health_index/deploy/sources.py` | 新增 `SEGMENT_KEYS`、`STOP_GAP_WINDOWS`、`SHORT_GAP_FACTOR`、分段碼常數、`segment_starts`、`segment_ids` |
| `src/health_index/deploy/runner.py` | `poll_once`／`run_replay` 加 `segments`；只有傳了才在 identity 加旗標；全部 not_applicable 時發 RuntimeWarning；`alarm_episodes` 把 not_applicable 當 interrupted；（建議）persistence_k 解析抽成私有函式供 `_current_window` 共用 |
| `src/health_index/deploy/demo.py` | 新增 `_timeline_segments`、`_current_window`；改 `score_timeline`（§2.2 的 1～10 點）、`timeline_status`、`_score_current`（加 `extra`）、`assets_overview`（帶 pending／evidence_time）、`ingest_incidents`（`window=None`）；`monitoring_overview` 只補 docstring |
| `src/health_index/deploy/replay_workspace.py` | `asset` 加 `pending`；`_capture_legacy` 保留時間線的 `segment` |
| `frontend/fleet.py` | `line_detail_data` 用 `window=None`、realtime 多帶新欄位（`.get`）；`realtime_figure` 在段號改變處加 vline；`_realtime_view` 加說明；`_line_card` 加待確認 |
| `frontend/workbench.py` | 新增 `alarm_rule_note`；`overview` 加首頁說明、待確認、舊登錄線的資料末窗時間 |
| `frontend/demo_app.py` | `_run`：msg Span 之後加說明（`.get`；事件邏輯不改） |
| `docs/guides/deploy_guide.md`、`docs/design/data_model_lifecycle.md` | §4.4 所列文字 |
| 測試 | 新檔 `tests/test_segments.py`；擴充 `test_runner.py`、`test_demo.py`、`test_fleet.py`、`test_p2_backend.py`、`test_monitoring_safety.py`、`test_workbench_ui.py`、`test_replay_workspace.py`；改一條期望值（§2.4） |
| **不改** | `data_workspace.py`、`candidate_workspace.py`、`acceptance.py`（§7 交給 P0-5）、`detectors/`、`health.py`、`interface.py` |

---

## 待使用者決定

- **Q1 停機門檻**：時間缺口多長才算「停機」、要把連續告警次數歸零？本設計預設「至少一個窗的時長」（例如窗長 60 筆、每筆 60 秒＝1 小時），比這短的掉筆不切段、只顯示次數。替代方案：
  - (a) 只要比取樣間隔多 1.5 倍就算停機。實測掉筆 1% 時 10 次有 6 次完全漏報，3% 時 10 次全漏。
  - (b) 固定時長，例如 30 分鐘。
- **Q2 首頁燈號口徑**：首頁改成「連續 2 段超標才亮紅燈」，和產線明細、工作區一致。這是審查報告的推論，不是你的裁決。代價：第一次示警約晚 41～82 筆（60 秒取樣時約晚 0.7～1.4 小時）。補償：只超標一段的線會標「待確認」。另外，驗收口徑改成「單次」時，首頁仍用持續口徑。要不要照這樣做？
- **Q3 資料管理的時間規則要不要統一**：資料管理目前少一筆就切段，切段處不足一窗的資料不評分。本步驟不改它。要不要之後改成和時間線同一個停機門檻？

---

## 紅隊意見處理表

| # | 來源 | 意見（摘要） | 處理 | 說明／落點 |
|---|---|---|---|---|
| 1 | 紅隊1 必改1 | 首頁改持續口徑後示警變晚、待確認的線顯示綠色、口徑是推論不是裁決 | **接受** | §0.1 量化（41～82 列）；§4.2 加 `pending` 旗標與 `evidence_time`，狀態、排序、計數不動；首頁與 fleet 卡片顯示「待確認」；標明是推論，列 Q2；寫明驗收改單次時首頁仍用持續口徑；T15 |
| 2 | 紅隊1 必改2 | 1.5 倍門檻把掉一筆當停機，會無聲漏報；宣告時 1e-6 會被抖動切碎；「同一套規則」不精確 | **接受，並改預設** | §1.2 改成具名參數 `STOP_GAP_WINDOWS`（暫定 1.0 窗長，採紅隊提的替代方案），短缺口只計數不切段；附敏感度數字，Q1 交使用者；排除原因分三類計數；`GAP_WARN_FRAC` 警告；poll 全部不評分時發 RuntimeWarning；刪除「完全相同」的說法；T2、T2b、T4b、T16 |
| 3 | 紅隊1 必改3 | 確認延後被低估；短回歸段永遠確認不了，而且沒有揭露 | **接受** | §0.1 改寫上限（每個邊界最多 k·w＋w−1 列；段長 < k·w 一定確認不了），補上窗長 70／45 的數字；§2.2 第 6 點 `unconfirmed_segments`；T14 |
| 4 | 紅隊1 必改4 | P0-5 驗收用持續口徑卻不傳 segments，違反「驗收與上線一致」 | **接受（以跨步驟契約落地）** | §7：持續口徑路徑必傳 segments；acceptance 從「不動」改為「P0-5 必接」；對帳測試交 P0-5。本步驟不改 acceptance.py，因為 P0-5 會重寫 `score_runs`，先改只會被覆蓋 |
| 5 | 紅隊1 建議 | `_capture_legacy` 把 segment 覆寫成 0 | 接受 | §2.3；T17 |
| 6 | 紅隊1 建議 | `ingest_incidents` 寫死 window=60 | 接受 | §4.1；T10 |
| 7 | 紅隊1 建議 | `model_grades` 一律顯示；訓練列中某產品不足一窗時警告 | 接受（只警告，不自動排除） | §2.1：自動排除會是一條新的判斷規則，本步驟只揭露；T6 |
| 8 | 紅隊1 建議 | 多機台的適用範圍規則和資料管理不同，要揭露 | 接受 | §2.1 |
| 9 | 紅隊1 建議 | §1.4「結果相同」只在沒有非整窗缺口時成立 | 接受 | §1.4 已更正 |
| 10 | 紅隊1 建議 | 快速路徑改成 k 窗 | **不接受** | §4.2：要在 `poll_once` 外手算計數合併，等於第二套計數邏輯，正是 P0-9 要消滅的東西（Rule 7 擇一）；代價在 §4.3 量化 |
| 11 | 紅隊1 建議 | 實作命名不要撞到 `test_segment_view` 禁用字串 | 接受 | §1.2 |
| 12 | 紅隊1 建議 | 首頁附 evidence_time | 接受 | §4.2、§4.4 第 3 點（用 `extra`，不改 3-tuple） |
| 13 | 紅隊1 建議 | 加一條掉筆／抖動不應無聲漏報的 WHY 測試 | 接受 | T2、T2b |
| 14 | 紅隊2 必改 | 新欄位硬取會讓 UI 假 dict 測試 KeyError；說明插錯位置會打壞 children[1] | **接受** | §4.4 實作約束 1、2；§2.4「不需改」清單補上三條 UI 測試並說明理由 |
| 15 | 紅隊2 建議 | 不要重構 data_workspace／candidate_workspace；用測試鎖等價；不要用 time_index 迴圈 | 接受 | §1.3 撤回重構，T1 改成鎖兩者關係；§1.2 改用向量化 diff，並明確檢查時間倒退 |
| 16 | 紅隊2 建議 | `ingest_incidents` 的 window=60 | 接受 | 同 #6 |
| 17 | 紅隊2 建議 | `_capture_legacy` 保留 segment | 接受 | 同 #5 |
| 18 | 紅隊2 建議 | 快速路徑 k 窗，或寫清楚 (1+k) 倍成本 | 部分接受 | 不採用 k 窗（理由同 #10）；§4.3 寫清楚告警線約今天的 2～3 倍 |
| 19 | 紅隊2 建議 | 和 P0-7 的 FWER 成本交互，可能超過 60 秒節拍 | 接受 | §4.3 依 D1 的 2 秒上限估最壞約 15 秒／線，4 條以上會超過節拍，依 Rule 6 surface；快取列 P1；NOT VERIFIED |
| 20 | 紅隊2 建議 | `training_rows` 在兩種模型裡語義不同 | 接受 | §2.1 docstring 註明只適用舊登錄模型 |
| 21 | 紅隊2 建議 | 首頁說明要和首頁實際狀態對得上 | 接受 | §4.4 的 `home=True` 文字；首頁確實顯示「待確認」 |
| 22 | 紅隊2 建議 | `monitoring_overview` 不在畫面上，不必改 | 接受 | §4.2 不改，只補 docstring（Rule 3） |
| 23 | 紅隊2 建議 | 段號改變處讓線斷開 | 部分接受 | fleet 圖改用 vline 標斷點，不插 None 點，避免動到 trace 陣列與下鑽 index；結果頁 x 軸是時間戳，空白本來就看得到，不改；T18 |
| 24 | 紅隊2 notes | 快速路徑健康時只是「不高於今天」，不是「比今天少」 | 接受 | §4.3 已更正 |
| 25 | 紅隊2 notes | 不改 runner、改由呼叫端逐段跑也可以 | 不採用（紅隊 2 自己也同意） | 排程路徑需要 runner 層的機制；uci 這類有 5676 段的資料，逐段呼叫的開銷大 |
