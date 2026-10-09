# 3e 設計（定稿）：有已確認正常的基準段外資料時，舊建模精靈改用整段基準擬合、只用基準段外資料驗收

設計者：step3e designer（唯讀，沒有改 repo 或 `step3e\code` 複本的任何檔案）。日期：2026-10-06。
本文是原設計 `step3e\design.md` 處理兩位紅隊（統計正確性；裁決契合度與簡單性）意見後的**完整版**，可以單獨閱讀。逐條處理結果在檔尾「紅隊意見處理表」。
依據：使用者裁決 Q1＝(c)+(e)（`p0_context.md` 最後一段）；第三步定稿 `step3\design_final.md`（§0.3–0.5、§3、§4、§6）；工作樹中 3a 進行中的 `deploy/activation.py`、`deploy/acceptance.py`（`_acceptance_report_v2`、`acceptance_from_dataset`）；3e 實驗 `step3e\exp\`；紅隊重算 `step3e\redteam_stat\`（check1–7）、`step3e\rt_fit\`（sweep）；本定稿補充試算 `step3e\designer_final\plan_only.py` → `plan_only.jsonl`（只看標記與分段、不擬合）。
本文以函式名稱定位，不寫行號。標 **NOT VERIFIED** 的數字，都是實驗腳本自行重寫的規則算出來的，要由實作時的測試鎖定。

> **獨立性提醒（CLAUDE.md 審核獨立性）**：本定稿對紅隊意見做了一個兩邊都沒提的折衷（§2.2：切換門檻與主要群組共用同一個判斷，並因此改了 3a 的主要群組規則）。這是承載性決策，實作前建議由未參與本文的紅隊再看一次 §2.2 與 §3.3。

---

## 0. 結論（先看這段）

### 0.1 一句話

建模前用一個**不需評分、只看資料標記與時間分段**的確定性規則決定建模方式：有真值、所選基準段只含一種產品、而且「已確認正常、模型適用、不在所選基準段內」的資料**本身就足以顯示誤報超標**（至少 2 段可判定持續告警的時段；在 (c) 關卡下 1 段永遠擋不下），舊精靈就**用整段基準擬合**，誤報只在基準段外量。否則**退回前後各半**。畫面一律寫出「這次用哪一種、為什麼、代價是什麼」。前後各半時，驗收的「主要群組」用同一個判斷決定：段外不足以顯示超標時，改用證據較多的那一組（通常是基準段後半）。

### 0.2 為什麼門檻是「至少 2 段」

- **1 段時誤報關卡在數學上擋不下**：(c) 只在單側 95% 下限 > 5% 時擋。1 段 1 次誤報的下限是 Beta⁻¹(0.05; 1, 1)＝0.05，剛好等於 5%（實測 `0.05 > 0.05` 為 False）；2 段 2 次的下限是 22.4%，擋得下。所以門檻取「(c) 能擋下的最小段數」＝2，程式常數 `activation.MIN_BLOCKABLE_WINDOWS = 2`，由測試鎖定它和 `fpr_exceeds` 的關係（§6 T3e-1b）。
- **前後各半在這個區間保有證據**：例如 tep_tp 勾選 [0,3000)+[3300,3480)，段外只有 1 段可判定，但前後各半時基準段後半有 24 段；tep 勾選 [0,600)+[900,1080)，段外 1 段、後半 4 段（`plan_only.jsonl`，紅隊 check5 同數字）。若照原設計（≥1 段）改用整段，誤報證據從 25 段剩 1 段，關卡也失去作用。
- **原設計 §0.2「只少了次要檢查」不成立**，已刪除：段外段數少時，段內檢查是唯一擋得下的證據。整段建模時改為**揭露**兩種做法的證據段數（§4.2）。

### 0.3 為什麼主要群組也要跟著改（與 3a 的接口）

工作樹 3a 的主要群組規則是「段外有任何時段（`windows > 0`）就用段外」。照這個規則，前後各半時只要段外有 1 段，主要群組就是段外：段外 0 段可判定時直接得到 `fpr_unmeasured`（後半 24 段量到了也不算），段外 1 段時關卡擋不下、後半只能當次要證據。所以切換規則和主要群組規則必須是**同一個判斷**（裁決契合度紅隊必改 1），否則「退回前後各半、至少還有段內可量」的說法和關卡結果互相矛盾。

本定稿把兩者合成一個函式 `activation.choose_primary`（§2.2）：
- 整段建模 → 段外。
- 前後各半 → 段外可判定 ≥ 2 段就用段外（較不樂觀）；否則用可判定段數較多的一組（同數且 > 0 時用段外）。

在示範資料的所有實驗選段上，這個改動**不改變**任何主要群組（段外都 ≥ 4 段）；只改變段外 0–1 段的邊緣情況（例如上述兩個勾選組合，主要群組由段外改為基準段後半）。

### 0.4 實驗結果摘要（關卡 (c)；細節見 §2.5）

| 資料 | 前後各半能啟用 | 整段擬合（3e）能啟用 | 說明 |
|---|---|---|---|
| tep（4 種選段） | 4/4 | 4/4 | 偵測力兩者都 5/5；差異都在 95% 範圍內；adapter seed 1/2/3 也相同（紅隊 check3） |
| synthetic（4 種選段，不在精靈清單） | 4/4 | 4/4 | 沒有差別 |
| tep_tp（實驗 6 種選段） | 0/6 | **3/6**（[0,3000)、[1000,2500)、[0,2000)） | 3e 補上「長基準下前後各半抓不到隱性偏移」的缺口 |
| tep_tp（紅隊在 3e 下再掃 10 種選段） | 未掃 | 7/10 | 加強檢查開的 13 個選段（兩次合計）中 10 個可啟用；加強檢查沒開的 3 個全部被擋 |

- 在實驗的 14 個選段中，**沒有任何一個**是「前後各半可以啟用、3e 反而不能」。
- tep_tp [0,3000) 的結論跨 3 個偏移 seed × 3 個 random_state 都成立：3e 偏移單次 5/5、持續 4/4；前後各半 0–1/5、持續 0/4；段外兩者都 0/4（紅隊 check2）。tep_tp 的**正常資料只有一份實現**（seed 只改偏移注入），這點仍是限制。
- **從未進入資料集的遠端正常資料**（tep_tp 原始池 [4200,6000)，29 段可判定；紅隊 check6）：6 個 3e 模型的持續告警全是 0/29；前後各半的自動選段 5/29、[0,1000) 7/29、[1000,2500) 1/29、其餘 0/29。3e 用偵測力換來的是真實誤報下降，不是因為段外資料離訓練段近而數字好看。
- 結果**對選段長度不單調**（紅隊 sweep，單一實現）：[0,1800) 可以、[0,2200) 段外 4/16 被擋、[0,2500) 又可以；[500,3000) 偏移 2/5 被擋。畫面與補救文字不得暗示「越長越好」。

### 0.5 3e 反而較差的情況（明說）

| 情況 | 前後各半 | 3e | 為什麼（只寫觀察到的） | 關卡結果 |
|---|---|---|---|---|
| tep_tp 手選 [0,1000)（資料前後相依、加強檢查兩種做法都不開） | 偏移單次 **5/5**；段外持續 10/36 | 偏移單次 **0/5**；段外持續 3/36 | 加強檢查沒開時，訓練資料加倍後管制界限變寬：誤報少了，偏移也抓不到 | 兩者都不能啟用 |
| tep_tp 自動「穩定優先」[510,1245) | 偏移單次 5/5、持續 4/4；段外持續 24/39 | 偏移單次 **3/5**、持續 **1/4**；段外持續 15/39 | 同上；加強檢查仍不開（m=4） | 兩者都不能啟用（段外誤報超標） |
| iid 路徑、整段擬合後計算時間超過上限 | tep（每 campaign 400 筆）[0,800)：n_fit 400，每段 0.51–0.62 秒 → **開** | n_fit 800：沒負載時 1.83 秒 → 開；有負載時 2.24 秒 → **關**（`iid_slow`） | 加強檢查的計算量約隨 n_fit² 增加（300→600 筆約 3.8 倍） | 偏移強度 0.1、0.3 下兩者偵測力都 6/6；「翻成關而漏報」**NOT VERIFIED** |
| 自相關判定可能翻轉 | — | n 加倍讓自相關判定門檻 z/√n 變小，弱自相關的實際資料可能由 iid 翻成 block 路徑，再因 m < 8 而不開 | — | **NOT VERIFIED**（示範資料沒出現） |
| tep 手選 [0,300) | 段外持續 0/8 | 1/8 | 單一實現的差異，在 95% 範圍內 | 兩者都可以 |
| 所有 3e 情境 | 有「基準段前後半是否一致」的檢查 | **沒有** | 整段都拿去訓練 | 只能靠偵測力檢查發現 |

**3e 變差的共同條件**：加強檢查在整段擬合後不開——block 路徑因長度不足（`block_short`），或 iid 路徑因計算時間超過上限（`iid_slow`）。

**本設計的保護**：
1. 3e 只在有真值時啟動，偵測力一定被量測（`drift_recall`）或被標為未驗證（`drift_unmeasured`），兩者都會被啟用關卡看到。
2. 整段建模且加強檢查因 `block_short`／`iid_slow` 沒開時，驗收卡加醒目代價提示（§4.2），`drift_low` 的補救依事實改寫（§4.3）。
3. 「整段擬合後加強檢查仍不開 → 退回前後各半」這條混合條件**不採用**（§2.6），交使用者確認（§10 Q-3e-1）。

---

## 1. 範圍、前提與批次位置

- **只改舊建模精靈的新口徑路徑**（`acceptance_from_dataset(..., policy=…)`，也就是 `demo.build_model_for_process`）。不傳 `policy` 的舊路徑、`demo.acceptance_summary`、`build_and_save_model`、M2 候選（本來就整段訓練）、資料管理都不改。
- 不改偵測器數學：`health.py`、`detectors/`、`interface.py`、`split_golden_indices` 不動。
- **會改 3a 的兩條規則**（Rule 7，理由見 §0.3、§3.3）：主要群組規則（`choose_primary`），以及 `fpr_exceeds` 的浮點比較（§2.2）。兩者在示範資料的既有情境上結果不變。
- **必須排在 3c 之後**（硬依賴）：3a／3b 期間的存檔關卡用舊鍵 `holdout_golden_fpr`（段內單次誤報率），3e 沒有段內，這個鍵會是 null，舊關卡會把**每一次** 3e 建模都當成 `fpr_unmeasured` 擋下不存檔。3c 改成「一律存成待啟用版本、由啟用關卡判斷」之後，3e 才能接上。
- 依賴 3b：`fwer_rule.decide`、`forecast(..., half=)`、`demo.fwer_preview`，以及**計時集中在單一函式**（建議 `fwer_rule._seconds_per_window(probe, window, max_seconds)`），3e 的測試要 monkeypatch 它（§6 T3e-12）。3b 若沒有這個接縫，3e 加上（只搬移、不改計時邏輯）。
- 依賴 3a：schema 2、`activation.activation_blockers`、`_group_stats`、`_score_group`、`_acceptance_report_v2`；依賴第二步：`demo._timeline_scope`。
- 判斷規則是**程式常數**（`MIN_BLOCKABLE_WINDOWS = 2`），不新增設定（Rule 2：使用者沒有要求；最少時段數已由既有設定把關）。

### 1.1 Rule 7：真值決定訓練列數（明確例外）

第三步 §3.1 與第二步都寫「真值只用來評估，不參與建模或選段」。3e 用真值（「已確認正常」「已知偏移」標記）決定訓練用整段還是前半。使用者裁決 (e) 本身就以真值為條件（「資料有已確認正常的基準段外資料時」），所以接受，並寫明例外的邊界：

- 真值**只**決定「整段 vs 前半」這一個二選一；**不**決定用哪些列的數值、不改選段、不排除任何訓練列（選段內的已知偏移列照樣進訓練，只揭露）。
- 第三步 §3.1 該句在 devlog 標為「3e 起有此例外，待修正措辭」；`acceptance_from_dataset` 的 docstring 同步改寫。

---

## 2. 何時改用整段擬合

### 2.1 規則（`acceptance.plan_fit`，新函式，建模前呼叫，不擬合）

輸入：使用者選段 mask `sel`、真值 `gt.drift_mask`、資料 `frame`、有效窗長 W、停機門檻（policy 快照的 `stop_gap_minutes`）、模型的持續段數 k（`DEFAULT.drift_persistence_k`，目前 2）、`mode`（`"auto"` 或測試用的 `"half"`）。

1. `mode == "half"` → 前後各半，`reason_code="forced_half"`。
2. `gt.drift_mask is None`（沒有真值，例如 API 的自家資料）→ 前後各半，`"no_truth"`。
3. 所選基準段含**一種以上產品**（有產品欄時，`frame[GRADE_LABEL].iloc[gidx]` 的種類 > 1）→ 前後各半，`"selection_mixed_products"`。理由：整段擬合時適用產品取自整段選段，混進的少數列會讓另一個產品整個 campaign 變成「段外」，切換條件由別的產品觸發、誤報改在別的產品上量（tep [0,610) 含 10 筆 B：整段 E_out＝6，其中 B campaign [610,900) 也算段外；前後各半 E_out＝4。`plan_only.jsonl`）。
4. 用「假設整段訓練」的訓練列算分段：`scopeF = demo._timeline_scope(SimpleNamespace(training_rows=gidx.tolist()), frame, W, stop_gap)`；段外列 `outside = (scopeF.segments >= 0) & ~drift_mask & ~sel`；`E_out = decidable_windows(outside 的列號, scopeF.segments, W, k)`（§2.3）。
5. 同時用「前後各半時的訓練列」（`split_golden_indices` 的前半）算 `scopeH`，得到 `E_in_half`（後半 ∩ 適用 ∩ 非偏移）與 `E_out_half`，只供揭露（§4.2），**不**參與判斷。
6. `E_out ≥ MIN_BLOCKABLE_WINDOWS` → **整段擬合**（`mode="full"`，`"outside_available"`）。否則前後各半：段外 0 列時 `"no_outside_rows"`，其餘 `"outside_too_short"`。

k 用**模型的**持續段數，不用啟用當下可改的「驗收誤報計法」：建模方式在建模當下凍結；而且 k=2 時「可判定持續」的時段數 ≤「可評分」的時段數，計法改成單次時段數只會更多。

API 另有僅供測試與研究用的**私有**關鍵字 `_fit_mode="auto" | "half"`（預設 `"auto"`；UI 不傳，不列入公開 API 文件）。不提供強制整段：段外不足時整段擬合等於沒有誤報驗收。舊路徑（`policy is None`）傳 `_fit_mode` → ValueError（同一個值不能有兩個來源）；值不是 `"auto"`／`"half"` → ValueError。

### 2.2 共用的判斷（`deploy/activation.py`，只吃數字）

```python
MIN_BLOCKABLE_WINDOWS = 2   # (c) 關卡下，n 段全部誤報時能被擋下的最小 n；1/1 的下限剛好等於 5%，擋不下

def fpr_exceeds(view) -> bool:            # 3a 既有函式，只改比較
    ...
    if FPR_GATE_RULE == "lower":
        return float(view["lower95"]) - TARGET_FPR > 1e-9   # 1/1 的下限是浮點的 0.05，明訂「等於不算超標」

def choose_primary(mode: str, out_dec: int | None, in_dec: int | None, out_available: bool) -> str:
    """驗收的主要群組（plan_fit 與 _acceptance_report_v2 共用同一個門檻）。
    整段建模：一定是段外。前後各半：段外自己就能顯示超標（≥ MIN_BLOCKABLE_WINDOWS）就用段外（較不樂觀）；
    否則用可判定段數較多的一組，同數且 > 0 時用段外。"""
    if mode == "full":
        return "outside"
    if not out_available:
        return "inside"
    o, i = int(out_dec or 0), int(in_dec or 0)
    if o >= MIN_BLOCKABLE_WINDOWS:
        return "outside"
    return "outside" if o > 0 and o >= i else "inside"
```

- `out_dec`／`in_dec` 是評分後 `_group_stats` 的 `eligible`（模型的 k）；`plan_fit` 用的是評分前的 `decidable_windows`。兩者同一套格線與累計規則；評分後只會因 `unavailable` 或段外 100 段上限而**變少**，不會變多（§2.3）。
- 前後各半時，`plan_fit` 已保證 E_out < 2，所以段外不可能因 `o ≥ 2` 成為主要群組（除非是 `no_truth`／`selection_mixed_products`／`forced_half` 而段外本來就夠）。
- `fpr_exceeds` 的改動只影響「下限剛好等於 5%」的情況（實際上只有 1/1）；測試鎖定 1/1 不擋、2/2 擋（T3e-1b）。

為什麼不採紅隊二的替代（「段外有任何一段連續 ≥ W 筆就整段」）：那會讓 E_out＝1 的選段改整段，(c) 下誤報關卡永遠擋不下；E_out＝0 但段外有時段的選段改整段，得到 `fpr_unmeasured`，而前後各半時後半其實量得到。兩位紅隊的目標（單一真相、保留擋得下的證據）用同一個門檻同時達成。

### 2.3 可判定時段數 `decidable_windows(rows, segments, window, k) -> int`

不評分就能算，而且與實際驗收**同一套格線與累計規則**：

- 格線：把 `rows` 切成連續列區段，每個區段從自己的第一列起，每 W 列一段（同 `_score_group`）。
- 一段跨段號或含 −1 → 不適用，累計歸零；段號和前一段不同 → 累計歸零（同 `poll_once` 的 `segments` 規則與 `_group_stats`）。
- 一段之前在同一區段、同一段號內已累計 ≥ k−1 個適用時段 → 算一個可判定時段。
- 累計邏輯抽成一個小 helper 讓 `decidable_windows` 與 `_group_stats` 共用（只動 3a 新寫的程式）。
- **與評分後 `eligible` 的關係**：沒有 `unavailable`、段外沒有超過 `OUTSIDE_MAX_WINDOWS`（100 段）時相等；否則評分後較少。**不在建模時比對兩者、不拋錯**（原設計的 RuntimeError 自檢刪除：長歷史資料超過 100 段時一定不相等，照字面實作會讓每次建模拋錯）。`fit_plan.outside_decidable` 記錄評分前的值，`groups.outside.eligible` 記錄評分後的值，畫面以後者為準；兩者不同時驗收卡已有「段外共 N 段，只評了前 100 段」或「段外有 N 段無法評分，已排除」的揭露（3a）。
- 評分後段外的 `eligible` 變成 0 或 1：驗收照樣完成，主要群組仍是段外（整段建模沒有段內），關卡給 `fpr_unmeasured`（§4.3 的整段版文字）或依 (c) 判斷；不回頭改用前後各半（避免一次建模擬合兩次、出現兩個模型）。

### 2.4 試算：選段、E_out 與選到的做法（W=60、k=2；`plan_only.jsonl`，與紅隊 check1／check5 一致）

| 資料 | 選段 | 產品 | E_out（整段） | E_in_half | 做法 | 主要群組 | 3a 原規則的主要群組 |
|---|---|---|---|---|---|---|---|
| tep | 自動 [0,600) | A | 4 | 4 | 整段 | 段外 | 段外 |
| tep | [0,300) | A | 8 | 1 | 整段 | 段外 | 段外 |
| tep | 勾選批次 {0,2}＝[0,600)+[900,1200) | A | 0（段外 0 列） | 5 | 各半（`no_outside_rows`） | 段內 | 段內 |
| tep | [0,600)+[900,1080) | A | 1 | 4 | 各半（`outside_too_short`） | **段內** | 段外（1 段） |
| tep | [0,610)（含 10 筆 B） | A、B | 6 | 3 | 各半（`selection_mixed_products`） | 段外（E_out_half 4） | 段外 |
| tep_tp | 自動 [510,1245) | A | 39 | 5 | 整段 | 段外 | 段外 |
| tep_tp | 勾選批次 {0}＝[0,3000)（＝長度優先推論） | A | 4 | 24 | 整段 | 段外 | 段外 |
| tep_tp | [0,3000)+[3300,3480) | A | 1 | 24 | 各半（`outside_too_short`） | **段內** | 段外（1 段） |
| tep_tp | [0,3030)（含 30 筆 B） | A、B | 6 | 23 | 各半（`selection_mixed_products`） | 段外（E_out_half 4） | 段外 |
| tep_tp | [0,1000) | A | 36 | 7 | 整段 | 段外 | 段外 |
| synthetic | [0,300) ／ [0,200) ／ [0,110) | A | 4 ／ 4 ／ 6 | 1 ／ 0 ／ 0 | 整段 | 段外 | 段外 |

- 精靈清單上的 tep、tep_tp，用任何**單一產品、單一連續**選段都走整段擬合。
- 退回前後各半的常見路徑：沒有真值的自家資料（API）；在精靈第②關「勾選生產批次」把模型產品所有已確認正常的批次都勾進去（tep {0,2}，畫面引導出來的操作，不是少見情況）；選段混到其他產品。

### 2.5 實驗全表（3e 實驗，單一實現，啟用關卡 (c)）

| 資料／選段 | 做法 | 段外持續（單次） | 段內持續 | 偏移單次（持續） | 加強檢查 | (c) |
|---|---|---|---|---|---|---|
| tep [0,600) | 各半 | 1/4（2/5） | 0/4 | 5/5（4/4） | 開（iid 0.36 秒） | 可 |
| | 3e | 0/4（1/5） | — | 5/5（4/4） | 開（iid 1.36 秒） | 可 |
| tep [0,300) | 各半 | 0/8（1/10） | 0/1 | 5/5 | 開 | 可 |
| | 3e | 1/8（2/10） | — | 5/5 | 開 | 可 |
| tep [0,450) | 各半／3e | 0/5 ／ 0/5 | 0/2 ／ — | 5/5 ／ 5/5 | 開 ／ 開 | 可 ／ 可 |
| tep [150,450) | 各半 | 1/6 | 0/1 | 5/5 | 開 | 可 |
| | 3e | 0/6 | — | 5/5 | 開 | 可 |
| tep_tp 自動 [510,1245) | 各半 | 24/39（31/42） | 0/5 | 5/5（4/4） | 關（m=2） | 不可：段外 |
| | 3e | 15/39（22/42） | — | **3/5（1/4）** | 關（m=4） | 不可：段外 |
| tep_tp [0,3000) | 各半 | 0/4 | 2/24 | **0/5** | 開（m=8） | 不可：偏移 |
| | 3e | 0/4 | — | **5/5（4/4）** | 開（m=16） | **可** |
| tep_tp [0,1000) | 各半 | 10/36 | 0/7 | **5/5** | 關（m=2） | 不可：段外 |
| | 3e | 3/36 | — | **0/5** | 關（m=5） | 不可：偏移 |
| tep_tp [0,1500) | 各半 | 4/28 | 0/11 | 0/5 | 關（m=4） | 不可：段外＋偏移 |
| | 3e | 2/28 | — | 0/5 | 開（m=8） | 不可：偏移 |
| tep_tp [1000,2500) | 各半 | 0/26 | **4/11** | 5/5 | 關（m=4） | 不可：段內 |
| | 3e | 0/26 | — | 5/5 | 開（m=8，block_len 349）| **可**（穩健性 **NOT VERIFIED**，§3.4） |
| tep_tp [0,2000) | 各半 | 3/19 | 0/15 | 0/5 | 關（m=5） | 不可：偏移 |
| | 3e | 3/19（16%，上限 35.9%） | — | 5/5 | 開（m=11） | **可**（(a) 會擋） |
| synthetic 4 種選段 | 兩者 | 都 0/4–0/5 | 0/0–0/1 | 都 5/5 | 開（iid） | 都可 |

紅隊在 3e 下另掃的 tep_tp 選段（sweep，單一實現）：可啟用 [0,1800)、[0,2500)、[0,2800)、[300,3000)、[1000,3000)、[1500,3000)、[510,2000)；被擋 [0,1200)（加強檢查關，偏移 0/5）、[0,2200)（段外 4/16，下限 9.0%）、[500,3000)（偏移 2/5）。

讀法與限制：
- 每格是單一實現，時段數 4–39，兩種做法的大多數差異在 95% 範圍內。tep 與 tep_tp [0,3000) 已補驗多個 seed（§0.4）；其他格仍是單一實現。
- 3e 的偵測增益**全部來自加強檢查**：tep_tp [0,3000) 在 3e 下關掉加強檢查時偏移 0/5。
- **「m ≥ 8 就一定抓得到」不成立**：tep_tp [0,1500) 在 3e 下 m=8、加強檢查開，偏移仍 0/5（random_state 7、123 下相同）。
- tep_tp [0,2000) 以段外 3/19（16%）通過 (c)，是 (c) 的預期寬鬆；所以醒目顯示上限（35.9%）更重要。

### 2.6 為什麼不加「整段擬合後加強檢查仍不開 → 退回前後各半」這條混合條件

| | 只用 §2.1（採用） | 再加混合條件（不採用） |
|---|---|---|
| 實驗中會改變做法的選段 | — | tep_tp 自動、tep_tp [0,1000)（另加紅隊掃到的 [0,1200)） |
| 這些選段的啟用結果 | 全部不能 | 全部不能（段外 24/39、10/36） |
| 改變的是什麼 | — | 只改擋下原因與數字；偵測力回到 5/5，但段外誤報也回到較高水準 |
| 遠端正常資料（check6，29 段） | 自動 0/29、[0,1000) 0/29 | 自動 5/29、[0,1000) 7/29 |
| 何時決定 | 建模前，只看標記與分段，第②關就能預告 | 要先整段擬合才知道 block_len、m、計時，**第②關無法預告**；要擬合兩次 |

結論：在 3e 下加強檢查沒開的 tep_tp 選段 3/3 都被擋，混合條件只會改變本來就不能啟用的情況，卻讓建模方式取決於擬合後的量。3e 用偵測力換來的是遠端資料上也看得到的誤報下降。剩下的風險是「偵測力降到剛好 > 50% 仍算通過」（tep_tp 自動在 3e 下單次 3/5、持續 1/4）；這是偵測力既有定義（單次窗 > 0.5）的問題，不是 3e 引入的，本步驟不改定義（Rule 3），只並列持續口徑（3a 已做）並加代價提示。交使用者確認（§10 Q-3e-1）。

### 2.7 不加段外保護帶（補充試算 `designer\guard.py`）

| 選段（3e） | 不留保護帶 持續/可判定 | 保護帶 W | 保護帶 max(W, block_len) |
|---|---|---|---|
| tep_tp 自動 | 15/39 | 15/37 | 15/37 |
| tep_tp [0,1000) | 3/36 | 3/35 | 3/35 |
| tep_tp [0,1500) | 2/28 | 2/27 | 2/27 |
| tep_tp [1000,2500) | 0/26 | 0/24 | 0/14 |
| tep_tp [0,2000) | 3/19 | 3/18 | 3/18 |
| tep_tp [0,3000) | 0/4 | 0/4 | 0/4 |
| tep [0,300) ／ [150,450) | 1/8 ／ 0/6 | 1/7 ／ 0/4 | 1/7 ／ 0/4 |

緊鄰選段的時段在所有 3e 情境下都沒有告警；拿掉它們只讓分母少 1–2 段。所以**不做**保護帶（Rule 2）。

**時間鄰近另要揭露**（列號相鄰看不到）：tep_tp 的乾淨回歸段 [3300,3600) 是同一段 Mode-1 模擬接續下去的資料（原始池 [3200,3500)），只比基準段 [0,3000) 晚約 200 筆。所以 3e [0,3000) 的段外誤報證據離訓練結尾只有 200–500 筆；前後各半時段內證據也是同一段資料。紅隊用從未進入資料集的遠端資料（原始池 [4200,6000)）驗證：鄰近效應**沒有**讓 3e 看起來比較好（§0.4）。寫進 devlog 與 T3e-2 的 docstring。

---

## 3. 資料流與接口

### 3.1 `acceptance.acceptance_from_dataset`（新路徑）

```
gm = 使用者選段 mask；gidx = flatnonzero(gm)
plan = plan_fit(gm, gt.drift_mask, fr, window=W, stop_gap_minutes=snap.stop_gap, k=DEFAULT.drift_persistence_k, mode=_fit_mode)
if plan.mode == "full": fit_idx, hold_idx = gidx, 空
else:                    fit_idx, hold_idx = split_golden_indices(gidx, 1 - holdout_frac)   # 與今天相同
Xfit = X[fit_idx]；Y 健康照舊只用 fit_idx 的 Y 擬合（列數變多，可能多建出 y_health，§3.6）
hi = HealthIndex().fit(Xfit)                               # 只擬合一次（test_model_consistency 鎖定）
rule, hi = fwer_rule.decide(hi, W, …)                       # 3b；n_fit = len(fit_idx)，計時在這個模型上量
bundle = build_bundle(…, compute_fwer=rule.enabled)；bundle.training_rows = fit_idx
report = _acceptance_from_frame_v2(…, hold_idx, plan)       # 段外＝normal & ~gm（與今天相同）
report.fit_plan = plan（序列化欄位，§3.2）
```

- `_acceptance_from_frame_v2`：`plan.mode == "full"` 時不評段內（`inside_idx` 為空），段內群組寫成「不適用」（§3.2）；SPC 對照基準改用訓練列（§3.5）；Y 改量段外（§3.6）。
- `_acceptance_report_v2`：主要群組改呼叫 `activation.choose_primary(plan.mode, outside.eligible, inside.eligible, outside 可得)`（§2.2）。
- **沒有建模時的自檢**（原設計的 RuntimeError 刪除，理由見 §2.3）；「預覽與建模用同一個 plan」由 T3e-4 鎖定。
- 選段混到已知偏移：段內本來就排除；整段擬合時這些列**全部**進訓練。不改成擋下（前後各半也會用到前半的偏移列），只改揭露文字（§4.2）。

### 3.2 驗收紀錄欄位（schema 2 上加法；`AcceptanceReport` 新選填欄位 `fit_plan: dict | None = None`、`spc_ref_group: str | None = None`、`y_fpr_group: str | None = None`，`schema2_fields` 帶出）

```jsonc
"fit_plan": {
  "version": "3e-2026-10",
  "mode": "full",                        // full＝整段擬合；half＝前後各半
  "reason_code": "outside_available",    // outside_available | outside_too_short | no_outside_rows | no_truth | selection_mixed_products | forced_half
  "selection_rows": 735, "fit_rows": 735, "holdout_rows": 0,
  "selection_products": {"A": 735},      // 選段內各產品列數（沒有產品欄時為 null）
  "outside_decidable": 39,               // 評分前的 E_out；評分後以 groups.outside.eligible 為準
  "inside_decidable_if_half": 5,         // 若用前後各半，基準段後半可判定的段數（只供揭露）
  "outside_decidable_if_half": 39,
  "min_blockable": 2, "window": 60, "k": 2
},
"groups": {
  "inside": {"source": "full_fit",       // 整段擬合時段內不適用；計數欄位全部 null（fpr_view 視為不可得）
             "rows": 0, "row_runs": [], "windows": null, "scored": null, "eligible": null,
             "single": null, "persistent": null, "events": null, "not_applicable": null, "unavailable": null},
  "outside": { …與 3a 相同… }
},
"primary_group": "outside",
"selection_contamination": {"drift_rows": 0, "other_product_rows": 0, "products": {"A": 735}},
"spc_ref_group": "training",             // SPC 盲對照的基準：training（整段）| inside（前後各半）
"holdout_golden_fpr": null,              // 舊鍵原意不變（段內單次超標率）；沒有段內就是 null
"y_fpr_group": "outside"                 // §3.6；前後各半時為 "inside"
```

- **沒有 `fit_plan` 的 schema 2 紀錄**（3a–3c 期間建的）一律視為 `half`；畫面與關卡用 `.get`。已存紀錄的 `primary_group` 不重算（封存不改）。
- `golden_floor`、`n_golden_holdout` 在整段擬合時分別是 NaN／0：`_acceptance_dict` 寫入前要確認 JSON 安全（`allow_nan=False` 不拋），比照 3a 對 `holdout_golden_fpr` 的處理（T3e-9）。
- registry 模型紀錄的 `golden_range`／`n_golden` 取 `bundle.training_rows`，整段擬合時自然變成整段選段，意義正確，不改程式。

### 3.3 與 3a 的接口

| 3a 元件 | 3e 怎麼用 | 改動 |
|---|---|---|
| `_group_stats`、`_score_group`、`OUTSIDE_MAX_WINDOWS` | 段外群組的定義與評分完全相同 | 累計邏輯抽成共用 helper |
| `decidable_windows`（新） | 與 `_group_stats` 共用累計 helper | 新增 |
| `_acceptance_report_v2` 的主要群組 | 改呼叫 `choose_primary` | **規則改**（Rule 7：原規則「段外有時段就用段外」在段外 0–1 段時讓段內證據失效；示範資料既有情境不變） |
| `fpr_exceeds` | 下限比較加 1e-9 容差 | **比較改**（只影響 1/1） |
| `_acceptance_report_v2` 的 SPC 對照 | full 時 G＝訓練列 ∩ 真值正常 | 小改（§3.5） |
| `_acceptance_from_frame_v2` | 多收 `plan`；full 時跳過段內、Y 改段外；`selection_contamination` 加 `products` | 小改 |
| `activation_blockers` | **判斷邏輯不變**（仍只從 groups／drift／y_fpr_ok 推導）；文字依 `fit_plan.mode`、主要群組、`fwer_rule` 改寫（§4.3） | 文字 |
| `workbench.acceptance_card`、`acceptance_brief` | 加「建模方式」區塊、段內列文字、揭露（§4） | 小改 |

### 3.4 與 3b（D1 加強檢查規則）的接口

- `fwer_rule.decide(hi, W, …)` 不改；整段擬合時 `n_fit = len(selection)`，block 路徑的 m 約加倍（3e 偵測增益的唯一來源）。
- **block_len 的數值只用來判斷是否 > 1**（`drift.py` 的 `mmd_pvalue`、`wasserstein_magnitude` 只檢查 ≤ 1；`health.py` 的 `_fwer_l2_block_` 只用布林值）。原設計「block_len 7→39、42→349，不能用前後各半推估」的意思只是**路徑可能不同**（iid vs block），已更正。
- **統計上的限制（NOT VERIFIED）**：整段擬合排除 tep_tp 前約 300 筆的選段，block_len 估到 349–411（[1000,2500) 的 349 接近上限 n//4＝375）。這代表資料強相依或不平穩，D1 的 m＝⌊n_cal/W⌋ 只數時段、不看相依長度，m ≥ 8 不代表有 8 個有效的比較樣本。§2.5 的 [1000,2500)「可啟用」因此標穩健性未驗證。「block_len 接近 n//4 時揭露『所選基準段可能不平穩』」可彌補 3e 沒有前後半檢查的缺口，列 **P1**（本步驟不做）。
- `forecast(n_selected, window, *, half, min_cal_windows)`：精靈傳 `half = (plan.mode == "half")`。tep_tp 自動 735 筆在 3e 下「約需 1,438 筆」（原本寫 2,876）。
- `demo.fwer_preview(dataset, golden_spec, window, features)`（第②關「試算加強檢查會不會開」）**必須呼叫同一個 `plan_fit`**，並在**同一種擬合**（整段或前半）的模型上計時，不可沿用前半模型的秒數。
- `workbench.fwer_note` 的「要開啟需要的長度」：full 時寫「建模用的正常基準段約 {need_fit} 筆以上（整段都用來訓練）」；half 時維持「約 {need_sel} 筆以上（其中前半 {need_fit} 筆用來訓練）」。
- **iid 計時**：整段擬合讓計算時間約變 4 倍（tep 300→600 筆 0.36→1.36 秒；tep 400→800 筆 0.5–0.6→1.8–2.2 秒）。判定仍由 D1 的每段上限決定，3e 不另設成本規則；但判定翻成 `iid_slow` 時，驗收卡要說明（§4.2），因為這是 3e 造成的。

### 3.5 SPC 盲對照（`spc_blind`）

3a 用段內列 G 當單變數 SPC 的基準均值與標準差，只有 `len(G) > 0` 時才算 `spc_excess`、`spc_blind`。整段擬合沒有段內，照原樣實作會讓 `spc_blind` 永遠是 None，`passed` 與 verdict 的「隱性偏移：多變量抓到、單變數 SPC 漏掉」（DoD#2 的核心證據）在所有 3e 紀錄上無聲變空值。

本設計：整段擬合時 **G＝訓練列 ∩ 真值正常（排除選段內的已知偏移列）**，`spc_ref_group="training"`；前後各半維持段內，`spc_ref_group="inside"`。

擇訓練列、不擇段外的理由（Rule 7，紅隊二給了兩個選項）：
- 現場 SPC 管制線本來就由基準段訂；前後各半時 G 也是基準段裡的資料（後半），語意一致。
- 段外隨選段改變、可能包含換線回來的段，用它當 SPC 基準會讓「SPC 抓不抓得到」跟著選段外的資料變動。
- `spc_blind` 不是啟用條件（第三步 §3.4），擇哪一個都不影響能否啟用。
- 寫進 devlog。

### 3.6 品質（Y）側

實驗發現：整段擬合時 Y 擬合列數加倍，**更常建出 `y_health`**（tep 自動、tep [0,450)、tep_tp 自動、synthetic 自動只有在 3e 下才有）；而 3a 的 Y 誤報只定義在段內，3e 沒有段內，Y 關卡會無聲消失。

本設計（待使用者確認 §10 Q-3e-2）：
- 整段擬合時，`_y_holdout_fpr`（3a 的同一個函式，不改內容）改在**段外列**上算，`y_fpr_group = "outside"`；前後各半維持段內。
- 兩種做法下，只要 `y_health` 存在而 `y_holdout_fpr` 是 null（每段 Y 觀測 < `y_map_min_obs`＝5），驗收卡加一行：「品質（Y）側誤報：未量測（每段只有約 N 筆品質量測，少於 5 筆）。」實驗中所有情境的 Y 可評時段都是 0（W=60 時每段約 3 筆 Y），所以這一行在示範資料上一定會出現。
- 影響範圍：`runner.poll_once` 的告警只用 `hi.score`，`y_health` 不影響首頁燈號與持續告警；它影響時間線的 Ŷ 對照圖與異常證據的 Y 欄位。
- 第三步 §11.3「不做段外 Y 側誤報」是在「段內一定存在」的前提下寫的；3e 破壞了這個前提，依 Rule 7 擇「Y 關卡改量段外」，devlog 標記 §11.3 該句待修正。

### 3.7 與 3c（建模／啟用分開、(c) 關卡）的接口

- `activation_blockers` 的判斷不變：full 時段內 `fpr_view` 不可得 → 不會出現 `fpr_high_inside`；主要群組一定是段外。
- 第三步 §6.3「被擋時，加強檢查說明不顯示『想開啟』那段」**維持**；整段建模且 `block_short` 時，長度的事實改由 `drift_low` 的補救文字提供（§4.3），兩處不重複。前後各半時加長沒用（[0,3000) 各半仍 0/5），整段建模時加長有證據（加強檢查開的選段 13 個中 10 個可啟用、沒開的 3 個全擋），所以只在整段建模放寬。仍**不寫**「改用長度優先／自動建議」（T6-6、T7-10 的限制不變）。
- 3c 的 T6-5／T6-13 期望隨 3e 改變（§5）。tep_tp 自動仍被擋，原因數字由 24/39 變成 15/39（下限約 25%）。

### 3.8 驗收資料與訓練資料不重疊

- 依列號：段外＝`~sel`，訓練＝`sel`（full）或 `sel` 的前半（half），重疊為 0。T²／SPE／DQI 的標準化、FWER 校準段（block 路徑取訓練段最後 1/3、iid 路徑取 seed 42 隨機 1/3）、L1/L2 子模型、L4 都只來自訓練列（紅隊讀 `health.py` 確認）。T3e-2 用 `bundle.training_rows` 與 `groups.outside.row_runs` 直接斷言。
- 依數值：**tep 有重複列**。tep 的 iid adapter 從有限池子**放回抽樣**（`adapters/tep.py` 的 `rng.choice(..., replace=True)`）：1,800 列只有 1,647 種不同的列。3e [0,600) 時乾淨回歸段 300 列中有 49 列與訓練列完全相同（期望值 1−(1−1/3000)^600 ≈ 18.1%，實測 16.3%，紅隊核算合理）；前後各半時段外 24/300、段內 32/300。這是合成資料的性質，不是管線洩漏；讓 tep 的驗收在兩種做法下都略偏樂觀，3e 約加倍。**不改程式**，寫進測試 docstring 與 devlog（Rule 12）。
- 依時間：tep_tp 回歸段是同一段模擬晚約 200 筆的資料（§2.7），遠端資料驗證沒有讓 3e 看起來比較好。

---

## 4. 精靈畫面

### 4.1 第②關：選段讀數後面加一行「建模方式」（`demo.fit_plan_preview(dataset, golden_spec, window)` → `plan_fit`，與建模同一函式；不擬合，約 0.1–0.2 秒）

- 整段擬合：
  > 建模方式：**整段建模**。所選的 735 筆全部用來訓練；誤報改在基準段外的已確認正常資料上檢查（可判定 39 段）。

  段外可判定 < 16 段時加一句：「誤報證據只有 4 段；這麼少的段數無法分辨誤報率 2% 和 20% 的模型，請看驗收卡上的 95% 上限。」（依第三步 §0.3 操作特性表）
- 退回前後各半（有真值但段外不足）：
  > 建模方式：**前後各半**。基準段外的已確認正常資料不足以檢查誤報（可判定 1 段；至少要 2 段才可能顯示誤報超標），所以前半 1,590 筆訓練、後半 1,590 筆檢查誤報。訓練資料只有一半；同一段資料的後半檢查可能偏樂觀。勾選的正常批次越多，基準段外可檢查誤報的資料越少。
- 選段含多種產品：
  > 建模方式：**前後各半**。所選基準段含 2 種產品（A 600 筆、B 10 筆）；整段建模會把 B 也當成適用產品、在 B 的資料上檢查誤報，所以改用前後各半。請確認是否要把 B 的資料選進來。
- 沒有真值：
  > 建模方式：**前後各半**。這份資料沒有「已確認正常」的標記，只能用基準段前半訓練、後半檢查誤報。
- 長度提示（3b 的被動提示）依建模方式改用 `forecast(half=…)` 的數字。

### 4.2 第④關驗收卡（`workbench.acceptance_card`）

最上方、「誤報」標題之前，新增「建模方式」區塊（一般字級）：

**整段建模**
> **建模方式：整段建模**（所選基準段 3,000 筆全部用來訓練）
> 為什麼：這份資料在基準段外有已確認正常的資料（可判定 4 段），可以直接拿來檢查誤報，不必把基準段切一半。訓練資料多一倍，加強檢查也較容易開啟。
> 代價：沒有「基準段前半和後半是否一致」的檢查，基準段本身的問題只能從下面的「偵測力」看出來。
> 誤報證據：整段建模只在基準段外 4 段上量；若用前後各半，還會多基準段後半 24 段（同一段資料，可能偏樂觀）。（只在 `outside_decidable < inside_decidable_if_half` 時出現）

**前後各半**：沿用 §4.1 的文字（「為什麼」寫退回原因）。

其他改動：
- 誤報表的段內列：整段建模時顯示「基準段後半：不適用（整段建模，基準段全部用於訓練）」，各欄「—」，結果欄「不適用」。表格結構不變。
- 3a 的「基準段後半未量測：…只用段外資料判斷」只在前後各半時出現。
- 主要群組是段內時（前後各半、段外不足），段外列加小字「段外只有 1 段可判定，不足以顯示誤報超標，誤報以基準段後半為準」。
- 樣本有限的醒目框（第三步 §8.3），整段建模時加一句：「整段建模時誤報證據只來自基準段外；這些時段多是同一段連續資料，彼此相關，實際的不確定性比上限顯示的更大。」
- 選段含已知偏移：整段建模時寫「所選基準段含已知偏移 N 列（已從驗收排除，但整段建模時**全部**用於訓練）」；前後各半維持「訓練用到的前半仍包含它們」。
- 選段含多種產品（只會在前後各半出現）：「所選基準段含 2 種產品（A 600 列、B 10 列）」，比照已知偏移的揭露文字。
- 品質（Y）側：§3.6 的「未量測」一行；有量到時寫「品質（Y）側誤報（基準段外）：…」或「（基準段後半）：…」。
- SPC 對照的說明加註基準：「單變數 SPC 對照：以訓練用的基準段（整段）訂管制線」或「（基準段後半）」。
- **選擇偏誤揭露（A10）**：整段建模時從小字改成一般字級：「同一份資料換不同選段，結果不一定隨長度變好；反覆換選段直到通過，會讓驗收數字偏樂觀。每次建模都會留下一個待啟用版本。」
- **3e 的代價提示**（醒目框 `pg-notice warning`；條件：`fit_plan.mode=="full"` 且 `fwer_rule.enabled is False` 且 `fwer_rule.reason_code ∈ {"block_short","iid_slow"}`）：
  - `block_short`：
    > **整段建模，但加強檢查沒有開：** 這條線的資料前後相依，比較樣本只有 5 段（門檻 8 段；建模用的正常基準段約 1,438 筆以上才會開）。這時偵測只靠一般檢查；在模擬資料上，這種情況下整段建模的偵測力可能比前後各半差（例：0/5 對 5/5）。請看下面的偵測力：持續告警段數若明顯少於單次超標段數，代表偏移要拖比較久才會變成待辦。
  - `iid_slow`：
    > **整段建模，加強檢查因計算時間沒有開：** 整段建模的訓練資料是前後各半的兩倍，這台電腦上加強檢查每段要 2.24 秒，超過上限 2 秒（模擬資料上，訓練筆數加倍時計算時間約變 4 倍；秒數會隨電腦與當下負載不同）。偵測只靠一般檢查。有權限的人可以在「判斷規則設定」調高上限，但時間線、首頁與排程都會變慢。

  在 tep_tp 自動選段（3e 下單次 3/5、持續 1/4）與 tep_tp [0,1000)（偏移 0/5，同時被 `drift_low` 擋下）會出現 `block_short` 版本。

### 4.3 擋下原因的文字（`activation.py`，只改文字、不改判斷）

| code | 前後各半 | 整段建模 |
|---|---|---|
| `fpr_unmeasured`（主要群組＝段內） | 維持 3a：「基準段後半只有 N 筆，不足一段…」＋補救「選更長的正常基準段…」 | 不會出現（整段建模沒有段內） |
| `fpr_unmeasured`（主要群組＝段外；依 §2.2 只會在整段建模出現） | — | 原因：「基準段外的已確認正常資料共 N 段，其中沒有可判定{計法}的時段（M 段無法評分）。」補救：段外 `scored > 0` 且計法＝持續時：「改用單次計法可以量到 S 段（『判斷規則設定』，需填理由）；或提供更多已確認正常的資料。」否則：「請檢查這些時段的資料品質；這是資料本身的限制，換選段不一定有用。」 |
| `drift_low` 補救 | 維持 3a：「…目前精靈用基準段前半訓練、後半驗收，訓練資料只有一半；若仍抓不到…」 | 依 `fwer_rule` 只寫事實（下列） |
| `y_fpr_high` | 「品質（Y）側在基準段後半誤報…」 | 「品質（Y）側在基準段外的已確認正常資料誤報…」 |

整段建模的 `drift_low` 補救（開頭都保留「若第①關取消勾選了部分參數，請改回全參數。」）：
- 加強檢查因長度不足沒開（`block_short`）：「這次已用整段基準（N 筆）訓練，但加強檢查沒有開（資料前後相依；建模用的正常基準段約 1,438 筆以上才會開），偏移只靠一般檢查。加長確認正常的基準段可以讓加強檢查開啟，但不保證抓得到偏移（模擬資料上，加強檢查開了的選段也有抓不到的）；請對照操作紀錄，只選確認正常的期間。」（1,438＝3·門檻·W−2，取模型保存的門檻與窗長）
- 加強檢查因計算時間沒開（`iid_slow`）：「這次已用整段基準訓練，但加強檢查因計算時間超過上限沒有開，偏移只靠一般檢查。有權限的人可以調高『加強檢查每段計算上限』（會讓時間線與首頁變慢）後重新建模。」
- 加強檢查已開，或 `no_split`：「這次已用整段基準訓練{、加強檢查也已開啟}，仍抓不到這些偏移，代表這份基準段訓練出的模型偵測力不足。換選段的結果不一定較好（模擬資料上結果隨選段長度不單調），請對照操作紀錄。」

刪掉原設計「所選基準段若涵蓋多種操作狀態，模型會變寬鬆…請改選狀態一致的正常期間」：這個因果沒有證據（tep_tp [0,3000) 是同一個 A campaign，8 個變點區段全部乾淨），而且會引導使用者縮短選段、讓加強檢查關掉。不新增 code；不寫「改用前後各半／改用自動建議／長度優先」。

### 4.4 版本紀錄、產線明細、M2 以外的其他地方

- `workbench.acceptance_brief`：schema 2 摘要前面加「整段建模」或「前後各半」；整段建模時段內寫「段內不適用」。
- 版本紀錄頁的基準段欄（`golden_range`）不改程式；整段建模時就是整段選段。
- M2 候選、資料管理不改。

---

## 5. 對既有測試與 benchmark 的影響

### 5.1 benchmark／DoD

`src/health_index/validation/`、`tools/` 都不呼叫 `acceptance_from_dataset` 或 `split_golden_indices`（grep 確認）；舊路徑完全不變。**benchmark 與 DoD 判定不受影響**。DoD#2 在精靈路徑上反而補上：tep_tp 長基準下偏移由 0/5 變 5/5，而且 `spc_blind` 在 3e 下不再消失（§3.5）。

### 5.2 期望值會改的測試（3e 批）

| 測試 | 現在的斷言 | 為什麼在 3e 下舊斷言是錯的 | 改成 |
|---|---|---|---|
| `test_model_consistency.py::test_registry_saves_the_same_model_that_was_accepted` | `calls == [150]`、`training_rows == range(150)` | synthetic (0,300) E_out=4 → 整段擬合 | `calls == [300]`、`training_rows == range(300)`；WHY 不變 |
| `test_acceptance_outside.py::test_outside_baseline_normal_exposes_auto_segment_false_alarms`（T5-2） | 段外 persistent 24、events 5；`holdout_golden_fpr == 0.0` | tep_tp 自動改成整段擬合，段外 15/39 | 加 `_fit_mode="half"` 保留原始示範（段內 0、段外 24）；另斷言預設（3e）下 `fpr_high_outside` 仍在、persistent 15 |
| `test_assets_demo.py::test_inside_unmeasured_but_outside_measured_is_one_truth`（T5-7b） | synthetic (0,110)：段內 0 時段、段外 8 段 | E_out=6 → 整段擬合，段內是「不適用」 | 改用 `acceptance_from_dataset(..., _fit_mode="half")` 保留檢查；另加 3e 版本（T3e-2） |
| `test_acceptance_outside.py` T5-13（選段含已知偏移） | 文字「訓練用到的前半」 | 整段擬合時全部進訓練 | 依建模方式斷言兩種文字 |
| 3a 若有斷言「段外 1 段時主要群組＝段外」或 1/1 下限比較的測試 | 3a 原規則 | §2.2 改規則 | 依 `choose_primary` 改期望（實作前 grep `primary_group`、`fpr_exceeds`；目前 `tests/` 只有 tep_tp 自動與無真值兩處，期望不變） |
| 3b T7-10 `test_golden_readout_warns_when_too_short_for_fwer` | tep_tp 自動讀數含「2,876」 | 整段擬合時需要 1,438 筆 | 含「1,438」與「整段建模」；另加前後各半的情境（tep 勾選 {0,2} 或沒有真值）含「2,876」 |
| 3b T7-15 `test_fwer_preview_matches_build_decision` | 預覽與建模判定相同 | 預覽要用同一個 plan | 斷言 `fwer_preview` 與建模後 `bundle.fwer_rule` 相同，且 `n_fit` 都等於整段選段長度 |
| 3c T6-5、T6-6、T6-13 | tep_tp 自動的原因文字含 24 段等數字 | 3e 下是 15/39 | 改成 3e 數字；T6-13 併入 T3e-11 |

### 5.3 可能改變、需實跑確認（NOT VERIFIED）

- `test_acceptance_outside.py` 的 `tep_acc` fixture（tep (0,600)）：整段擬合後 `eligible (4) < scored (5)` 仍成立；fixture 約 7 秒 → 約 20 秒。
- 其他用 synthetic (0,300)／(0,250) 經 `build_model_for_process` 的測試（`test_assets_demo.py`、`test_fleet.py` 第 137 行 window=30）：會改成整段擬合；推論不影響斷言，但模型檔與 `golden_range` 變成整段。
- `test_workbench_ui.py` 的 `syn_acc` fixture：改成整段擬合；斷言段內數字的地方要改。
- `test_storage_safety` 第 420 行用 monkeypatch 擋在擬合之前，不受影響（紅隊二核對）。
- 全套測試時間：凡經新路徑建 tep 模型的測試都會變慢（約 2–3 倍）。

**確定不改**：`test_acceptance.py` 舊路徑部分、`test_demo.py`、`test_benchmark.py`、M2／資料管理相關測試。

**3e 開工前必做**：`grep -n "build_model_for_process\|acceptance_from_dataset(\|fwer_preview\|forecast(\|primary_group\|fpr_exceeds\|spc_blind" tests/ tools/ frontend/` 重列呼叫點，逐條確認。

---

## 6. 要補的測試（先紅後綠；每條寫 WHY）

| # | 測試（建議檔案） | 內容 | WHY（這條不成立時會漏掉哪個真實失敗） |
|---|---|---|---|
| T3e-1 | `test_acceptance_outside.py::test_decidable_windows_match_scored_eligible` | `decidable_windows` 在 tep_tp 自動＝39、tep (0,600)＝4、synthetic (0,200)＝4；自家資料 A 120 → 停機 2 小時 → A 120（w=20）時跨段歸零；**前提「沒有 unavailable、沒有上限截斷」下**，每例都等於評分後 `_group_stats(...)["eligible"]` | 預估與實際格線不同，就會選了整段擬合卻量不到任何一段 |
| T3e-1b | `test_acceptance.py::test_switch_threshold_is_the_smallest_blockable_count` | `fpr_exceeds` 對 1/1 為 False、2/2 為 True；`MIN_BLOCKABLE_WINDOWS == 2` 且等於「n/n 能被擋下的最小 n」；`plan_fit`：tep [0,600)+[900,1080)（E_out=1）→ `half`、`outside_too_short`、`inside_decidable_if_half==4`；tep_tp [0,3000)+[3300,3480) → `half`、`inside_decidable_if_half==24` | 段外只有 1 段時若改用整段，(c) 關卡永遠擋不下，段內的 24 段誤報證據也被丟掉；浮點剛好相等的比較不能靠運氣 |
| T3e-1c | `test_acceptance.py::test_primary_group_shares_the_switch_rule` | `choose_primary`：full→outside；half 時 (o,i)=(4,24)→outside、(1,24)→inside、(0,24)→inside、(1,0)→outside、(0,0)→inside、段外不可得→inside；經建模：tep [0,600)+[900,1080) 的 `primary_group=="inside"`，且 `alarm_count=1`／`2` 兩種計法下都**沒有** `fpr_unmeasured`；tep_tp 自動仍是 `"outside"` | 切換條件和主要群組規則不一致時，「退回前後各半」的理由和關卡結果互相矛盾（段內量到了卻被判未量測） |
| T3e-1d | `test_acceptance_outside.py::test_outside_cap_does_not_break_full_fit` | 建構的長資料（真值正常、段外 > 100 段可判定；直接呼叫 `plan_fit` 與 `_acceptance_from_frame_v2`）：建模不拋錯、`groups.outside.capped is True`、`fit_plan.outside_decidable > groups.outside.eligible` | 長歷史資料的段外超過上限時，預估與評分後一定不同；若拿兩者比對拋錯，自家資料每次建模都會失敗 |
| T3e-2 | `…::test_full_fit_uses_whole_selection_and_only_outside`（DoD#2 守門） | tep_tp (0,3000)：`fit_plan.mode=="full"`、`training_rows==range(3000)`、段內 `source=="full_fit"`、`primary_group=="outside"`、段外 `row_runs` 與訓練列不重疊、`fwer_rule.m>=8` 且開、偏移單次 5/5、(c) 下沒有 blocker、`spc_blind is not None`、`spc_ref_group=="training"`。突變：同選段 `_fit_mode="half"` → 偏移 0/5、`drift_low`。docstring 寫明 tep_tp 回歸段是同一段模擬晚約 200 筆的資料，以及遠端資料的證據 | 長基準下前後各半讓隱性偏移抓不到（DoD#2 缺口）；驗收資料混到訓練列會低估誤報；SPC 盲對照不能無聲消失 |
| T3e-3 | `…::test_falls_back_to_half_and_says_why` | (a) 沒有真值 → `no_truth`；(b) tep 經精靈路徑勾選生產批次 {0,2} → `half`、`no_outside_rows`、`training_rows` 是 900 列的前半、主要群組 `inside` 且有量；(c) tep [0,610) → `selection_mixed_products`、`selection_products=={"A":600,"B":10}`；(d) 驗收卡與第②關文字含「前後各半」與對應原因，(b) 含「勾選的正常批次越多」 | 沒有段外資料時若仍整段擬合，就完全沒有誤報驗收；混到別的產品時切換條件會由別的產品觸發；不說原因，使用者無法理解兩次建模為何不同 |
| T3e-4 | `test_workbench_ui.py::test_preview_and_build_share_one_fit_plan` | tep_tp 自動與 T3e-3(b)：`demo.fit_plan_preview` 與建模後 `acc["fit_plan"]` 的 `mode`／`reason_code`／`outside_decidable`／`inside_decidable_if_half` 相同；`fwer_preview` 的 `n_fit` 等於建模的 `n_fit` | 第②關預告和實際做法不同，提示就是誤導 |
| T3e-5 | `…::test_scorecard_states_mode_reason_and_cost` | 整段建模：卡片含「整段建模」「基準段外」「沒有「基準段前半和後半是否一致」的檢查」；tep_tp (0,3000) 含「若用前後各半，還會多基準段後半 24 段」與「無法分辨」；段內列含「不適用」；前後各半：含「前後各半」與原因；舊 schema 2 紀錄（沒有 `fit_plan`）照常顯示為前後各半、不拋 KeyError | 畫面要讓使用者知道這次用哪一種、為什麼、少了多少誤報證據；3a–3c 期間的紀錄不能因新欄位整頁失效 |
| T3e-6 | `test_acceptance.py::test_blocker_texts_follow_fit_mode` | 同一份計數，`fit_plan.mode` 為 full／half／缺少時：half 的 `drift_low` 補救含「前半訓練」；full＋`block_short` 含「1,438」、不含「狀態一致」；full＋已開 含「不一定較好」；整段的 `fpr_unmeasured` 不含「選更長」；`y_fpr_high` 文字對應；**blocker code 集合在各情況相同** | 補救必須是真的、做得到的；沒有證據的因果不能寫成原因；文字改了但判斷不能跟著變 |
| T3e-7 | `test_acceptance_outside.py::test_y_gate_survives_full_fit` | 自訂資料每列都有 Y，段外 Y 加偏差：整段擬合時 `y_fpr_group=="outside"`、`y_fpr_ok is False`、blocker 含 `y_fpr_high`；Y 正常時 `y_fpr_ok is True`；`y_health` 存在但每段 Y < 5 筆時，卡片含「品質（Y）側誤報：未量測」 | 3e 沒有段內，若 Y 仍只量段內，Y 關卡會無聲消失 |
| T3e-8 | `…::test_full_fit_detection_loss_is_caught_and_disclosed` | tep_tp (0,1000)：整段擬合 → `drift_low`（偏移 0/5），卡片有 `block_short` 代價提示，補救含「1,438」、不含「狀態一致」；tep_tp 自動：代價提示出現，偵測力行同時列單次 3/5 與持續 1/4 | 3e 在加強檢查不開時會讓模型變寬鬆；若有人以為 3e 一定較好而拿掉偵測力檢查或提示，這條要失敗 |
| T3e-9 | `…::test_full_fit_record_is_json_safe` | 整段擬合的 `_acceptance_dict`：`holdout_golden_fpr is None`、`n_golden_holdout==0`、`fit_plan`、`spc_ref_group`、`y_fpr_group` 都在；`json.dumps(acc, allow_nan=False)` 不拋 | 沒有段內時 NaN 進 registry，JSON 存檔會失敗或被讀成 0；新欄位要隨紀錄保存才能追溯 |
| T3e-10 | `…::test_fit_mode_is_private_and_single_source` | 舊路徑（不傳 policy）傳 `_fit_mode` → ValueError；值不是 `"auto"`／`"half"` → ValueError；`_fit_mode="half"` 的紀錄 `reason_code=="forced_half"` | 建模方式只能有一個來源，強制的也要留紀錄 |
| T3e-11 | `test_assets_demo.py::test_demo_datasets_follow_user_ruling`（併入 3c T6-13） | **用目前畫面走得到的路徑**經 `build_model_for_process`：tep 自動可以啟用；tep_tp 穩定優先不能（`fpr_high_outside`）；tep_tp「勾選生產批次 → campaign 0」可以啟用；tep_tp 自選連續區間 (0,3000) 可以啟用。3b 實作後另加 tep_tp 長度優先（附加情境，不取代前兩者） | 整條示範流程要符合裁決 (c)+(e)；3b 長度優先實際算出的區間若和推論不同，主線仍有測試守門 |
| T3e-12 | `…::test_full_fit_iid_timing_flip_is_disclosed` | monkeypatch 3b 的計時接縫，讓每段秒數＝c·n_fit²（確定性），policy 上限設在兩者之間：tep (0,600) `_fit_mode="half"` → `iid_fast`；預設（整段）→ `iid_slow`；驗收卡出現 `iid_slow` 版代價提示；`fwer_preview` 的判定也是 `iid_slow`（計時在整段模型上） | 3e 讓 iid 路徑的計算時間約變 4 倍，可能使加強檢查因上限而關閉；若預覽沿用前半模型的秒數或畫面不說明，使用者看不到這個代價 |

T3e-2、T3e-8、T3e-11 用 tep_tp，每條約 5–20 秒；涉及 `demo_app`／工作區的測試沿用 conftest 的暫存 `HEALTH_INDEX_DATA_DIR`／`MODELS_DIR`。tep 的重複列（§3.8）寫進 T3e-1／T3e-2 所在檔案的模組 docstring。

---

## 7. 運算成本（Rule 6）

| 項目 | 前後各半 | 3e | 說明 |
|---|---|---|---|
| tep 自動 [0,600)，加強檢查每段 | 0.36 秒（n_fit 300） | **1.36 秒**（n_fit 600；樣本 1.27／1.36／1.47） | iid 路徑；約隨 n_fit² 增加 |
| tep（每 campaign 400 筆）[0,800)，加強檢查每段 | 0.51–0.62 秒（n_fit 400） | **1.83 秒（無負載）／2.24 秒（有負載）** | 跨過 2 秒上限，判定隨負載翻轉（紅隊 check4／check7） |
| tep 自動，出現告警的時段 | 約 0.7 秒（推估） | **約 2.67 秒**（實測平均） | D1 只用正常時段試算（help 已寫「告警時段約 2 倍」） |
| tep 時間線（30 段） | 約 11–20 秒 | **約 40–80 秒** | 推估；**綠燈判準的手動走精靈時實測並寫進 devlog** |
| tep 首頁每條線刷新 | 1–3 段 | 約 1.4–8 秒 | `_current_window` 健康時只評 1 段，超標時補評 k 段 |
| 驗收（實驗含兩種加強檢查設定，單一設定約一半） | tep 14.3 秒；tep_tp [0,3000) 11.6 秒；synthetic 4.8 秒 | tep **39.5 秒**；tep_tp [0,3000) **6.5 秒**；synthetic 9.0 秒 | tep_tp 長基準反而較快（少評段內 25 段） |
| 第②關 `fit_plan_preview` | — | 約 0.1–0.2 秒（兩次分段，不擬合） | — |
| 模型檔大小 | — | 訓練筆數加倍，加強檢查開時約再 1.8 倍 | **NOT VERIFIED** |

- tep 3e 的 1.36 秒只比上限少 0.64 秒；較慢或負載高的電腦會翻成「不開」。tep 在 3e 下關掉加強檢查時偏移仍 5/5、段外 0/4，結果不變；翻轉時畫面會說明（§4.2 `iid_slow`）。
- 這是 D1 規則本身的成本決策；3e 不另設成本規則。是否接受 tep 時間線變慢、要不要做快取，交使用者（§10 Q-3e-3）。

---

## 8. 風險

1. **失去段內一致性檢查**：整段擬合後，基準段本身的問題只有偵測力檢查看得出來。3e 只在有真值時啟動，偵測力一定被量測或被標為未驗證（兩者都擋）。畫面明講代價（§4.2）。
2. **誤報證據可能比前後各半少**：整段建模只用段外（例 tep_tp [0,3000) 4 段，前後各半另有後半 24 段）。門檻 2 段保證關卡至少擋得下；段數仍少時畫面並列兩種做法的段數，並寫「無法分辨 2% 與 20%」。
3. **Clopper–Pearson 的獨立假設在 3e 下影響更大**：持續口徑與自相關讓有效樣本數更小，上限偏低、下限偏高；3e 的誤報證據只剩段外，而段外多是同一段連續資料（§4.2 醒目框加註）。
4. **偵測力定義偏寬**：單次窗 > 0.5 就算通過；tep_tp 自動在 3e 下單次 3/5、持續 1/4。既有定義（Rule 3），只並列持續口徑與代價提示；改定義列 backlog。
5. **(c) 的寬鬆**：tep_tp [0,2000) 在 3e 下以段外 16%（上限 35.9%）通過；靠醒目上限與最少時段數設定把關。
6. **單一實現與不單調**：多數數字來自固定 seed 的一次實現；tep 與 tep_tp [0,3000) 已補驗多 seed。結果隨選段長度不單調，反覆換選段的選擇偏誤在 3e 下更重要（A10 揭露改成一般字級）。
7. **iid 計時翻轉**：整段擬合讓計算時間約變 4 倍，tep 類資料的加強檢查判定會隨電腦與負載在開／關之間翻轉（已實測）；判定凍結在模型，驗收與上線一致，畫面說明。翻成關而漏報 **NOT VERIFIED**（偏移強度 0.1、0.3 下未發生）。
8. **自相關判定翻轉**：n 加倍讓 z/√n 變小，弱自相關的實際資料可能由 iid 翻成 block 路徑再因 m < 8 不開（**NOT VERIFIED**）；若發生，畫面會出現 `block_short` 代價提示。
9. **block_len 很大時 m 的意義被稀釋**（§3.4）：[1000,2500) 等選段的「可啟用」穩健性未驗證；不平穩揭露列 P1。
10. **tep 重複列**讓兩種做法的 tep 驗收都略偏樂觀，3e 約加倍（§3.8）。
11. **Y 模型多了卻沒有驗收**：示範資料每段 Y 約 3 筆，Y 誤報兩種做法下都量不到；3e 讓更多模型帶 `y_health` 上線（不影響燈號）。畫面明講「未量測」。
12. **同一份資料、不同選段，建模方式可能不同**（例如勾選所有正常批次時退回前後各半，訓練資料比只勾一段還少）：第②關預告，版本紀錄記下 `fit_plan`。
13. **3a 規則被 3e 改動**（主要群組、1/1 比較）：示範資料既有情境結果不變，邊緣情況改變；已存紀錄不重算。
14. **3e 必須在 3c 之後合併**（§1）。

---

## 9. 不做的事

- 不做混合條件（§2.6）；不讓使用者在畫面上選建模方式。
- 不做段外保護帶（§2.7）。
- 不把門檻開成設定；不拿最少時段數設定當切換條件。
- 不在建模時比對評分前後的段數、不因此拋錯（§2.3）。
- 不改偵測力定義、不改 `split_golden_indices`、不改舊路徑與 `acceptance_summary`、不改 benchmark。
- 不在一次建模中擬合兩次。
- 不處理 tep 合成資料的重複列（只揭露）。
- 不改 M2 候選與資料管理。
- 不做時間線／首頁的計算快取（P1；§10 Q-3e-3）；不做 block_len 不平穩揭露（P1）。
- 不在選段混到其他產品時自動排除那些列（會是一條新的判斷規則；改用前後各半並揭露）。

---

## 10. 待使用者決定（實作 3e 前）

- **Q-3e-1：要不要加「整段擬合後加強檢查仍不開 → 退回前後各半」？**
  - **【建議】不加**：實驗與紅隊掃描中，3e 下加強檢查沒開的 tep_tp 選段 3/3 都被擋，加了只改變擋下原因；在從未用過的遠端正常資料上，3e 的誤報也較少（自動 0/29 對 5/29、[0,1000) 0/29 對 7/29）；加了以後第②關無法預告、要擬合兩次。
  - 替代：加。好處是這類資料保留前後半一致檢查與較高偵測力；代價是誤報回到較高水準，第②關只能寫「建模後才知道」。
- **Q-3e-2：整段擬合時，品質（Y）側誤報改量基準段外？**
  - **【建議】是**：否則 3e 下 Y 關卡無聲消失；前後各半維持量段內；兩種做法都在量不到時寫「未量測」。
  - 替代：不量，只寫「整段建模時品質（Y）側誤報未驗收」。
- **Q-3e-3：tep 在 3e 下加強檢查每段約 1.4 秒（告警時段約 2.7 秒），時間線約 40–80 秒，而且在較慢或忙碌的電腦上會因超過 2 秒上限而不開，接受嗎？**
  - **【建議】接受**，並把「時間線／首頁計算快取」列 P1；不開時畫面會說明，tep 關掉加強檢查時結果不變。
  - 替代：把 D1 的試算改成用告警時段的估計時間（約 2 倍）比上限，這會改 D1 規則本身，需另行裁決。

---

## 11. 實作批次與檔案

3e 為第三步最後一批，前置條件：3a、3b、3d、3c 都已綠燈 commit，§10 三題已裁決，§2.2 的折衷已由獨立紅隊再看過。

| 檔案 | 改動 |
|---|---|
| `src/health_index/deploy/activation.py` | 新增 `MIN_BLOCKABLE_WINDOWS`、`choose_primary`；`fpr_exceeds` 加 1e-9 容差；文字依 `fit_plan.mode`、主要群組、`fwer_rule` 改寫（`_unmeasured_text`、`fpr_unmeasured` 補救、`drift_low` 補救、`y_fpr_high`；缺少 `fit_plan`＝half） |
| `src/health_index/deploy/acceptance.py` | 新增 `decidable_windows`（與 `_group_stats` 共用累計 helper）、`plan_fit`、`FIT_PLAN_VERSION`；`acceptance_from_dataset` 依 plan 決定 `fit_idx`、加私有 `_fit_mode`、docstring 寫 §1.1 例外；`_acceptance_from_frame_v2` 收 `plan`（full 時段內不適用、Y 改段外、`selection_contamination.products`）；`_acceptance_report_v2` 用 `choose_primary`、SPC 對照依建模方式；`AcceptanceReport.fit_plan`／`spc_ref_group`／`y_fpr_group`、`schema2_fields` 帶出 |
| `src/health_index/deploy/demo.py` | 新增 `fit_plan_preview`；3b 的 `fwer_preview` 改用 `plan_fit` 並在同一種擬合上計時；`_acceptance_dict` 確認 JSON 安全 |
| `src/health_index/deploy/fwer_rule.py` | 不改邏輯；確認計時集中在單一函式（測試接縫）；`forecast` 的 `half` 由呼叫端依 plan 傳入 |
| `frontend/workbench.py` | `acceptance_card` 加「建模方式」區塊、證據段數比較、段內不適用、代價提示（`block_short`／`iid_slow`）、Y 未量測、SPC 基準、A10 一般字級、多產品揭露；`acceptance_brief` 加建模方式；`fwer_note` 長度文字依建模方式 |
| `frontend/demo_app.py` | `_golden_preview` 加建模方式一行（`fit_plan_preview`），長度提示用 `forecast(half=…)` |
| `tests/…` | §5.2 的期望修改、§6 的 T3e-1～T3e-12 |
| 文件 | `docs/devlog`：3e 實驗結論、門檻 2 段的理由、主要群組規則變更（Rule 7）、真值決定訓練列數的例外、SPC 基準擇訓練列的理由、tep 重複列、時間鄰近與遠端資料證據、保護帶證據、Y 側決定、§11.3 與 §3.1 該句待修正、偵測力定義／快取／block_len 揭露列 backlog；精靈驗收說明所在的設計文件（grep「前後各半」「holdout_frac」定位）補「整段建模／退回前後各半」規則 |

綠燈判準：T3e-1～T3e-12 綠；§5.2 改過的測試綠；`pytest tests/` 全綠；mypy 不新增錯誤；手動走一次精靈（tep 自動、tep 勾選批次 {0,2}、tep_tp 穩定優先、tep_tp 勾選 campaign 0），把畫面上的建模方式、原因、能否啟用，以及 tep 時間線的實測秒數寫進 devlog。

---

## 附錄：試算重現

- 3e 實驗（實驗者）：`scratchpad\p0\step3e\exp\exp3e.py <dataset>` → `res_<dataset>.jsonl`；`table.py` → `table.json`；`overlap.py`、`dup.py`、`dup2.py`、`diag.py`。
- 原設計補充：`step3e\designer\guard.py` → `guard_out.jsonl`（§2.7）。
- 本定稿補充：`step3e\designer_final\plan_only.py` → `plan_only.jsonl`（§2.4，只看標記與分段、不擬合；`HEALTH_INDEX_DATA_DIR`／`MODELS_DIR` 指向該目錄並 assert）；`rows.py`（tep／tep_tp 的產品與偏移區段配置）。
- 紅隊：`step3e\redteam_stat\`（check1 E_out 與上下限核對、check2 多 seed、check3 tep seed、check4／check7 iid 計時翻轉、check5 只看標記的切換試算、check6 遠端資料）；`step3e\rt_fit\sweep.py` → `sweep.jsonl`（3e 下 tep_tp 10 個選段）。
- 實驗的關卡 (c)／(a) 是自行依第三步 §3.4 重寫的，**NOT VERIFIED** 於正式程式；實作後由 T3e 測試重算。

---

## 紅隊意見處理表

### 統計正確性紅隊

| # | 意見 | 處理 | 說明 |
|---|---|---|---|
| M1 | 門檻 E_out ≥ 1 時 (c) 擋不下（1/1 下限＝0.05 浮點相等），前後各半還有段內可擋的證據 | **接受** | 門檻改為 `MIN_BLOCKABLE_WINDOWS = 2`（§0.2、§2.1）；`fpr_exceeds` 明訂 1e-9 容差；`fit_plan.inside_decidable_if_half` 與證據段數揭露（§4.2）；T3e-1b。另與紅隊二 M1 合併處理（§2.2，見下） |
| M2 | iid 路徑 n_fit 加倍使加強檢查隨負載翻成關，設計沒揭露 | **接受** | §0.5、§3.4、§7、§8-7/8 加 iid 與自相關翻轉；代價提示條件改為 `block_short` 或 `iid_slow`，`iid_slow` 專屬文字（§4.2）；`fwer_preview` 在同一種擬合上計時（§3.4）；T3e-12 用確定性計時接縫（不用真實計時，避免測試隨負載不穩） |
| M3 | 一致性自檢沒排除 100 段上限，長歷史資料會拋錯 | **接受（改為刪除自檢）** | 自檢刪除（§2.3、§3.1），採紅隊二的簡化方向；評分前後段數的關係明文寫出；T3e-1 加前提；T3e-1d 測上限時不拋錯、`outside_decidable > eligible` |
| S1 | 選段混到其他產品，切換由別的產品觸發 | **接受（擇退回前後各半）** | `selection_mixed_products`（§2.1-3）；不採「排除 thin 產品」：驗收的段外群組適用產品取自訓練列，只在預估時排除會讓預估和評分不一致；自動排除又是新的判斷規則。T3e-3(c) |
| S2 | 時間鄰近要揭露；遠端資料證據 | **接受** | §2.7、§3.8、§0.4；devlog 與 T3e-2 docstring |
| S3 | 引用多 seed 穩健性，取代「只有單一實現」 | **接受** | §0.4、§2.5、§8-6；tep_tp 正常資料只有一份實現仍寫明 |
| S4 | block_len 數值只用於 > 1；接近 n//4 可當不平穩訊號 | **接受** | §3.4 更正；P1 列入 §9；與紅隊二 S5 合併 |
| S5 | 第②關並列 E_out 與 E_in_half；< 16 段加「無法分辨 2% 與 20%」 | **接受** | §4.1、§4.2；T3e-5 |
| S6 | Clopper–Pearson 獨立假設在 3e 下影響更大 | **接受** | §4.2 醒目框加註、§8-3 |
| S7 | tep 重複列算術合理，只揭露 | **接受（無改動）** | §3.8 引用核算 |
| S8 | 不採混合條件，補遠端資料證據 | **接受** | §2.6、§10 Q-3e-1 |

### 裁決契合度與簡單性紅隊

| # | 意見 | 處理 | 說明 |
|---|---|---|---|
| M1 | 切換條件要和 3a 的主要群組規則用同一個 predicate | **接受目標，改用不同的單一 predicate**（Rule 7） | 與統計紅隊 M1 衝突：紅隊二建議「段外有一段連續 ≥ W 就整段」，會讓 E_out＝1 時關卡擋不下、E_out＝0 時得到 `fpr_unmeasured`。擇「門檻 2 段」並讓**主要群組規則也用同一個門檻**（`choose_primary`，§2.2、§0.3），同時滿足單一真相與保留擋得下的證據；代價是改了 3a 的主要群組規則（示範資料既有情境不變）。拿掉 RuntimeError 自檢（採納）；`decidable_windows` 保留（門檻是段數，不是「有沒有一段」）。T3e-1c 驗兩種計法 |
| M2 | 整段建模的 `drift_low` 補救寫了沒證據、方向相反的因果 | **接受** | §4.3 依 `fwer_rule` 只寫事實；`block_short` 時寫 1,438 與「不保證」；刪除「狀態一致」；§3.7 寫明對第三步 §6.3 的處理（Rule 7）；§4.2 代價提示也改成只寫觀察；T3e-6、T3e-8 |
| M3 | SPC 盲對照在整段建模下無聲消失 | **接受（擇訓練列）** | §3.5，理由寫明；`spc_ref_group`；T3e-2、T3e-9 |
| S1 | Rule 7：真值決定訓練列數要寫明例外 | **接受** | §1.1 |
| S2 | 「勾選生產批次」全勾是常見路徑；T3e-3 用 tep {0,2}；第②關預告 | **接受** | §2.4、§4.1、T3e-3(b) |
| S3 | 整段建模時 `other_product_rows` 永遠是 0 | **接受** | 多產品改走前後各半（§2.1-3）；`selection_products` 兩種做法都記錄並揭露（§3.2、§4.2） |
| S4 | 主要群組是段外時 `fpr_unmeasured` 的補救「選更長」是錯的 | **接受** | 依 §2.2，主要群組是段外而分母 0 只會在整段建模出現；改用段外版文字（§4.3），含「改用單次計法可以量到 S 段」的條件句 |
| S5 | block_len 349–411 時 m 意義被稀釋；[1000,2500) 標 NOT VERIFIED | **接受** | §3.4、§2.5、§8-9 |
| S6 | 結果對長度不單調；A10 揭露在整段建模醒目 | **接受** | §0.4、§4.2（A10 改一般字級）、§4.3 補救寫「不一定較好」 |
| S7 | T3e-11 鎖定目前畫面走得到的路徑 | **接受** | T3e-11 用勾選 campaign 0 與自選 (0,3000)，長度優先只當附加 |
| S8 | `fit_mode` 改私有 | **接受** | `_fit_mode`（§2.1、T3e-10） |
| S9 | 不採混合條件，補「加強檢查沒開的 3/3 都被擋」 | **接受** | §2.6、§10 Q-3e-1 |
| S10 | Q-3e-2、Q-3e-3 同意；時間線秒數要實測 | **接受** | §7、§11 綠燈判準加實測 |
