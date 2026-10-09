# 停機門檻：每條線可以分開設定（P1，使用者裁決 2026-10-08）— 定稿

設計者：stopgap/designer（唯讀；repo 分支 fix/p0-2026-10 @ 3470448，未改 repo）
原設計：`scratchpad\p1\stopgap\design.md`；本檔＝依兩視角紅隊（一致性與資料正確性／現場操作與簡單性）修訂後的完整版本，處理表在檔尾（§10）。
試算：`scratchpad\p1\stopgap\designer\trial.py`（試算表）；紅隊 `redteam_ops\gaps.py` 獨立重算相符、`redteam_ops\wiz_conflict.py` 實測精靈衝突行為、`rt_consistency\check.py` 實測新舊版讀檔行為。三支腳本都把 HEALTH_INDEX_DATA_DIR／MODELS_DIR 指向自己的暫存目錄並 assert，沒有 import demo_app、沒有建立工作區。

修訂重點（相對原設計）：
1. `diff()` 改用**快照自己記的線**取目前值（修掉精靈建模卡會出現的假「設定差異」）。
2. 「呼叫時不給門檻 → 默默用 30 分鐘」這條後門改用 **AST 掃描測試**封住（原 regex 掃描誤抓又漏抓）。
3. **精靈遇到「門檻不大於取樣間隔」要講對原因，而且不先建出空產線**（原設計說「預告會顯示衝突訊息」是錯的，紅隊實測推翻）。
4. **從「無法評分」畫面一鍵到「這條線」的設定表單**（預選這條線、顯示目前值與建議值）。
5. M4／P1-1 排程（使用者已裁決「現在就做」）的接線規則寫成**有約束力的介面規定**。

---

## 0. 白話摘要

- 現在：「停機門檻」整個系統只有一個值（預設 30 分鐘）。每小時一筆的產線在 30 分鐘門檻下，**每一筆都會被當成停機**，整條線評不了分；要修就得改全系統的值，其他產線也跟著變。
- 改成：**保留全系統預設值；每條線可以另外設定自己的值；沒有另外設定的線用全系統預設。** 修改一樣要填姓名和理由、留修改紀錄、擋兩人同時修改、檔案壞掉時明講（不偷偷改用預設值）。
- 一條線的身分＝**製程代號＋建立時間**（P0-2／P0-4 修好的那一套，資料管理「套用」也用這一套）。刪掉再建一條同名的線，**不會**沿用舊線的設定。
- 所有「評某一條線」的地方（首頁、產線明細、異常證據、CSV 匯出、離線回播、資料管理、候選建議與比較、建模精靈預告與驗收、之後的排程與正式待辦）都經過**同一個解析函式**取值；畫面和 CSV 寫明「停機門檻 X 分鐘（本線設定／全系統預設）」。
- 「門檻不大於取樣間隔、無法評分」時：指名是**哪一條線**、旁邊有一顆按鈕「設定這條線的停機門檻」，按下去直接到那條線的設定表單；附建議值（取樣間隔的 4 倍，例如每小時一筆 → 240 分鐘），**只建議、不自動套用**。
- 精靈遇到這種資料時**在建立產線之前就停下**，講對原因（不是「段外太短」），也不會留下一條空產線。
- 已保存的報告、驗收紀錄都不變（封存）。

### 試算結果（目前 repo 的 `segment_starts`／`stop_gap_conflict`；紅隊 gaps.py 重算相符）

每小時一筆、48 筆；第 20 列前缺 1 筆（中斷 120 分鐘），第 35 列前缺 2 筆（中斷 180 分鐘）：

| 門檻（分鐘） | 是否「不大於取樣間隔」 | 停機（切段）處 | 短缺口（不切段、只計數） |
|---|---|---|---|
| 30 | 是（取樣 3600 秒） | 47（每一筆都切） | 0 |
| 60 | 是（相等也算） | 47 | 0 |
| 61／90／120 | 否 | 2（第 20、35 列） | 0 |
| 180 | 否 | 1（第 35 列） | 1 |
| **240（建議值＝4×取樣間隔）** | 否 | **0** | 2 |

注意 61 分鐘「不算衝突」，但只缺 1 筆就切段（連續告警計數會一直歸零、畫面沒有提示）——這是說明文字要寫「建議至少取樣間隔的 4 倍」的理由（§4.1）。

每 3 分鐘一筆、中間缺 60 分鐘：門檻 30 → 切 1 段；門檻 120 → 不切、計 1 個短缺口；門檻 60 → 切（相等也算停機）；61 → 不切。這是測試要用的「可觀察差異」（§7）。

內建資料集的取樣間隔（中位數）：tep／tep_tp／tep_fleet／synthetic 1 分鐘；steel 15 分鐘；ccpp、ccpp_covert、uci_gas_drift 60 分鐘（30 分鐘門檻下全部衝突）。建模精靈與「新增製程」的資料源下拉目前只列 `tep_tp`、`tep`（`demo.available_datasets`），所以**目前**精靈建新線時，只有全系統門檻被調到 ≤ 1 分鐘才會衝突。**但 P1-7（用自家檔案／API 資料走精靈建模）已裁決要做，每小時一筆的新線之後會直接從精靈進來**——§3.4、§8 的移交事項就是為此寫的。

**已實測的現況缺陷（紅隊 wiz_conflict.py）**：`tep_tp`（每 1 分鐘一筆）配門檻 1 分鐘時，`demo.fit_plan_preview` 不報衝突，只回 `mode='half'`、`reason_code='outside_too_short'`、`outside_decidable=0`（門檻 30 分鐘時是 `full`／`outside_available`／39）。`stop_gap_conflict` 目前只在 `score_timeline`、`_score_current`、候選 `suggest`、`data_workspace.score_snapshot` 檢查；`plan_fit`、`_plan_rows`、`_acceptance_from_frame_v2` 與精靈 `_fit_plan_hint`／`_fwer_try`／`_build` 都沒有。也就是精靈會把真正原因誤說成「段外太短」。本設計 §3.4 補上這一關。

---

## 1. 「一條線」的身分

### 1.1 身分＝registry 製程的 `id`（pid）＋`created_at`

- 與 `replay_workspace._same()` 完全相同的比對規則（P0-2）：`a.id == b.id and a.created_at == b.created_at`；`namespace`（登錄檔路徑）**不參與**比對（搬資料夾、換電腦都不會讓設定失效）。
- 新增輔助函式（policy.py，純函式）：
  ```python
  def line_ref(process: dict | None) -> dict | None:
      """registry 製程紀錄或 process_identity → {'id', 'created_at', 'display_name'}；None → None。
      created_at 缺少（很舊的登錄紀錄、單元測試的最小登錄）時保留 None：這種線不能分開設定，一律用全系統預設。"""

  def same_line(a: dict | None, b: dict | None) -> bool:
      """兩個 line_ref 是否同一條線：id 與 created_at 都相同且 created_at 非空（與 replay_workspace._same 同一規則）。"""
  ```
- **呼叫端一律從完整 registry 紀錄組身分**：手上只有 pid（或精靈的 `wiz-created` 這種只存 `{process_id, dataset, display_name}` 的 dict）時，必須先 `AssetStore.get_process(pid)`（精靈可用既有的 `_created_process(created)`，它回傳完整紀錄）再 `line_ref(...)`。**不得**用不含 `created_at` 的 dict 直接組身分（否則 created_at=None，會無聲變成全系統值）。

### 1.2 刪除、重建、還原

| 情況 | 結果 | 理由 |
|---|---|---|
| 軟刪除（`soft_delete_process`） | 設定**保留**在 policy.json，但沒有任何評分路徑會用到（已刪除的線不評分） | 還原時要能恢復；刪除產線不寫 policy.json（Rule 3：不把兩份檔的寫入綁在一起） |
| 還原（`restore_process`） | 代號與建立時間不變 → **自動恢復使用**原本的設定 | 同一條線 |
| 刪除後用**同名**再建 | 軟刪除的線仍在 registry，P0-4 的去重讓新線拿到不同代號（例如 `ccpp-2`）→ 查不到設定 → 用全系統預設 | 不繼承 |
| 登錄被換掉／重建 | `storage.reserved_ids` 另外避開 policy.json `lines` 裡出現過的代號（§2.6）→ 新線拿不到帶殘留設定的代號 | 第一道防線 |
| 代號剛好相同但建立時間不同（工具另外建線、繞過 reserved） | 建立時間不符 → **不採用**，用全系統預設；舊紀錄列為「沒有產線在使用的設定」 | 第二道防線（與 replay 的 `_same` 一樣） |
| 為某線設定時，同代號下有一筆建立時間不符的殘留紀錄 | 新設定**取代**殘留紀錄；修改紀錄寫明「取代了已不存在的舊線（建立於 …）的設定 X 分鐘」 | 每個代號只留一筆，結構簡單；有第一道防線後幾乎不會發生 |

**殘留設定的處理**：不自動清除（自動清會在「讀取」時寫檔，也會讓還原後的線失去設定）。在「各產線的停機門檻」下方列「沒有產線在使用的設定」，**一個清單**，每筆一欄白話原因（「已刪除，還原後會恢復」／「登錄已無此線或已重建，新線不會沿用」）。每筆可按「清除」，要填姓名與理由、留修改紀錄。

### 1.3 資料管理「套用」的線和精靈建立的線是同一套身分

兩者都是 registry 的同一筆 `processes` 紀錄：
- 精靈：`AssetStore.create_process` 寫入 `id`、`created_at`。
- 資料管理「套用」（`ReplayWorkspace.commit_change`）：身分＝`_process(registry, pid)` 回傳的 `{namespace, id, created_at}`，比對用 `_same()`（只看 id＋created_at）。
- 資料管理評分（`DataWorkspace.evaluate`）的模型 entry 帶 `process_identity`（`read_model_catalog` 由 registry 產生；可能是 `created_at=None` → 依 §3.4 用全系統預設並明講）。

---

## 2. 存放

### 2.1 選 policy.json（不放 registry）

| | policy.json（採用） | registry（不採用） |
|---|---|---|
| 稽核／版本／原子寫入／損壞 fail loud | 已有（`update`），直接沿用（Rule 11） | AssetStore 的稽核是模型生命週期用的，沒有 expected_version |
| 使用者裁決 | 「人員可修改的判斷規則集中在一個設定檔」（2026-10-06）| 會把判斷規則拆成兩處 |
| 寫入關卡 | 無 | 走 `storage.require_writable`，資料不見時連設定都不能改 |
| 跨檔參照 | policy.json 在 DATA_DIR、registry 在 MODELS_DIR → 用 id＋created_at 比對（與 replay_heads 在 DATA_DIR 參照 registry 的做法相同，已有先例 P0-2） | 無 |

### 2.2 資料結構（policy.json 新增頂層 `lines`）

```json
{
  "schema_version": 2,
  "version": 7,
  "values": { "stop_gap_minutes": {"value": 30, "updated_by": "…", "updated_at": "…", "reason": "…"} },
  "lines": {
    "ccpp-line": {
      "created_at": "2026-10-08T09:00:00+08:00",
      "display_name": "CCPP 電廠",
      "values": {
        "stop_gap_minutes": {"value": 240, "updated_by": "王小明",
                             "updated_at": "2026-10-08T10:12:00+08:00",
                             "reason": "每小時一筆；依 9/30 停機紀錄，短於 4 小時的中斷都是掉筆"}
      }
    }
  },
  "audit": [ … ]
}
```

- 鍵＝製程代號；每條線一筆，裡面的 `values` 與頂層 `values` 同一個形狀（Rule 11）。
- `display_name` 只用來在殘留清單顯示，**不參與比對**。
- 可分線設定的規則用常數限定：`LINE_KEYS = ('stop_gap_minutes',)`。其他規則（加強檢查、驗收最少時段數、誤報計法）**不開放**分線（Rule 2，沒有裁決）。

### 2.3 讀取驗證（`_load`，損壞 fail loud）

在現有檢查之外加上：
- `schema_version` 接受 1 或 2；其他值 → `PolicyUnreadable`（「格式或版本不符」）。
- **`schema_version == 1` 卻有 `lines` 鍵 → `PolicyUnreadable`**（「設定檔版本 1 不應含各產線設定，可能是手動修改或合併造成；新舊程式會用不同的值，請從備份還原或交工程師處理」）。理由：紅隊實測舊程式（3470448）讀「v1＋lines」會照常讀並無聲忽略 `lines`，新程式若也照讀，兩版會對同一檔用不同的值。
- `lines` 若存在必須是 dict；每筆必須是 dict、`created_at` 是非空字串、`values` 是 dict；`values` 的鍵只能是 `LINE_KEYS`（其他鍵 → 損壞，不默默忽略）；每個值要通過 `_number(SETTINGS[key], …)`（0、負數、超過 10080、字串 → 損壞）。
- 損壞時訊息沿用 `_unreadable`，細節寫「產線 ccpp-line 的停機門檻：需介於 1–10080 分鐘」這類可定位的文字；所有評分照現在的做法暫停，不改用預設值，也不允許儲存。

### 2.4 向後相容與 schema_version

- **舊檔（v1、沒有 `lines`）**：新程式照常讀，所有線都用全系統預設（行為與現在完全相同）。
- **只改全系統值時**：版本號維持原值——v1 檔仍是 v1、**不新增 `lines` 鍵**；v2 檔仍寫 v2（`lines` 原樣保留）。
- **第一次寫入任何分線設定（或清除）後**：`schema_version` 寫成 **2**，之後一直是 2（判斷式：`new_doc` 有 `lines` 鍵就寫 2；清到空時保留 `"lines": {}`，仍是 2）。
- **舊程式（≤ 3470448）讀到 v2 檔**：`_load` 的 `schema_version != 1` 會拋 `PolicyUnreadable` → 所有評分暫停並顯示「判斷規則設定檔無法讀取（格式或版本不符）」（紅隊 rt_consistency 已實測成立）。**這是刻意的**：舊程式不懂分線設定，如果讓它照讀，會把每小時一筆的線改用 30 分鐘、把設了 120 分鐘的線改切 30 分鐘的缺口，**無聲**地改了判斷規則；寧可明講停下（Rule 12）。
  - 不升版、讓舊程式忽略 `lines` 的做法不採用，理由同上。舊程式顯示的處理建議是「從備份還原」，對「降版」情境不完全貼切；目前不推送、不支援降版，列為已知限制（§8）與待確認（§9 Q1）。
- 舊的修改紀錄（沒有 `line` 欄）都是全系統的修改；新程式照舊顯示。

### 2.5 修改紀錄（audit）格式

分線修改附加一筆（與全系統修改共用同一個 `audit` 清單與同一個 `version` 計數）：

```json
{"version": 7, "key": "stop_gap_minutes",
 "line": {"id": "ccpp-line", "created_at": "2026-10-08T09:00:00+08:00", "display_name": "CCPP 電廠"},
 "old": null, "new": 240, "by": "王小明", "at": "2026-10-08T10:12:00+08:00", "reason": "…"}
```

- `old`／`new` 為 `null` ＝「用全系統預設」（設定前／改回預設後）。
- 取代殘留紀錄時加 `"replaced_stale": {"created_at": "<舊線建立時間>", "value": 120}`。
- 清除殘留：`line` 為殘留紀錄的身分，`old`＝原值、`new`＝null。

### 2.6 修改函式

```python
def update_line(data_dir, key, line, new_value, *, by, reason, expected_version: int, at=None) -> dict:
    """修改一條線的規則（key 必須在 LINE_KEYS）。line＝{'id','created_at','display_name'}。
    new_value=None＝「改回用全系統預設」（刪除這條線的設定）。必填姓名與理由；expected_version **必填**（int，
    不接受 None：分線設定只從畫面改，畫面一定有載入時的版本號）；不符就拒絕；損壞不覆寫；原子寫入；附加稽核；
    寫入時 schema_version=2。回傳修改後的 read。"""
```

- `line['created_at']` 缺少或空字串 → `ValueError('這條線的登錄紀錄缺少建立時間，無法分開設定；目前用全系統預設。')`。
- 新值與目前相同 → 拒絕（「新值與目前相同」；目前沒設、又按「改回預設」→「這條線本來就用全系統預設，未修改」）。
- `update`（全系統）與 `update_line` 共用同一個 `version`：畫面上任何一處被別人改過，另一處的儲存都會被擋（「判斷規則已被其他人修改，請重新整理後再確認一次」）。
- **畫面的所有儲存（全系統、分線、改回、清除）一律帶 `policy-version`**（既有 `update` 的 `expected_version=None` 只保留給工具與舊單元測試，畫面不得傳 None；T23 驗證）。
- **線的存在檢查不放在 policy.py**（policy 不讀 registry）。由 deploy 層包一層：
  ```python
  # demo.py
  def set_line_policy(registry_path, data_dir, pid, key, value, *, by, reason, expected_version: int) -> dict:
      """畫面儲存某條線的設定：registry 查得到、未刪除、有建立時間才寫（AssetStore.get_process → line_ref）；
      登錄讀不到 → RegistryUnreadable 原樣拋出（不猜）。value=None＝改回全系統預設。"""
  ```
  清除殘留紀錄直接呼叫 `policy.update_line(..., line=<殘留紀錄自己的身分>, new_value=None, expected_version=…)`（不要求線存在）。
- **`storage.reserved_ids` 加入 policy.json `lines` 的代號**（讀 `policy.read(ctx.data_dir)`；讀不到 → 照現有做法拋錯，新增產線失敗並說明）。這樣新線不會拿到帶殘留設定的代號；同一個 DATA_DIR 輪流搭配兩份 registry 時也不會互相覆蓋設定。代價：設定檔損壞時也不能「只登記製程」——這與「設定檔損壞時精靈建模被擋」一致（fail loud）。

---

## 3. 解析規則

### 3.1 唯一的解析函式

```python
# policy.py
def effective(state: dict, key: str, line: dict | None) -> dict:
    """state＝read() 的結果。回傳 {value, source, line, updated_by, updated_at, reason}；
    source＝'line'（本線設定）或 'global'（全系統預設）。
    只有 same_line(line, lines[id] 的身分) 時才用本線設定；其他（line=None、缺建立時間、
    建立時間不符的殘留、該線沒設）一律 'global'。"""

def resolve(data_dir, key: str, line: dict | None) -> dict:
    """effective(read(data_dir), key, line)；data_dir 為 None（沒有工作區）→ 預設值、source='global'。
    損壞拋 PolicyUnreadable。"""
```

**防漏網的結構性保護**（「不得有一處還在讀全系統值」）：
1. `policy.value(data_dir, key)` 遇到 `LINE_KEYS` 裡的鍵直接 `ValueError('停機門檻每條線可分開設定，請用 policy.resolve(data_dir, key, line) 指明是哪一條線')`。
2. `policy.snapshot(data_dir, *, at=None, line=<必填>)`：`data_dir` 不是 None 時必須明確給 `line`（可以是 None，表示「沒有線」）。沒給 → `TypeError`。
3. `policy.diff(snapshot, current_state, *, line=<必填>)`：沒給 → `TypeError`（§5.2）。
4. `DataWorkspace.stop_gap_minutes()`（無參數）**移除**，改為 `stop_gap_for(line) -> dict`（＝`policy.resolve(self.root, 'stop_gap_minutes', line)`）。
5. **AST 掃描測試（T9）封住「傳 None／不傳 → 默默用預設 30 分鐘」的後門**：`score_timeline`、`_score_current`、`score_snapshot`、`ingest_incidents`、`_timeline_scope`、`_timeline_segments`、`_current_window` 在 `src/`、`frontend/`（`tools/`、`tests/` 除外）中的每個呼叫，都必須明確傳入停機門檻（關鍵字 `stop_gap_minutes`，或位置參數落在該參數位置），且不得是字面 `None`；`SETTINGS['stop_gap_minutes']`／`SETTINGS["stop_gap_minutes"]` 只准出現在 `policy.py`、`demo.default_stop_gap_minutes`、`acceptance._stop_gap`（讀舊快照缺鍵時的歷史預設）。
   - 選 AST 掃描、不選「把這些函式的 `stop_gap_minutes` 改成必填」：改必填要動約 60 處測試呼叫（`test_demo.py` 21 處、`test_data_workspace*.py` 13 處等），且 `tools/verify_workspace_load.py` 也要改；AST 掃描只約束正式程式碼、同樣涵蓋日後 M4 新寫的呼叫，改動面小（Rule 3）。與 ops 紅隊「掃描可以拿掉」的意見衝突，擇此：三道結構保護擋不到「不傳門檻」這條路，而它正是正式待辦最可能出錯的地方。
- `demo.default_stop_gap_minutes()` 保留（只用在 `data_dir is None` 的舊單元測試路徑與上述函式的 None 後備，回傳 SETTINGS 預設值，不讀檔）。

### 3.2 快照（建模當下的設定，隨驗收紀錄保存）

`snapshot(..., line=…)` 回傳：

```python
dict(version, taken_at,
     values={...},                       # stop_gap_minutes 是「這條線實際用的值」
     changes={...},                      # stop_gap_minutes：source=line 時記本線設定的修改人／時間／理由；global 時記全系統的（若改過）
     line={'id','created_at','display_name'} | None,   # 新增：這份快照是為哪條線取的
     sources={'stop_gap_minutes': 'line' | 'global'})  # 新增
```

- `acceptance._stop_gap(policy)` 不用改（讀 `values`，已是實際值）。
- 舊快照沒有 `sources`／`line`：畫面寫「全系統設定（當時還沒有分線設定）」——這是事實，3470448 以前只有全系統值。
- `build_model_for_process` 加一道檢查：快照的 `line` 有值時，必須 `policy.same_line(policy.line, policy.line_ref(p))`（`p`＝函式內已取得的 registry 紀錄；比 id＋created_at，與 `_same` 同一規則）；不符 → `ValueError('建模用的設定快照屬於另一條線（或同代號的舊線），未建模。')`。快照 `line` 為 None 或舊格式（沒有 `line` 鍵）→ 放行（只有 `policy is None` 的舊路徑與舊單元測試會這樣）。

### 3.3 每個呼叫端的改法（grep `stop_gap` 共 103 處逐一核對；紅隊補列的已加入）

| # | 位置（函式） | 評的是哪一條線 | 線的身分從哪裡來 | 改法 |
|---|---|---|---|---|
| 1 | `demo.assets_overview`（首頁；`fleet.fleet_overview` 薄殼） | 迴圈中的每個 `p` | `line_ref(p)`（registry 紀錄） | 迴圈外 `state = policy.read(workspace_dir)` 讀一次（取代 `_policy.value`）；每條線 `eff = policy.effective(state, 'stop_gap_minutes', line_ref(p))`，傳給 `_score_current`；asset 加 `stop_gap_minutes`、`stop_gap_source`、衝突時 `stop_gap_conflict={sample_seconds, suggest}`。頂層 `stop_gap_minutes` 改為**全系統預設**，另加 `n_line_stop_gap`（顯示中、有本線設定的線數）。損壞處理不變（`policy_error`）。工作區綁定的線不重評（封存證據），不改。 |
| 2 | `demo._score_current` | 呼叫端指定 | 參數 | 新增 kwargs `stop_gap_source=None, line_name=None, pid=None`；衝突時 `extra['unavailable_reason']`＝短版訊息（§4.4），`extra['stop_gap_conflict']`＝`{sample_seconds, suggest}`（首頁據此放按鈕）。 |
| 3 | `demo.score_timeline` | 呼叫端指定 | 參數 | 新增 kwargs `stop_gap_source=None, line_name=None`；回傳加 `stop_gap_source`；`stop_gap_conflict.message` 用新訊息。不自己讀設定。 |
| 4 | `demo._current_window`／`_timeline_segments`／`_timeline_scope` | 呼叫端指定 | 參數 | 不改（受 T9 掃描約束）。 |
| 5 | `demo.timeline_to_csv` | 呼叫端指定 | 參數 | 新增 `stop_gap_source=None`；給了就多一欄 `stop_gap_source`（值 `line`／`global`）。 |
| 6 | **`demo.ingest_incidents`（正式開待辦；目前只有測試呼叫，M4／D6 會接）** | 呼叫端指定 | 呼叫端從 registry 製程 `line_ref(p)` → `policy.resolve` | 新增 kwarg `stop_gap_source=None` 並轉交 `score_timeline`；開出的待辦紀錄附 `stop_gap_minutes`、`stop_gap_source`（可追溯）。呼叫端必須明確傳門檻（T9）。 |
| 7 | `frontend/fleet.line_detail_data`（產線明細） | `process_id` | overview 的 asset | `stop_gap_minutes=asset['stop_gap_minutes'], stop_gap_source=asset['stop_gap_source'], line_name=asset['display_name']`（原本是 `ov['stop_gap_minutes']` 全系統值）。 |
| 8 | `frontend/fleet.py` 第 255 行（版本卡的設定差異） | `history['process']` | `line_ref(history['process'])` | `policy.diff(acc['policy'], state, line=…)`。 |
| 9 | `frontend/demo_app._run`（異常證據，約 1443 行） | `bundle['process_id']` | `demo.line_stop_gap(_REGISTRY, _DATA_DIR, pid)` | 取代 `policy.value(...)`；value/source/line_name 傳進 `score_timeline`。登錄讀不到 → 明講、不評分。**bundle 沒有 `process_id`**：見 §3.4（全系統值＋標「未綁產線」）。 |
| 10 | `frontend/demo_app._dl_timeline`（CSV，約 1763 行） | `bundle['process_id']` | 同上 | 同上；`timeline_to_csv(..., stop_gap_source=…)`；狀態文字見 §4.3。 |
| 11 | `frontend/demo_app._fit_plan_hint`、`_fwer_try`、`_golden_preview`（精靈第②關預告／試算） | 精靈的目標線 | 新增 State `wiz-proc`、`wiz-created` → `_wizard_line(wp, created)`：build 模式＝`line_ref(AssetStore.get_process(pid))`；同一次精靈重建＝`line_ref(_created_process(created))`（完整紀錄，含 created_at）；全新線＝None | `snap = policy.snapshot(_DATA_DIR, line=_wizard_line(...))`；**先做停機門檻衝突檢查（§3.4）**，衝突就顯示新版訊息、不顯示建模方式預告／試算結果。預告與建模用同一個值。 |
| 12 | `frontend/demo_app._build`（精靈建模） | 目標線 | build／reuse：同上；全新線：`create_process` 之後的新紀錄 | 先 `policy.read(_DATA_DIR)`（損壞就在建製程前擋下，維持現狀）；**再用目標線的有效值（全新線＝全系統預設）做衝突檢查，衝突就 `raise` 新版訊息——在 `create_process` 之前**；決定 pid 之後才 `snapshot(..., line=line_ref(get_process(pid)))`。 |
| 13 | **`frontend/demo_app._build_scorecard` → `_policy_diff_notes`**（精靈建模結果卡，約 1176、1196 行） | 剛建模的線 | 快照自己的 `line`（§5.2）；呼叫端另傳 `line_ref(get_process(pid))` | `_policy_diff_notes(acc, line)`；`_build_scorecard(acc, blocked, line=…)`。快照有 `line` 時 diff 一律用快照的線，不會出現「驗收 240、線上 30」的假差異（T10）。 |
| 14 | `frontend/demo_app._history_body` → `_policy_diff_notes`（約 1872 行） | 版本所屬的線 | `line_ref(h['process'])` | 同 #13。 |
| 15 | `demo.build_model_for_process` | `process_id` | 參數 | 只加 §3.2 的「快照屬於另一條線」檢查；`policy is None` → `snapshot(None, at=at, line=None)`。 |
| 16 | `demo.fit_plan_preview`、`acceptance.fwer_preview`、`_plan_rows`、`plan_fit`、`_acceptance_from_frame_v2`、`_stop_gap` | 快照所屬的線 | 快照 | 不改（讀快照的 `values`；衝突檢查放在精靈呼叫端，§3.4）。 |
| 17 | `candidate_workspace.suggest`（M2 自動建議） | 原模型所屬的線 | `report['model']['process_identity']` | `stop = self.stop_gap_for(identity)`；衝突時拋 `StopGapConflict`（§3.5），訊息帶線名、來源、pid。 |
| 18 | `candidate_workspace.prepare` | 同上 | 同上 | `_policy.snapshot(self.root, line=identity)`。 |
| 19 | `candidate_workspace.build_candidate` | 同上 | `plan['reference']['process_identity']` | `snapshot(self.root, line=…)`，隨候選保存（`calibration['policy']`、`bundle.policy_snapshot`）。 |
| 20 | `candidate_workspace.compare`（M2 新舊比較） | 同上 | 同上 | 兩個模型用同一個 `stop_gap_for(identity)`；`score_snapshot(..., stop_gap_source=…)`。 |
| 21 | `candidate_workspace.settings_diff` | — | — | `ignore` 加 `stop_gap_source`（只比數值）。停機門檻數值不同仍拒絕（不變）。 |
| 22 | `data_workspace.score_snapshot` | 呼叫端指定 | 參數 | 新增 `stop_gap_source=None, line_name=None, pid=None`；`settings` 加 `stop_gap_source`（舊報告沒有此鍵）；衝突拋 `StopGapConflict`。 |
| 23 | `DataWorkspace.evaluate`（資料管理：用原模型檢查新資料） | 所選模型所屬的線 | `entry['process_identity']` | `stop_gap_for(entry['process_identity'])`。 |
| 24 | `ReplayWorkspace.validate`（工程驗證） | 原模型所屬的線 | `identity`（`self._process(registry, pid)`） | `stop_gap_for(identity)`。 |
| 25 | `ReplayWorkspace._capture_legacy`（首次切換前快照） | `pid` | 同上 | `demo.score_timeline(..., stop_gap_minutes=…, stop_gap_source=…, line_name=p['display_name'])`；封存的 `settings` 加 `stop_gap_source`。第 498 行 `tl.get('stop_gap_minutes')` 是讀結果，不改。 |
| 26 | `ReplayWorkspace._recheck`、`asset`、`current` | — | — | 不重評（封存證據），不改。 |
| 27 | `sources.stop_gap_conflict_message` | — | — | 新增 kwargs `source=None, line_name=None, short=False`；新增純函式 `suggest_stop_gap_minutes(sample_seconds)`（§4.4）。 |
| 28 | `sources.segment_starts`／`segment_ids`／`stop_gap_conflict` | — | — | 不改（門檻由呼叫端傳入）。 |
| 29 | `runner.poll_once(segments=…)`、`replay_to_file` | — | — | 本設計不改；**M4／P1-1 必須照 §8.1 的介面規定接**。 |
| 30 | `policy.diff` | 快照的線／呼叫端 | §5.2 | 見 §5.2。 |
| 31 | `frontend/workbench.alarm_rule_note`、`timeline_notes`、`segment_rule_note`、`_acceptance_basis_note` | — | 結果裡的 `stop_gap_source` | 文字加來源（§4.2）。 |
| 32 | `frontend/workbench.policy_panel`、`save_policy`；`demo_app._policy_panel`、`_policy_save` | — | — | §4.1；新增 `save_line_policy`、`clear_line_policy` 與對應 callback；`_policy_panel` 加讀 `policy-line-focus`。 |
| 33 | **`frontend/demo_app._settings_metrics` → `workbench.settings_list`**（監控設定的製程清單） | 每一列 `p` | `line_ref(p)` | callback 內讀一次 `policy.read`，每列附 `stop_gap={value, source}`；「基準狀態」欄加小字「停機門檻 X 分鐘（本線設定／全系統預設）」＋連結按鈕（§4.1）。設定檔讀不到 → 不顯示這行（判斷規則區塊已明講錯誤）。已移除的列不顯示。 |
| 34 | **`frontend/workbench.overview`（首頁列）** | 每個 asset | asset | `stop_gap_source=='line'` 時「建議下一步」欄加小字；`stop_gap_conflict` 有值時多一顆按鈕「設定這條線的停機門檻」（§4.2）。 |
| 35 | `policy.SETTINGS['stop_gap_minutes'].help` | — | — | §4.1 新文字。 |
| 36 | `storage.reserved_ids` | — | — | 加入 policy.json `lines` 的代號（§2.6）。 |
| 37 | `tools/verify_workspace_load.py` | — | — | 不改（工具，用預設值；T9 白名單 `tools/`）。 |

新增的 deploy 層輔助（demo.py）：
```python
def line_stop_gap(registry_path, data_dir, pid) -> dict:
    """畫面只有 pid 時（異常證據、CSV、設定頁聚焦）：AssetStore(registry).get_process(pid) → policy.resolve(...)；
    回傳 {value, source, line_name, line}。找不到這條線 → ValueError（不猜成全系統值）；登錄或設定檔損壞 → 原樣拋出。"""

def stop_gap_precheck(dataset: str, eff: dict, *, line_name: str | None, pid: str | None) -> dict | None:
    """精靈用：registry.build(dataset).frame → stop_gap_conflict(frame, eff['value'])；
    衝突回 {sample_seconds, suggest, message}（新版訊息，§4.4），否則 None。只讀資料，不寫檔。"""
```

### 3.4 特殊情況

- **精靈遇到「門檻不大於取樣間隔」**（修正原設計的錯誤說法）：第②關預告（`_fit_plan_hint`）、試算（`_fwer_try`）與建模（`_build`）都先呼叫 `demo.stop_gap_precheck`：build 模式或同一次精靈重建用該線的有效值；全新線用全系統預設。衝突時：
  - 預告／試算：顯示新版衝突訊息（§4.4，含按鈕或步驟），不顯示「建模方式」「加強檢查會不會開」（那些會把原因說成段外太短）。
  - 建模：在 `create_process` **之前**拋出，registry 不新增製程（不留空線）；畫面顯示同一則訊息。
  - 只多一個檢查，不動 `plan_fit` 與驗收邏輯（Rule 3）。
- **資料管理評的資料還沒綁任何線**：用**所選模型所屬那條線**的值（每個模型都屬於 registry 的某條線）。理由：這份資料之後若要建候選、驗證、套用，目標都是那條線；M2 比較與驗證要求兩邊停機門檻相同（`settings_diff`），從頭到尾用同一條線的值才不會中途被拒。畫面寫明「依『CCPP 電廠』的設定」。衝突訊息另加一句連帶影響：「改這條線的停機門檻，也會改變這條線在首頁、產線明細、異常證據的判斷（若它還沒套用工作區版本）」。
- **模型所屬的線缺建立時間**（很舊的登錄，或 `read_model_catalog` 給的 `created_at=None`）：只能用全系統預設，畫面寫「這條線的登錄紀錄缺少建立時間，無法分開設定，目前用全系統預設」。
- **bundle 沒有 `process_id`**（`_run`、`_dl_timeline`；目前畫面上產生 bundle 的兩處 `_built_results`、`_open_model` 都帶 pid，只有直接呼叫或舊狀態會這樣）：**用全系統預設，並標「未綁產線（用全系統預設）」**——維持現有行為（Rule 3），不改成拒絕；`line_stop_gap` 不會拿資料集名稱當 pid 去查。測試 T16b。
- **每小時一筆的線目前怎麼建**：先按「只登記製程，稍後建模」登記這條線 → 在判斷規則設定為它設停機門檻（從清單那一列的連結一步到）→ 再從該列按「建立監控基準」（build 模式，快照帶本線值）。P1-7 開放自家資料後的做法見 §8.2（待裁決 Q2）。

### 3.5 衝突的結構化例外（讓畫面能放按鈕）

```python
# sources.py
class StopGapConflict(ValueError):
    """停機門檻不大於取樣間隔。str(e)＝新版白話訊息；另帶 pid、line_name、source、sample_seconds、suggest，
    畫面據此在訊息下方放「設定這條線的停機門檻」按鈕。繼承 ValueError，既有 except ValueError 的呼叫端照舊運作。"""
```

`score_snapshot`、`candidate_workspace.suggest` 原本拋 `ValueError(訊息)` 的地方改拋 `StopGapConflict`；資料管理與候選建議的前端顯示錯誤時，`isinstance(exc, StopGapConflict) and exc.pid` 就在訊息下方加按鈕 `{"type": "ui-config", "pid": exc.pid, "source": "stopgap"}`。

---

## 4. 畫面（白話草稿）

### 4.1 監控設定 →「判斷規則設定」區塊

**區塊開頭說明（改寫）**
> 這些數值會直接改變告警判斷。修改後，首頁、產線明細、異常證據與之後的資料管理檢查都會改用新值；已保存的報告不變（封存），重新檢查時才用新值。修改需填姓名與理由，系統會留下修改紀錄。**停機門檻可以每條產線分開設定；其他規則全系統共用。**

**停機門檻的說明（取代 SETTINGS help）**
> 資料時間中斷達到這個長度，就當作停機：前後分成兩段，連續告警次數從 0 重新計算，跨過中斷的那一段不評分。比這短的掉筆不切段，只計算次數並顯示在畫面上。
> 門檻必須大於資料的取樣間隔，**建議至少取樣間隔的 4 倍**：例如每小時一筆的資料，門檻 30 或 60 分鐘會讓每一筆都被當成停機、無法評分；設 61 或 90 分鐘雖然能評分，但只要掉 1 筆就會被當成停機、連續告警一直重算；設 240 分鐘時，掉 1–2 筆不切段，連續缺 3 筆以上才算停機。
> 這裡的值是**全系統預設**：沒有另外設定的產線都用它。取樣間隔不同的產線，可以在下方「各產線的停機門檻」為那一條線另外設定，只影響那條線。

（原本那一列「預設 30 分鐘；目前 30 分鐘 [數值][姓名][理由][儲存]」保留，按鈕文字改「儲存全系統預設」。）

**各產線的停機門檻**（停機門檻那一項底下的子區塊，`id="policy-stopgap-lines"`）

表格**只列有本線設定的線**，下面一行「其他 N 條產線用全系統預設（目前 30 分鐘）」：

| 產線 | 目前使用 | 上次修改 |
|---|---|---|
| CCPP 電廠 | 240 分鐘（本線設定） | 王小明，2026-10-08 10:12，理由：每小時一筆… |

修改表單（一列）：
> 產線 [下拉：所有使用中的產線，**含還沒建模的線**]　停機門檻 [ ] 分鐘　修改人 [ ]　理由 [ ]　[儲存這條線的設定]　[這條線改回用全系統預設]
> 表單旁顯示所選這條線：「目前 30 分鐘（全系統預設）」；**只有這條線目前衝突時**再加一行「建議 240 分鐘（取樣間隔 60 分鐘的 4 倍，只是建議）」。輸入框**不預填**建議值（避免直接按儲存）。

- 從別處「設定這條線的停機門檻」按鈕或清單連結進來時（`policy-line-focus`＝pid）：下拉預選這條線、顯示上述目前值與建議值，畫面自動捲到這個子區塊（clientside callback 呼叫 `document.getElementById('policy-stopgap-lines').scrollIntoView()`）。
- 改回預設也要填姓名與理由。
- 成功訊息：「已儲存：『CCPP 電廠』的停機門檻改為 240 分鐘（修改人 王小明）。只影響這條線，其他產線不變。已保存的報告不變；重新檢查時才用新值。」
  - 這條線已在資料管理套用工作區版本時，**成功訊息本身**再加：「這條線目前在首頁顯示的是當時驗證報告的結果（當時的停機門檻）；要到資料管理重新驗證，首頁才會改用新值。」
- 改回：「已儲存：『CCPP 電廠』改回用全系統預設（目前 30 分鐘）。…」
- 線缺建立時間：下拉中該線標「（登錄缺建立時間，不能分開設定）」且不可選。
- 製程登錄讀不到：子區塊顯示「製程登錄無法讀取，暫時不能列出或修改各產線的設定；全系統預設仍可修改。」（殘留清單也不顯示，不把現役線誤列為殘留。）

**監控設定的製程清單（`settings_list`）**：每一列「基準狀態」欄加一行小字「停機門檻 240 分鐘（本線設定）」或「停機門檻 30 分鐘（全系統預設）」，旁邊連結按鈕「改」（`{"type": "ui-config", "pid": pid, "source": "stopgap"}`），按了到上方同一個表單並預選這條線。

**沒有產線在使用的設定**（有才顯示；一個清單）

| 產線（代號、建立時間） | 設定 | 為什麼沒在用 | |
|---|---|---|---|
| 舊 CCPP 線（ccpp-line，2026-09-01） | 240 分鐘 | 已刪除，還原後會恢復使用 | [清除] |
| 舊 CCPP 線（ccpp-line，2026-08-01） | 120 分鐘 | 登錄已無此線或已重建，新線不會沿用 | [清除] |

清除需填姓名與理由（同上方表單的修改人與理由欄）。

`line_overview(state, processes)`（純函式）分類：使用中／已刪除／殘留；registry 讀不到 → 回 `{'error': …}`，畫面明講「無法分類」，不列殘留；registry 同一代號出現多筆 → 該代號歸「無法判斷（登錄中同代號有多筆，請交工程師檢查登錄）」，**不**列為殘留、不提供清除。

**修改紀錄**（每筆一行）
> 2026-10-08 10:12 · 王小明 · 停機門檻〔CCPP 電廠〕：全系統預設 → 240 分鐘 · 理由：…
> 2026-10-07 15:00 · 李大華 · 停機門檻〔全系統預設〕：30 → 45 分鐘 · 理由：…

**底部作用範圍說明（改一句）**
> 停機門檻立即影響線上（每條線用自己的設定，沒設的用全系統預設），但不會重算已建模型的驗收數字。

### 4.2 首頁、產線頁、證據頁、資料管理報告、驗收卡

- 首頁衝突列（`stop_gap_conflict` 有值）：「建議下一步」欄的小字用**短版**訊息（§4.4），動作欄在「檢查資料與模型」之外多一顆按鈕「設定這條線的停機門檻」（`ui-config`，`source='stopgap'`）。
- 首頁其他列：`stop_gap_source == 'line'` 時加小字「停機門檻 240 分鐘（本線設定）」；用預設的線不加（避免雜訊；兩位紅隊都同意）。
- 時間線說明（`alarm_rule_note`，產線明細與異常證據共用）：
  > 換產品，或停機（資料中斷達 240 分鐘以上；**本線設定**）就重新計算……
  > 換產品，或停機（資料中斷達 30 分鐘以上；**全系統預設**）就重新計算……
  > 未綁產線時：「……（資料中斷達 30 分鐘以上；未綁產線，用全系統預設）……」
- 首頁（`alarm_rule_note(home=True)`）：
  > ……或停機（資料中斷達該線的停機門檻：全系統預設 30 分鐘；**2 條線另有設定**，見各線明細）就重新計算……
  （沒有任何本線設定時維持現在的句子。）
- 資料管理／候選比較／工程驗證報告（`segment_rule_note`）：
  > 分段規則：換產品、模式或生產段，或資料中斷達 240 分鐘以上（停機，**依「CCPP 電廠」的設定**）才切段……
  > 舊報告（沒有 `stop_gap_source`）：「……中斷達 30 分鐘以上（停機；當時為全系統設定，還沒有分線設定）……」
- 驗收卡（`_acceptance_basis_note`）：「換產品或停機 240 分鐘以上（本線設定）的時段不評分」；舊快照寫「（全系統設定）」。

### 4.3 CSV 匯出

- 每列多一欄 `stop_gap_source`，`stop_gap_minutes` 欄照舊。
- 狀態文字：
  > 已匯出時間線：停機門檻 240 分鐘（本線設定）（依匯出當下的設定重新計算；若畫面開啟後有人改過設定，請重新整理畫面再比對）。CSV 每列的 stop_gap_minutes、stop_gap_source 欄記錄此值與來源（line＝本線設定、global＝全系統預設）。

### 4.4 「門檻不大於取樣間隔」訊息（`stop_gap_conflict_message`）

建議值規則（新增 `sources.suggest_stop_gap_minutes`）：`min(10080, ceil(4 × 取樣間隔秒數 / 60))`。理由：與 `segment_starts` 說明的「掉一兩筆都不切段」一致——4 倍時，缺 1–2 筆（中斷 2–3 倍間隔）不切段，連續缺 3 筆（中斷 4 倍間隔）才算停機（試算表 240 那一列；兩位紅隊都重算過）。這是**暫定建議**，沒有現場停機紀錄佐證；畫面明講只是建議、不會自動套用（§9 Q3）。

- **短版**（`short=True`；首頁「建議下一步」窄欄）：
  > 「CCPP 電廠」停機門檻 30 分鐘（全系統預設）不大於取樣間隔 60 分鐘，無法評分（不是停機）。請改這條線的停機門檻，建議 240 分鐘（只建議、不自動套用）。
- **完整版**（證據頁、資料管理、候選建議、精靈 build 模式）：
  > 「CCPP 電廠」目前用全系統預設的停機門檻 30 分鐘，不大於這份資料的取樣間隔（60 分鐘）：每一筆都會被當成停機、無法評分（並不是真的停機）。請為**這條線**另外設定停機門檻，建議 240 分鐘（取樣間隔的 4 倍）。這只是建議，系統不會自動套用，請依現場停機紀錄決定。只會改這條線，其他產線不受影響。
  >（下方按鈕：設定這條線的停機門檻）
- 本線已有設定但仍太小：「『CCPP 電廠』的停機門檻（本線設定 45 分鐘）不大於……請把**這條線**的停機門檻調大，建議 240 分鐘……」
- **還沒有線**（精靈全新線）：
  > 全系統預設的停機門檻（30 分鐘）不大於這份資料的取樣間隔（60 分鐘），用這份資料建模會每一筆都被當成停機、無法驗收；這次沒有建立產線。
  > 請照這個順序做：① 按「只登記製程，稍後建模」登記這條線 → ② 到「監控設定 → 判斷規則設定 → 各產線的停機門檻」為它設定（建議 240 分鐘，只是建議）→ ③ 回到製程清單在該列按「建立監控基準」。
  > （次要說明）也可以改全系統預設，但**會影響所有沒有另外設定的產線**。

訊息只產生文字，不寫任何檔案。

---

## 5. 封存紀錄與設定差異

### 5.1 已保存的報告／驗收紀錄不變

- 不改任何已封存的 report／binding／baseline／acceptance JSON；不回填 `stop_gap_source`。
- 新產生的紀錄才多 `settings.stop_gap_source`（資料管理、候選、驗證、切換前快照）與快照的 `line`、`sources`（建模、候選）。
- 顯示時缺這些鍵＝建立於分線設定之前＝當時用的是全系統值（事實，不是推測）。

### 5.2 `diff()`（模型快照 vs 目前設定）

```python
_REQUIRED = object()
def diff(snapshot, current_state, *, line=_REQUIRED) -> list[dict]:
```
- `line` 沒傳 → `TypeError`（比照 `snapshot`）。
- `LINE_KEYS` 的鍵用哪條線取目前值：
  - **快照有 `line` 鍵（新快照）→ 一律用快照自己的 `line`**（可能是 None＝無工作區路徑 → 全系統值）。呼叫端傳的 `line` 不用。理由：快照記的就是建模那條線，用它比較不會因為呼叫端漏傳或傳錯而出現假差異。
  - 快照沒有 `line` 鍵（舊快照）→ 用呼叫端傳的 `line`（版本所屬那條線）。舊快照記的是當時的全系統值，若這條線現在另有設定，差異提示是對的（線上確實用不同的值）。
  - `now = effective(current_state, key, 該線)`，比較快照值與 `now['value']`；只比數值（來源不同、數值相同 → 不算差異）。回傳多帶 `then_source`（快照 `sources.get(key)`，舊快照為 None）與 `now_source`。
- 其他鍵不變。
- 畫面（`policy_diff_notes` 的 live 分支）：
  > 驗收時停機門檻是 30 分鐘（全系統預設），這條線目前用 240 分鐘（本線設定）；驗收的持續告警數可能和線上不同。要一致，請重新建模。
  舊快照：「驗收時停機門檻是 30 分鐘（當時為全系統設定）……」
- B 線的模型不會因為 A 線改了設定而出現差異；A 線剛用 240 建模，建模卡不會出現差異（T10）。

---

## 6. 檔案改動清單（最小）

- `src/health_index/deploy/policy.py`：`LINE_KEYS`、`line_ref`、`same_line`、`effective`、`resolve`、`update_line`、`line_overview`；`_load`（v1＋lines 拒絕、lines 驗證）／`read`（回傳加 `lines`）／`value`（拒絕分線鍵）／`snapshot`（`line` 必填、加 `line`、`sources`）／`diff`（`line` 必填、快照線優先）；`SCHEMA_VERSION` 接受 {1, 2}；`stop_gap_minutes` 的 help。
- `src/health_index/deploy/sources.py`：`stop_gap_conflict_message` 加 kwargs（含 `short`）；新增 `suggest_stop_gap_minutes`、`StopGapConflict`。
- `src/health_index/deploy/demo.py`：`assets_overview`、`_score_current`、`score_timeline`、`timeline_to_csv`、`ingest_incidents`、`build_model_for_process`（線檢查）；新增 `line_stop_gap`、`set_line_policy`、`stop_gap_precheck`。
- `src/health_index/deploy/data_workspace.py`：`score_snapshot` kwargs 與 `StopGapConflict`、`stop_gap_for`（取代 `stop_gap_minutes()`）、`evaluate`。
- `src/health_index/deploy/candidate_workspace.py`：`suggest`、`prepare`、`build_candidate`、`compare`、`settings_diff` 的 `ignore`。
- `src/health_index/deploy/replay_workspace.py`：`validate`、`_capture_legacy`。
- `src/health_index/deploy/storage.py`：`reserved_ids` 加 policy `lines` 代號（原設計列為不碰，依紅隊建議改為小改，§2.6）。
- `frontend/workbench.py`：`policy_panel`（各產線子區塊、殘留清單、紀錄格式、聚焦）、`save_line_policy`／`clear_line_policy`、`settings_list`（停機門檻小字與連結）、`overview`（衝突按鈕、本線小字）、`alarm_rule_note`、`timeline_notes`、`segment_rule_note`、`_acceptance_basis_note`、`policy_diff_notes`。
- `frontend/demo_app.py`：新 Store `policy-line-focus`；`_open_settings`（`source=='stopgap'` 時設 `policy-line-focus`）；`_policy_panel`（讀 registry 製程清單與 `policy-line-focus`）；clientside 捲動；新 callback（儲存／改回／清除分線設定，共用 `policy-version`）；`_settings_metrics`；`_run`、`_dl_timeline`；`_fit_plan_hint`／`_fwer_try`／`_golden_preview`（State `wiz-proc`、`wiz-created`、衝突預檢）；`_build`（衝突預檢在 create_process 前、快照帶線）；`_build_scorecard`／`_policy_diff_notes`／`_history_body`（帶線）；資料管理與候選建議錯誤顯示的 `StopGapConflict` 按鈕在 `frontend/data_workspace.py`、`frontend/candidate_workspace.py`（`.evaluate(`／`.suggest(` 的錯誤顯示處）。
- `frontend/fleet.py`：`line_detail_data`、第 255 行 diff。
- **不碰**：`detectors/`、`health.py`、`runner.py`、`sources.segment_starts`／`segment_ids`／`stop_gap_conflict`、`acceptance.py`（快照已是實際值）、`plan_fit`、benchmark 判定、`assets.py`。

既有測試需要跟著改的呼叫（API 變更所致，約 22 處）：`test_policy.py`（7）、`test_assets_demo.py`（5）、`test_fwer_rule.py`（4）、`test_workbench_ui.py`（3）、`test_acceptance_outside.py`、`test_fit_plan.py`、`test_segments.py`（各 1）；以及比對舊訊息原文的 `test_demo.py`、`test_data_workspace.py`、`test_candidate_workspace.py`、`test_replay_workspace.py`、`test_segments.py`。改這些測試時**只能放寬到新句型，不能刪掉「原因要講對、不說成停機」的斷言**。`diff`／`snapshot` 的舊呼叫補 `line=`。

---

## 7. 測試清單（每條寫 WHY；先紅後綠）

共用夾具：registry 兩條線 A（`a-line`）、B（`b-line`），都有 `created_at`；全系統 30 分鐘；A 設 120 分鐘。資料：每 3 分鐘一筆、同一產品、中間缺 60 分鐘（試算：30 → 切 1 處；120 → 不切、計 1 個短缺口）。另一組：每小時一筆（A 設 240、B 用 30 → B 衝突）。所有夾具在 tmp_path，不碰使用者資料。

**policy 層**
- T1 `effective`：A → 120／`line`；B → 30／`global`。WHY：裁決核心——設了 A 線不能影響 B 線；若實作成「改一條就改全部」或「有任何分線設定就全部用它」，這條會紅。
- T2 刪除重建不繼承：A 設 240 → 軟刪 → 用同名再建（拿到 `a-line-2`）→ 新線 `global`；另造「同代號、建立時間不同」的登錄 → 也是 `global`，且 `line_overview` 把舊紀錄列為殘留；`storage.reserved_ids` 含 policy `lines` 的代號。WHY：重建的線是另一條線，沿用舊設定會無聲改變新線的判斷（P0-4 同類問題）。
- T3 還原恢復：軟刪 A 後還原 → 120／`line`。WHY：刪除不寫 policy.json；還原的是同一條線，設定不能丟。
- T4 損壞 fail loud：`lines` 中值為 0、10081、字串、缺 `created_at`、`values` 含非分線鍵、`lines` 不是 dict、`schema_version`=3、**`schema_version`=1 卻有 `lines`** → `read`／`resolve`／`snapshot` 都拋 `PolicyUnreadable`，`update`／`update_line` 也拋且檔案位元組不變。WHY：壞檔改用預設值等於無聲改了判斷規則；v1＋lines 會讓新舊程式對同一檔用不同的值。
- T5 同時修改被擋：兩人都拿 version=n；甲改 A 線成功；乙用 n 改 B 線（或改全系統）→ 拒絕、檔案不變。反之亦然。`update_line(expected_version=None)` → `TypeError`／`ValueError`。WHY：全系統與分線共用版本號，任何一處被搶先改過都要擋；分線修改不准跳過檢查。
- T6 必填與稽核：`update_line` 缺姓名或理由 → 拒絕；成功後 audit 最後一筆含 `line{id,created_at,display_name}`、`old=None`、`new=120`；改回預設 `new=None` 且 `lines` 不再有 A；原子寫入不留暫存檔。WHY：裁決要求修改可追溯到人與理由。
- T7 向後相容：v1 舊檔照常讀、所有線 `global`；只改全系統值後仍是 v1 **且沒有新增 `lines` 鍵**；v2 檔改全系統值後仍是 v2、`lines` 原樣保留；第一次分線修改後變 v2，`values`、`audit` 原有內容保留。WHY：舊工作區不能因升級而壞；只有真的用到分線設定才升版；升版後不能被改全系統值降回去。
- T8 舊程式讀 v2 會停下（一次性人工核對，不放進測試套件）：`git show 3470448:src/health_index/deploy/policy.py` 載入成暫時模組讀 v2 檔 → 拋 `PolicyUnreadable`。紅隊 rt_consistency 已核對一次成立；實作後由驗證者再核一次並記錄。WHY：證明「降版不會無聲改用全系統值」（Rule 12）；依賴 git 歷史的測試不穩定，故人工核對。
- T9 結構保護：`policy.value(ws, 'stop_gap_minutes')` → `ValueError`；`policy.snapshot(ws)`、`policy.diff(snap, state)` 沒給 `line` → `TypeError`；`DataWorkspace` 沒有無參數的 `stop_gap_minutes`。**AST 掃描**（`ast` 模組解析 `src/`、`frontend/` 全部 .py，`tools/`、`tests/` 除外）：對 `score_timeline`、`_score_current`、`score_snapshot`、`ingest_incidents`、`_timeline_scope`、`_timeline_segments`、`_current_window` 的每個 `Call`（函式名或屬性名相符），用 `inspect.signature` 找出 `stop_gap_minutes` 的位置，必須以關鍵字或位置參數明確給出，且不是 `ast.Constant(None)`；`SETTINGS[...'stop_gap_minutes'...]` 的 `Subscript` 只准出現在 `policy.py`、`demo.default_stop_gap_minutes`、`acceptance._stop_gap`。掃描本身另有一個自我測試：對一段刻意寫錯的原始碼字串（不傳門檻、傳 None、雙引號 SETTINGS）必須報出 3 處。WHY：「不得有一處還在讀全系統值」靠結構保證；正式待辦與排程最自然的寫法就是不傳門檻，會無聲用 30 分鐘開正式待辦；掃描自我測試確保掃描器不會因寫錯而永遠通過。
- T10 `diff`：A 的舊格式快照（無 `line`）30 → A 改 120 → 有 live 差異（then 30／None、now 120／line）；B 的舊快照 30 → 無差異；**A 設 240 後以 A 的新快照（240／line）比 → 無差異（即使呼叫端傳 `line=None`）**；**精靈 build 模式為 A 建模（以隔離目錄呼叫 `_build`）→ 建模卡不得出現停機門檻差異**。WHY：差異提示要針對「這條線」；拿全系統值比會在設了本線值的線上出現假警報，那正是這個功能要服務的線。
- T11 快照記錄來源：`snapshot(ws, line=A)` → `values.stop_gap_minutes==120`、`sources=='line'`、`line.id=='a-line'`、`changes` 記 A 的修改人；`snapshot(ws, line=B)` → 30／`global`。WHY：驗收紀錄要能追溯當時實際用的值與來源。
- T12 缺建立時間：line `created_at=None` → `effective` 回 `global`；`update_line` 拒絕並說明。WHY：沒有建立時間就無法分辨重建的線，寧可不分線也不能錯配。

**評分路徑（可觀察差異：3 分鐘資料＋60 分鐘缺口，A=120、B=30）**
- T13 首頁 `assets_overview`：A、B 掛同一份資料 → A 的 asset `stop_gap_minutes==120`、`source=='line'`；B 為 30／`global`。另用「缺口前後都超標」的資料：A 跨缺口連續計數 → `alarm`；B 缺口後歸零 → 只有 `pending`。WHY：首頁燈號必須用該線的值；這個例子在兩種值下結果不同，讀錯值會被抓到。
- T14 每小時資料：A=240 → 可評分（不是 `data_unavailable`）；B 用 30 → `data_unavailable`，`unavailable_reason` 是短版（含 B 線名、「全系統預設」、「建議 240 分鐘」、「不自動套用」），asset 有 `stop_gap_conflict.suggest==240`；`wb.overview` 該列有 `{"type":"ui-config","pid":"b-line","source":"stopgap"}` 按鈕；policy.json 位元組不變。WHY：使用者的原始問題；建議值只建議、不自動套用；從無法評分能一步到修改處。
- T15 產線明細 `line_detail_data`：A 的 realtime `stop_gap_minutes==120`、`n_short_gaps==1`、`time_gap` 排除 0；B 為 30、`time_gap` 排除 ≥ 1。WHY：原本拿 overview 的全系統值，明細和首頁會用不同門檻。
- T16 異常證據與 CSV（`_run`／`_dl_timeline`，隔離目錄呼叫 callback）：A 的 CSV 每列 `stop_gap_minutes=120`、`stop_gap_source=line`；B 為 30／`global`；A 的列數＝A 的畫面時間線窗數，且多於 B。WHY：證據與畫面、匯出必須一致。
- T16b 沒有 `process_id` 的 bundle：`_run`／`_dl_timeline` 照常評分、用全系統值、說明含「未綁產線」，不拋「找不到這條線」。WHY：維持既有行為，不讓 `line_stop_gap` 拿資料集名稱當 pid。
- T17 資料管理 `DataWorkspace.evaluate`：選 A 的模型 → `settings.stop_gap_minutes==120`、`stop_gap_source=='line'`、`stop_gaps==0`；選 B 的模型 → 30、`stop_gaps==1`；每小時資料選 B → 拋 `StopGapConflict`、`pid=='b-line'`、訊息含「也會改變這條線在首頁」。WHY：沒綁線的資料要用所選模型所屬線的值，並揭露連帶影響。
- T18 M2 候選：`suggest` 用每小時資料，A=240 時給得出建議、B 時拋指名 B 的 `StopGapConflict`；`compare` 的兩份結果 `settings.stop_gap_minutes` 都是 A 的值，`settings_diff` 通過。WHY：候選建議與比較用錯值會讓候選訓練段或比較口徑和上線不一致。
- T19 工程驗證與切換前快照：`ReplayWorkspace.validate`、`_capture_legacy` 的結果 `settings.stop_gap_minutes` 為該線的值與來源。WHY：套用到首頁的封存證據必須用這條線的規則。
- T20 精靈建模：既有線 A（build 模式）→ 驗收紀錄 `policy.values.stop_gap_minutes==120`、`sources=='line'`、`line.id=='a-line'`；全新線 → 30、`global`、`line.id`＝新代號；同一次精靈重建 → `line.created_at` 非 None；`build_model_for_process` 收到 B 的快照去建 A → 拒絕；收到「同代號、建立時間不同」的快照 → 拒絕。`fit_plan_preview`／`fwer_preview` 在 build 模式用 A 的值。WHY：預告、建模、驗收必須同一個值；身分要比 id＋created_at。
- **T20b 精靈衝突**：`tep_tp`（每 1 分鐘一筆）、全系統門檻 1 分鐘，全新線：`_fit_plan_hint`、`_fwer_try` 顯示衝突訊息（含「不大於取樣間隔」、步驟①②③），**不含**「段外太短」「前後各半」；`_build` 回傳同一訊息，registry 的製程數不變。build 模式 A（本線 1 分鐘）同樣擋下、指名 A。WHY：衝突時精靈不能把原因說成段外太短（紅隊實測現況就是這樣），也不能留下一條空線。
- T21 `settings_diff`：兩邊 `stop_gap_source` 不同但數值相同 → 通過；數值不同 → 仍拒絕。WHY：比較口徑看數值，不能因新增來源欄誤拒，也不能放過真正不同的門檻。

**畫面與封存**
- T22 判斷規則設定區塊：表格只列 A（120，本線設定，修改人／理由）＋「其他 1 條產線用全系統預設」；下拉含 A、B **與一條尚未建模的 placeholder 線**；有殘留時列在同一清單並寫原因；registry 讀不到 → 不列殘留、寫「無法分類」；修改紀錄顯示「全系統預設 → 120 分鐘」而不是「None」；SETTINGS help 含「建議至少取樣間隔的 4 倍」、不含「無法各自設定」；`settings_list` 每列有「停機門檻 X 分鐘（…）」與 `source='stopgap'` 連結。WHY：使用者要看得出每條線用多少、為什麼、誰改的；還沒建模的線也要能先設（每小時資料的建線流程）。
- T22b 聚焦：`_open_settings` 由 `{"type":"ui-config","pid":"b-line","source":"stopgap"}` 觸發 → `policy-line-focus=='b-line'`；`_policy_panel` 在此聚焦下，下拉值＝`b-line`、顯示 B 目前 30（全系統預設）；B 衝突時顯示「建議 240 分鐘」，輸入框值為空。WHY：從「無法評分」到修改處要一步到位，不必再挑一次線；建議不預填，避免被直接按儲存。
- T23 儲存流程：缺姓名或理由 → 「未儲存」貼在該表單下方、檔案不變；畫面載入後別人改過 → 被擋；畫面 callback 呼叫 `set_line_policy`／`update_line`／`update` 時 `expected_version` 一律是載入時的版本（不是 None）；「改回用全系統預設」後 A 變 `global`；A 已套用工作區版本時成功訊息含「要到資料管理重新驗證，首頁才會改用新值」。WHY：畫面是唯一的修改入口，規則要在畫面層也成立。
- T24 封存不變：A 設定前建立的資料管理報告與驗收紀錄，在 A 改成 120 後重新讀出，位元組與 `settings.stop_gap_minutes`（30）都不變；畫面註明「當時為全系統設定」。WHY：已保存的報告不可改（封存）。
- T25 衝突訊息：`stop_gap_conflict_message(3600, 30, source='global', line_name='B')` 含線名、「全系統預設」、「建議 240 分鐘」、「不會自動套用」、「其他產線不受影響」；`short=True` 版不超過 90 字；`suggest_stop_gap_minutes(3600)==240`、`(60)==4`、超大間隔封頂 10080。WHY：訊息要引導改「這條線」，而且塞得進首頁窄欄。

**預留給 M4／P1-1 的測試（由 P1-1 實作者加，本設計定義）**
- T26 排程兩次輪詢之間把 A 的門檻從 30 改成 240：第二次輪詢的第一窗連續計數從 0 開始（不跨過去）；檢查點紀錄兩次各記 `stop_gap_minutes`、`stop_gap_source`、`policy_version`；第二次紀錄與開出的待辦含「本線停機門檻於 X 由 30 改為 240」。設定檔讀不到 → A 本次暫停（紀錄寫原因），不改用預設值，其他線照常。WHY：排程是沒人看畫面也在跑的正式告警路徑，口徑改變必須可追溯、不得默默混用兩個門檻。

---

## 8. 風險、移交事項與不做的事

### 8.1 M4／P1-1 排程與正式告警的接線規定（有約束力；使用者 2026-10-08 裁決 D3「現在就做」、D6 套用線也開待辦）

P1-1 實作者必須照做（本設計不改 `runner.py`，但這些是介面契約）：
1. **每次輪詢、每條線**都呼叫 `policy.resolve(data_dir, 'stop_gap_minutes', policy.line_ref(<registry 製程紀錄>))` 取值，用它算 `segment_ids(...)` 傳給 `poll_once(segments=…)`，並傳給 `ingest_incidents(stop_gap_minutes=…, stop_gap_source=…)`。讀不到（`PolicyUnreadable`、`RegistryUnreadable`）→ **這條線本次暫停**並記錄原因，**不改用預設值**；其他線照常。
2. 檢查點紀錄（`replay_to_file` 那類 record，或 P1-1 新的排程狀態檔）每次輪詢存下 `stop_gap_minutes`、`stop_gap_source`、`policy_version`（`read()['version']`）。
3. 有效值和上次紀錄不同時：**下一個窗視為新段**（`RunnerState.consecutive_alarm` 歸零，與 P0-8「停機後不繼承前段計數」同一精神），並在紀錄與之後開出的待辦中揭露「本線停機門檻於 <時間> 由 a 改為 b」。理由：舊計數是用舊門檻切段累積的，跨門檻延續會讓兩種口徑混在同一個連續計數裡。代價：改門檻當下若正在累積告警，會晚一窗才成為持續告警（已揭露）。
4. **D6 已套用工作區版本的線**：新資料進來時用**這條線（registry 的 id＋created_at）目前的有效值**，不是工作區驗證報告當時封存的值；兩者不同時，待辦與紀錄寫「驗證報告用 a 分鐘、目前排程用 b 分鐘」。理由：排程評的是新資料，必須用目前規則；封存報告不改。
5. 預留測試 T26（§7）。

### 8.2 P1-7（用自家檔案／API 資料從零建模）的移交事項

- 現況（本設計完成後）：精靈全新線一定先用全系統值；衝突時**在建立產線之前擋下**並給三步驟（§4.4），不會留下空線，也不會把原因說成段外太短。
- P1-7 開放檔案／API 資料源後，每小時一筆的新線會常見，三步驟繞路變成常態。P1-7 必須在下面兩者擇一（**待使用者裁決，§9 Q2**）：
  - (a) 精靈偵測到衝突時，在同一頁顯示「這條線的停機門檻 [ ] 分鐘（建議 N，只是建議）＋修改人＋理由」；按建模時先 `create_process`，緊接著用同一組姓名與理由呼叫 `update_line`（帶 `policy-version`），**之後**才取快照建模；任一步失敗都明講，已建立的產線與設定照實列出。
  - (b) 維持「先登記 → 設定 → 再建模」的三步驟。

### 8.3 風險

1. **降版**：舊程式讀到 v2 檔會暫停評分，訊息寫「從備份還原」，對降版不完全貼切。若要降版，先在新程式把所有分線設定改回預設，再由工程師手動把 `schema_version` 改回 1 並移除空的 `lines`（否則新程式也會拒讀 v1＋lines）。已知限制（§9 Q1）。
2. **同時修改的時間窗**：`expected_version` 是「讀完再比」，兩個儲存在同一瞬間仍可能互蓋（沒有檔案鎖）——與現在的全系統設定相同，不在本次擴大處理。
3. **工作區綁定的線**：首頁顯示的是封存的驗證證據（用驗證當時的門檻）；改了這條線的設定不會立即反映，要重新驗證。成功訊息已明講（§4.1）；套用預覽不比對「報告門檻 vs 目前設定」（見不做）。
4. **建議值 4 倍是暫定**：沒有現場停機紀錄佐證；每小時一筆的線用 240 分鐘時，4 小時以內的真停機不會切段（連續計數會跨過去）。畫面明講只是建議（§9 Q3）。
5. **API 變更的測試改動約 22 處**：改舊測試時不能刪掉原本「原因要講對」的斷言（§6）。
6. **`reserved_ids` 讀 policy.json**：設定檔損壞時「只登記製程」也會失敗（明講原因）。這是刻意的 fail loud，但多了一個新增產線失敗的理由。
7. **AST 掃描的界線**：只能保證「明確傳了門檻」，不能保證傳的值是對的那條線；對的線靠 T13–T20 的可觀察差異測試。
8. 型別關卡：新增函式要有型別標註，mypy 淨新增 0（以 `scratchpad\p4\cmp2.py` 比對）。

### 8.4 不做的事（Rule 2／3）

- 不讓其他規則（加強檢查、驗收最少時段數、誤報計法）分線設定。
- 不自動套用建議值；不依資料自動推算門檻；建議值不預填進輸入框。
- 本次不在精靈加「新線停機門檻」輸入欄——改由 P1-7 依 §8.2 裁決處理（不是「若之後開放再加」，而是已列為 P1-7 相依事項）。
- 刪除產線時不自動清除設定；讀取時不自動清殘留。
- 不改 registry 結構、不把設定存進 registry。
- 不重算、不回填任何已封存報告。
- 不在工作區套用預覽加「報告門檻與目前設定不同」的警告（之後要做可在 `prepare_change` 加一行提示）。
- 不在 `plan_fit`／驗收裡加衝突檢查（放在精靈呼叫端一處即可）。
- 不碰偵測器數學（`detectors/`、`health.py`）、`segment_starts` 規則、benchmark 判定、`runner.py`。

---

## 9. 待使用者決定

- **Q1 降版時暫停評分**：舊版程式讀到新格式設定檔會停下所有評分並明講，而不是無聲改用全系統 30 分鐘。建議接受（目前不上傳、不支援降版）。
- **Q2 P1-7 用自家資料建新線時，停機門檻怎麼給**：(a) 精靈偵測到取樣間隔與門檻衝突時，同一頁直接填這條線的門檻（附建議值、姓名、理由），建線後立即寫入再建模；(b) 維持先登記、到設定頁設定、再回來建模三步驟。建議 (a)：每小時一筆的檔案資料會是常態，三步驟容易漏，而 (a) 只在衝突時才多出欄位。
- **Q3 建議值倍數**：取樣間隔的 4 倍（每小時一筆 → 240 分鐘：掉 1–2 筆不切段，連續掉 3 筆才算停機）；或 3 倍（180 分鐘：掉 2 筆就切段）。建議 4 倍，畫面一律標「只是建議」。

---

## 10. 紅隊意見處理表

### 視角一：一致性與資料正確性（APPROVE_WITH_CHANGES）

| # | 意見 | 處理 | 說明／落點 |
|---|---|---|---|
| M1 | 精靈建模卡 `_build_scorecard → _policy_diff_notes` 沒傳線，`diff` 退回全系統值 → 設了本線值的線一建模就出現假差異 | **接受** | `diff` 的 `line` 改用 sentinel 必填；快照有 `line` 時一律用快照的線（§5.2）；§3.3 #13 補 `_build_scorecard`；T10 加精靈 build 模式案例 |
| M2 | 「None 就用預設 30」後門；`ingest_incidents` 漏列；T9 regex 誤抓 replay:498、漏雙引號與 `SETTINGS[...].default` | **接受，擇 (a)+(b)** | §3.3 #6 加 `ingest_incidents`；T9 改 AST 掃描並加掃描器自我測試（§3.1 第 5 點、§7 T9）。不採 (c)「改必填」：約 60 處測試呼叫要改，AST 掃描同樣涵蓋日後 M4 程式碼，改動面小（Rule 3） |
| M3 | M4／P1-1 接線只寫一行待辦；門檻在兩次輪詢間改變的行為未定義 | **接受** | §8.1 寫成有約束力的介面規定（每輪 resolve、讀不到暫停該線、紀錄存值／來源／版本、改值即新段並揭露、D6 線用目前值）；預留 T26 |
| S1 | `build_model_for_process` 只比 id | **接受** | 改用 `same_line`（id＋created_at）（§3.2）；T20 加同代號不同建立時間案例 |
| S2 | `_load` 應拒絕 v1＋lines；T7 補斷言 | **接受** | §2.3、§2.4；T4、T7 |
| S3 | 資料管理衝突訊息補連帶影響 | **接受** | §3.4；T17 |
| S4 | 下拉要含尚未建模的線 | **接受** | §4.1；T22 |
| S5 | P1-7 移交事項 | **接受** | §8.2；列為 Q2 |
| S6 | 沒有 process_id 的 bundle 行為 | **接受，擇「全系統值＋標未綁產線」** | 維持既有行為（Rule 3）；畫面產生 bundle 的兩處都帶 pid，這只是後備（§3.4）；T16b |
| S7 | `wiz-created` 沒有 created_at，必須 get_process | **接受** | §1.1、§3.3 #11；T20 |
| S8 | `reserved_ids` 避開 policy lines 代號 | **接受** | §2.6、§1.2；`storage.py` 從「不碰」改為小改；風險 §8.3-6；T2 |
| S9 | T9 白名單對到實際程式碼 | **接受** | 併入 M2 的 AST 掃描；replay:498 讀結果不在掃描對象內 |
| S10 | 監控設定製程清單沒顯示各線門檻 | **接受** | §3.3 #33、§4.1；T22（也回應視角二 M2(3)） |
| S11 | `line_overview` 在 registry 讀不到／同代號多筆時的分類 | **接受** | §4.1：讀不到→無法分類、不列殘留；多筆→「無法判斷」、不提供清除 |
| S12 | `update_line` 的 expected_version 可為 None | **接受** | 改必填 int（§2.6）；畫面所有儲存都帶版本；T5、T23 |

### 視角二：現場操作與簡單性（APPROVE_WITH_CHANGES）

| # | 意見 | 處理 | 說明／落點 |
|---|---|---|---|
| M1(a) | 「第②關預告會顯示衝突訊息」是錯的 | **接受** | 刪除原句，§0 寫入紅隊實測事實 |
| M1(b) | 預告與建模先做衝突檢查，放在 create_process 前 | **接受** | `demo.stop_gap_precheck`；§3.3 #11、#12、§3.4；T20b |
| M1(c) | 全新線訊息改可照做的步驟；「調整全系統預設」拿掉或降為附警告的次要選項 | **接受，擇「次要選項＋警告」** | §4.4。保留理由：精靈目前只有 TEP，全新線衝突的唯一成因是全系統值被調到 ≤ 1 分鐘，此時改回全系統值本身就是正解，不能藏起來 |
| M1(d) | 「不在精靈加輸入欄」改成 P1-7 明確相依事項並待裁決 | **接受** | §8.2、§8.4；§9 Q2 |
| M2 | 從無法評分畫面走不到「這條線」的修改處 | **接受** | 新 Store `policy-line-focus`＋`source='stopgap'`；首頁衝突列按鈕、資料管理／候選的 `StopGapConflict` 按鈕、設定清單連結；預選、顯示目前值與（僅衝突時）建議值、不預填、自動捲動（§3.5、§4.1、§4.2）；T14、T22b |
| S1 | 首頁衝突訊息太長 | **接受** | 短版（§4.4）；長理由移到設定頁說明；T25 限長 |
| S2 | 說明文字加「建議至少 4 倍」 | **接受** | §4.1；§0 試算表後註明 61 分鐘的陷阱；T22 |
| S3 | 各產線表格只列有本線設定的線 | **接受** | §4.1；下拉仍列全部（含未建模） |
| S4 | 殘留設定合成一個清單 | **接受** | §1.2、§4.1 |
| S5 | T9 掃描可拿掉或縮小 | **不接受（與視角一衝突，擇視角一）** | 三道結構保護擋不到「不傳門檻→預設 30」；改用 AST 掃描解決誤報／漏抓疑慮，並加掃描器自我測試（§3.1） |
| S6 | 已套用工作區版本的線，成功訊息本身寫明要重新驗證 | **接受** | §4.1；T23 |
| S7 | CSV line/global 的中文對照寫進匯出說明 | **接受** | §4.3 |

### 對帳：我漏的／我審錯的

- **審錯**：§3.4 原句「全系統值調到 ≤ 1 分鐘時第②關預告會顯示新版衝突訊息」——實際不會，會說成段外太短（視角二實測）。
- **審錯**：§5.2 讓 `diff` 在沒給 line 時退回全系統值，並以為只有 #7、#28 兩個呼叫端——漏了精靈建模卡，且退回機制本身就是假差異的來源（視角一）。
- **漏列呼叫端**：`demo.ingest_incidents`、`_build_scorecard`、`_settings_metrics`／`settings_list`、首頁 `overview` 的按鈕。
- **漏想**：「不傳門檻→預設 30」後門；M4 輪詢間改門檻；v1＋lines 不一致檔；`wiz-created` 缺 created_at；沒有 pid 的 bundle；`update_line` 可跳過版本檢查；P1-7 已裁決使「精靈不需輸入欄」的前提失效。
- **低估**：操作路徑——只寫文字路徑、沒有一步到位的入口；表格把所有線列出會淹沒重點。
- 以上修訂後的結論仍屬設計者自身產出，依 CLAUDE.md 審核獨立性規定，實作前若主代理認為修訂幅度屬承載性變更，應再派未接觸本推理的子代理複核（特別是 §5.2 快照線優先規則與 §8.1 改門檻即新段的語意）。
