# P0-1～P0-4 設計（修訂定稿）：資料存放、使用版本綁定、資料不見／損壞、搬移與備份工具

設計者：step1 設計子代理（唯讀，未改 repo）。日期 2026-10-06。分支 `fix/p0-2026-10`（a183377）。
狀態：**已經兩位獨立紅隊審查（資料完整性／現場與簡單性），本檔是逐條處理後的修訂版**；處理結果見檔尾「紅隊意見處理表」。
仍有 4 項需要使用者裁決或確認（§10），implementer 先照「建議」實作，並在回報中逐項列出，不得默默帶過。

證據：原設計列出的程式行段，加上本輪重讀的 `replay_workspace.py`（全檔）、`candidate_workspace.py:80-95`、
`assets.py:20-125`、`events.py:83-97`、`data_workspace.py:143-167,252-300,465-480`、`demo.py:740-830,895-930,960-1040`、
`frontend/demo_app.py:40-60,248-277,552-628,845-880,950-1000,1176-1240,1255-1300,1435-1456,1525-1535`、
`frontend/fleet.py:20-62`、`frontend/replay_workspace.py:165-190`、`frontend/workbench.py:92-110`、`runner.atomic_json_write`，
以及 `tests/test_replay_workspace.py:94-214`、`tests/test_workspace_recovery.py:66-80,336-381`。
實機現況引用紅隊的唯讀查證（見 §10 末），本設計者沒有再碰使用者資料。

---

## 0. 結論

| 問題 | 修法一句話 |
|---|---|
| P0-1 模型放 %TEMP% 被清 | 預設改成專案 `data/models`（與 `data/workspace` 同在 `.gitignore` 的 `data/` 底下）；環境變數覆寫不變；舊位置有資料時頁首提醒，不自動搬，並暫停新增產線（Q1 建議）。 |
| P0-2 綁定以絕對路徑為鍵 | **產線身分改成「製程代號＋建立時間」**，不看路徑。`replay_heads` 的 schema 不改，`namespace` 欄只當紀錄。不需要遷移、別名表或 rebind，讀取時也不寫任何東西。搬家、換電腦、從備份還原都會自動沿用原本的使用版本。 |
| P0-3 不見／損壞被當成空系統 | 兩邊各留一份「上次看過的身分集合」小檔（只增不減）。上次有、現在沒有＝資料不見或被換掉；讀不出來＝損壞。兩種情況都明講路徑，並暫停可能覆寫舊紀錄的動作。一條線出錯只影響那條線。 |
| P0-4 工具與中文名撞號 | 新模組 `python -m health_index.deploy.storage`，提供 `verify / backup / import-legacy / acknowledge` 四個指令。代號去重時，另外避開事件、工作區綁定、資料夾內模型檔用過的代號（仍用可重現的 `-2、-3`）。建模絕不覆寫已存在的 `.joblib`。 |

---

## 1. 新的預設存放位置（P0-1）

### 1.1 決定
- `MODELS_DIR` 預設 `<專案>/data/models`；`DATA_DIR` 預設 `<專案>/data/workspace`（不變）。
- 覆寫：`HEALTH_INDEX_MODELS_DIR`、`HEALTH_INDEX_DATA_DIR` 行為不變（有設就用；空字串視為未設，與現行 `or` 一致）。
- 預設值集中在 `src/health_index/deploy/storage.py` 的 `resolve_dirs(environ, project_root) -> (models_dir, data_dir, models_is_default)`；
  `demo_app.py:46-49` 改呼叫它，CLI 也用它。`_INCIDENTS`、`_REGISTRY`、`batch_analyses`（`demo_app.py:1530`）仍由 `_MODELS_DIR` 推得。
- `project_root`：demo_app 用自身 `__file__`（沿用現行慣例）；CLI 用 `Path(storage.__file__).resolve().parents[3]`，
  並檢查 `<root>/frontend/demo_app.py` 是否存在；不存在就要求使用者明確給 `--models-dir/--data-dir`，不猜。
- 所有路徑比對統一用 `os.path.normcase(os.path.realpath(p))`（`storage._norm`）。目前 demo_app 用 abspath、ReplayWorkspace 用 resolve，大小寫可能不一致。

### 1.2 理由
1. F3 已實際發生：`%TEMP%\health_index_demo_models` 被清，registry、incidents、模型檔全部消失。
2. 兩個目錄同在 `data/` 底下，備份、搬家、換電腦都只要處理「同一個 `data/` 資料夾」，降低只搬一半的機率。
3. `data/` 已在 `.gitignore`（已查證：`# 資料…不進版控` 下一行 `data/`）。`data/workspace` 本來就是 codex 慣例（Rule 11）。
4. 不受 Windows 帳號影響（B_6 的根因是 `tempfile.gettempdir()` 隨帳號改變）。

### 1.3 舊位置提醒（不自動搬）
- 舊位置清單由**呼叫端**算好傳入：`storage.default_legacy_dirs()` 回傳 `[<gettempdir()>/health_index_demo_models, ~/.health_index/models]`
  （第二項是否列入，見 §10 Q2）。`inspect()` 的 `legacy_dirs` 是**必填**參數、沒有預設值，測試不會吃到機器狀態。
- 只有 `models_is_default=True` 時才檢查。使用者自己指定了 MODELS_DIR，就尊重他的選擇。
- 「舊位置有資料」的判定：`registry.json` 可解析且 `processes` 非空，**或** `batch_analyses/` 內有任何檔案。
  另外還要「尚未處理」：`<MODELS_DIR>/IMPORTED_FROM.json` 沒有記錄同一來源，DATA_DIR manifest 的 `ignored_legacy` 也沒有記錄同一來源。
  「同一來源」＝正規化路徑相同，且來源指紋相同。指紋取 registry SHA256 與 batch_analyses 檔名＋大小清單。
- 等級：**阻擋 `registry_write`**（Q1 建議）。這種情況只有在 MODELS_DIR 還沒有 registry（新位置是空的）時才會成立。
- 頁首文字（兩層：第一層給主管看，第二層「工程師處理方式」可展開；指令一律用 `sys.executable` 組完整路徑）：
  > **在舊的預設位置找到模型資料，系統已暫停新增產線**
  > 新版改把模型存在 `{models_dir}`，不會自動搬移舊資料。請聯絡工程師處理，處理前請不要新增或重建產線。
  > ▸ 工程師處理方式：舊位置 `{path}`（{n} 條產線紀錄，其中 {k} 條使用中；{b} 份已存批次分析；最後更新 {t}）。
  > 要沿用：先關閉本程式，再執行 `"{sys.executable}" -m health_index.deploy.storage import-legacy`
  > 不使用舊資料：執行 `"{sys.executable}" -m health_index.deploy.storage acknowledge --ignore-legacy --yes`

---

## 2. 使用版本（replay_heads）的身分（P0-2）——**改採「代號＋建立時間」，不再引入 registry_id**

### 2.1 為何改（Rule 7 擇一）
原設計做法：在 registry 寫入 `registry_id`，路徑鍵經別名表遷移，另提供 rebind。紅隊 2 的做法：產線身分＝（代號, `created_at`），路徑只當紀錄。**採紅隊 2 的做法。**
- 原設計會出 bug 的地方全部來自「路徑鍵 → 新鍵」遷移，例如紅隊 1 指出的這些：同路徑升級「全部相符才搬」造成的死路、kept_unmatched 永不重試、
  head／guard 漏套 canon、還原升級前的 registry 位元組後退版、manifest 在升級時誤判被換掉。新做法沒有遷移步驟，這些問題就不存在。
- `registry_id` 能多擋下的情境，只有「兩份**獨立**登錄恰好有相同代號，而且建立時間相同到秒（含時區）」。現場只有**複本**會這樣。
  而「搬家」本身就等於「複製到新位置再刪掉原處」，系統無法、也不應該區分兩者。所以 P0-2「搬家不退版」在邏輯上就要求複本共用綁定，原設計也已接受這個副作用。
  我找不到「代號＋建立時間會判錯、registry_id 能判對」的實際現場情境，因此依 Rule 2 不加 registry_id。
- 代價：codex 測試 `test_first_activation_rejects_recreated_process_or_another_registry` 的前半段（另一路徑的位元組複本被拒）語意會翻轉 → §10 Q3。

### 2.2 定義
- **產線身分**：`same(a, b) := a['id'] == b['id'] and a['created_at'] == b['created_at']`。
  `replay_workspace.py` 共 7 處以 dict 全等比較身分的地方全部改用 `_same`：第 86、198、216、221、224、242 行，以及 `history()` 第 189–190 行的過濾。
- 封存紀錄（驗證報告 `process_identity`、binding `process`、change_plan `process`、M1 報告 `model.process_identity`）**一律不改寫**。
  新紀錄照舊寫入 `namespace`（路徑鍵），只當鑑識資訊。`data_workspace.read_model_catalog` 不改。
- `_created_at(registry, pid)`：讀 registry，找出 `id==pid` 的製程（**包含已軟刪**），回傳 `created_at`；pid 不在登錄裡就回 None。
  讀不到（找不到檔、JSON 壞、型別錯）時拋 `ValueError('製程登錄無法核對：…')`，沿用第 42 行的訊息格式，
  讓既有測試 `test_registry_reuse_and_missing_files_do_not_rebind` 的 `match='登錄'` 仍成立。
- **已釋放的列**：DATA_DIR 的 `catalog.sqlite3` 新增一張表（additive）：
  `replay_head_released(namespace TEXT, process_id TEXT, binding_id TEXT, released_at TEXT, reason TEXT, PRIMARY KEY(namespace, process_id, binding_id))`。
  **只有 `acknowledge` 工具會建立、寫入這張表**；ReplayWorkspace 不建表，查詢前先確認表存在，不存在就視為沒有已釋放的列。

### 2.3 決定使用版本（純函數 `resolve_head(rows, bindings, pid, created_at, released)`，ReplayWorkspace 與 storage 共用）
1. `rows`＝`replay_heads` 中 `process_id=pid` 的所有列（不分 namespace），先扣掉已釋放的列。沒有列 → `None`（**不讀 registry**）。
2. 有列時才取 `created_at = _created_at(registry, pid)`：
   - registry 讀不到 → 拋錯（fail loud，這條線不得退回 v1）。
   - pid 不在登錄 → 拋 `ValueError('製程登錄裡找不到這條線（{pid}）；工作區記有它的使用版本 r{n}。')`。
     這個情況只會發生在畫面還留著舊狀態，或登錄被換掉時。拋錯能讓呼叫端走「已綁定」路徑，不會開舊版事件。
3. 逐列讀 binding 封存紀錄（`self.binding(id)` 會驗摘要）：
   - 讀不到 → 拋 `ValueError('使用版本紀錄無法讀取（{namespace}）：…')`。身分不明的列不能默默略過，因為它可能正是目前的版本。
   - `process.id==pid` 且 `process.created_at==created_at` 的列＝候選。
4. 沒有候選 → `None`。這條線是另一次建立（例如同名重建），沒有任何使用版本，乾淨地顯示「待建模」。
5. 只有一個候選 → 它就是使用版本。
6. 多個候選（**只有舊版程式「搬家後重新啟用」才會留下這種資料；新程式不會產生**）：
   若某個候選沿 `previous_id` 往回追，能經過其他所有候選，它就是使用版本。這是結構判定，不看時鐘。
   否則判定為**分岔**：拋 `HeadForked(ValueError)`，訊息列出每個候選的 namespace、r 幾、切換時間，
   並附處理指令：`verify` 查看後，用 `acknowledge --release-head "<namespace>|<pid>" --yes` 指定不再使用的那一筆。不猜。

`head(registry, pid)` 回傳 `dict(row)`，欄位與現在相同，所以既有測試的 `head(...) == old_head` 仍成立。
`history(registry, pid)` 回傳 index 的 `process_id==pid` 且封存紀錄身分相符的所有 binding，依 revision 由大到小排序。

### 2.4 寫入
- `commit_change`：在 `BEGIN IMMEDIATE` 內用同一套 `resolve_head` 重查（以本連線 SELECT 列；binding 檔由其他連線唯讀讀取。
  紅隊已實測：持有 RESERVED 時，另一個連線讀取不受影響）。`actual`、`previous_id` 比對都以解出的使用版本為準。
  - 已有使用版本 → `INSERT OR REPLACE` 寫回**那一列的 namespace**。這樣同一條線永遠只有一列，搬家後也不會在新路徑另開一列。
  - 沒有使用版本 → namespace＝目前 registry 的路徑鍵。若這個主鍵已被**另一個身分**（舊的那次建立）佔用，
    改用 `路徑鍵 + '#' + created_at`，不覆寫舊列。
  - 解析拋錯（分岔、登錄讀不到）→ 本次不切換，訊息即上述文字。
- `legacy_write_guard`：先在交易外算好 `created_at`（只讀檔），再開 `BEGIN IMMEDIATE`，在交易內解析。
  `yield head is None`；解析拋任何 `ValueError` 時 `yield False`，不寫舊版事件，由呼叫端顯示使用版本無法讀取。
- `asset()`：把 `head()` 移進 try；拋錯時回 `data_unavailable`，`workspace_error`＝訊息，`version_label='工作區（無法判斷）· 離線回播'`。
- `prepare_change`：不需另外改，它本來就呼叫 `head()`，分岔時會自然拋錯並給出處理方式。
- `validate()` 的 `_begin` 輸入仍含 `namespace`。搬家前後用同一個 request_id 重試，會被判成「內容已變更」。這屬於 fail-loud、可以接受（§9 風險 4）。

### 2.5 其他受影響點
- `demo.assets_overview` 第 993–1006 行（直接查 `replay_heads` 並整頁 raise）**整段刪除**，改由 §3 的 `storage` 結果處理（§3.5）。
- `demo_app._workspace_head`：捕捉 `ValueError` 時回 `{'unresolved': str(exc)}`（真值）。
  這樣呼叫端一律走「已綁定」路徑，不會落到舊版評分或開事件，最後由 `_workspace_result` 的 `current()` 顯示錯誤說明。
- 新增 `ReplayWorkspace.all_head_process_ids()`（不分 namespace，含已釋放的列），供 §5 保留代號使用。

---

## 3. 找不到或損壞時的狀態機（P0-3）

### 3.1 「上次看過的」manifest（只增不減；存身分集合，不存計數）
理由：計數在 path→id 升級、軟刪、被換成更大的另一份登錄時都會誤判（紅隊 1）。改存集合，判定式變成「上次的集合 ⊄ 目前的集合」，結果是確定的。

`<DATA_DIR>/storage_manifest.json`
```json
{"schema_version": 1, "workspace_id": "<uuid4 hex>",
 "registry": {"models_dir": "<_norm 後路徑>",
              "processes": [["tep", "2026-09-01T10:00:00+08:00"], ...],
              "models": ["tep__v1", ...],
              "incidents": {"count": 3, "max_id": 3},
              "updated_at": "..."},
 "ignored_legacy": [{"path": "...", "fingerprint": "...", "at": "..."}],
 "acknowledged": [{"at": "...", "previous": {...}, "released_heads": [...]}]}
```
`<MODELS_DIR>/storage_manifest.json`
```json
{"schema_version": 1,
 "last_workspace": {"workspace_id": "...", "data_dir": "..."},
 "workspaces": {"<workspace_id>": {"data_dir": "...", "bound": [["tep", "<created_at>", 2], ...], "updated_at": "..."}}}
```
- `processes`／`models` 取 registry **原始 list（含已軟刪）**。只要資料不是被換掉或遺失，這兩個集合永遠不會變小。
- `bound`＝目前 DATA_DIR 中解得出使用版本的（pid, created_at, revision）。`workspaces[wid]` 只在 `bound` 非空時才建立。

**寫入 `storage.remember(ctx, st)`**（`st`＝同一次 `inspect` 的結果）：
- 出現以下任一代碼就**整個不寫**：`registry_corrupt / registry_missing / registry_replaced / incidents_corrupt / incidents_missing`。
  `legacy_pending`、`workspace_orphans`、`workspace_moved` 不擋 remember。
- 只做聯集或取大值：processes／models 取聯集；incidents 的 count／max_id 取大值；`models_dir` 若不同就**更新成目前路徑**（集合檢查已通過，代表是同一份登錄搬家）。
  `bound` 取聯集，同一條線取較大的 revision。
- `last_workspace`：不存在才寫，或 workspace_id 相同時更新路徑。**workspace_id 不同時不改**，只能由 `acknowledge` 改。
- 寫入順序固定：**先寫 DATA_DIR manifest**（產生 workspace_id），**再寫 MODELS_DIR manifest**。用 `runner.atomic_json_write`。
- 沒有東西可記時不寫、不建資料夾：processes 為空、沒有事件、沒有使用版本。
- 呼叫點：`assets_overview(..., workspace_dir=...)` 結尾（首頁、產線總覽刷新時）、`_np_create` 成功後、精靈建模成功後。

### 3.2 判定 `storage.inspect(ctx) -> StorageState`（**純讀**）
`ctx = StorageContext(models_dir, data_dir, registry_path, incidents_path, models_is_default, legacy_dirs)`，全部必填。
**純讀的規定**：不建構任何 Workspace 類別、不呼叫 `head()`。SQLite 一律用 `sqlite3.connect(f'file:{db.as_posix()}?mode=ro', uri=True)` 開啟，
db 不存在就當成沒有資料，不建檔。表不存在（舊工作區沒有 `replay_heads`）也當成沒有資料。不建資料夾、不寫 manifest。
binding 身分讀取方式：`candidate_records` 的 index → `artifacts/` 封存檔 → `process`，再套用 §2.3 的 `resolve_head`。

| 代碼 | 條件（確定性） | 等級 | 擋哪些動作 |
|---|---|---|---|
| `fresh` | 以下皆不成立，且 registry 不存在 | 正常 | 無 |
| `registry_corrupt` | registry 存在，但 JSON 解析失敗、不是 dict，或 `processes`／`models`／`audit` 不是 list | 阻擋 | registry_write、commit_binding、open_incident |
| `registry_missing` | registry 不存在，而且：DATA_DIR manifest 的 processes 非空（**不論上次在哪個 models_dir**），或 DATA_DIR 有任何未釋放的 head，或 MODELS_DIR manifest 存在且非空 | 阻擋 | 同上 |
| `registry_replaced` | registry 可讀，但 DATA_DIR manifest 的 processes ⊄ 目前 processes，或 models ⊄ 目前 models | 阻擋 | 同上 |
| `legacy_pending` | 預設位置、目前 registry 不存在或 processes 為空、舊位置有尚未處理的資料（§1.3） | 阻擋（Q1） | registry_write |
| `incidents_corrupt` | incidents.json 存在，但解析失敗或不是 list | 阻擋事件 | open_incident；認領／關閉本來就會因 `_load` 拋錯而失敗 |
| `incidents_missing` | manifest 記錄的 `count>0`，而且（檔案不存在，或件數 < count，或最大編號 < max_id） | 阻擋事件 | open_incident |
| `workspace_moved` | MODELS_DIR manifest 某個 `workspaces[*].bound` 的（pid, created_at, rev），其製程仍是目前登錄中未刪的線，而目前 DATA_DIR 對該線解出的 revision < rev 或沒有使用版本 → **逐線**（L2）；`last_workspace.workspace_id` 與目前 DATA_DIR 的 workspace_id 不同、但沒有受影響的線 → 只提醒 | 逐線阻擋／提醒 | 受影響的 pid：commit_binding、open_incident；畫面不顯示分數 |
| `workspace_orphans` | DATA_DIR 有未釋放的 head，但它的（pid, created_at）不屬於目前登錄的任何製程（包含已刪） | 提醒 | 無（身分比對已確保不會套用到別的線） |
| `ok` | 以上皆非 | 正常 | 無 |

- 多個代碼可以同時成立（例如 B_1：`registry_missing`＋`incidents_missing`），全部列出，不擇一。
- `registry_replaced` 的子型別：目前集合 ⊂ 上次集合 → 「比上次少了 {N} 條產線／{M} 個模型版本，可能是還原到較舊的備份」；其他情況 → 「和上次不是同一份登錄（上次的 {清單} 不在這份裡）」。
- `registry_missing` 的文字一律寫出 manifest 記錄的上次 `models_dir`。若和目前不同，加上「目前程式指向 `{models_dir}`」。這是 B_6／指錯資料夾的變體。

### 3.3 寫入擋板
`storage.require_writable(ctx, action, *, process_id=None)`：內部呼叫 `inspect`，遇到阻擋代碼就拋 `StorageBlocked(ValueError)`，訊息即 §3.4 的第一層文字。共 5 個呼叫點（Rule 3）：
1. `demo_app._np_create`（1263 行前）：`registry_write`。
2. 精靈建模 callback（`demo_app.py:845` 的 try 開頭，涵蓋第 853 行建製程與 854 行建模）：`registry_write`。
3. `demo_app._run`：
   (a) 第 954 行 `_workspace_head` 判斷之後，若 `st.lines` 有這個 pid（L2）→ 回傳 notice，**不顯示舊模型 v1 的結果**；
   (b) **第 958 行 `IncidentStore` 之前**（因為第 960 行的 `unseen_windows` 已經會 `_load`）：`open_incident, process_id=pid`。
   被擋時跳過 958–990 整個事件區塊（`legacy_write_guard` 仍會執行，用來判斷 `may_write`，但區塊內不寫），評分畫面照常顯示並加上提醒。
4. `frontend/replay_workspace.py` 的 `commit`（303 行前）：`commit_binding, process_id=pid`。
5. `reserved` 計算（§5）在事件檔讀不到時拋錯 → 新增產線失敗，並說明原因。

兩層底線（與擋板無關，永遠生效）：
- `AssetStore._load`：`FileNotFoundError` → 空登錄（第一次啟動語意不變）。`JSONDecodeError`、不是 dict、`processes/models/audit` 型別不對 →
  拋 `RegistryUnreadable(ValueError)`，訊息「製程登錄檔無法讀取（可能損壞），未做任何更動：{path}（{細節}）」。所有寫入都先 `_load`，所以損壞時不可能被覆寫。
- `IncidentStore._load`：`FileNotFoundError` → `[]`（不變）。`JSONDecodeError`、不是 list → 拋 `IncidentsUnreadable(ValueError)`，訊息格式相同。

### 3.4 畫面文字（兩層；首頁、產線總覽、設定頁、事件頁共用 `wb.storage_notices(st)`，放在頁首）
第一層給主管看，白話、不出現檔名或環境變數；第二層放在 `html.Details("工程師處理方式")` 裡，寫路徑與完整指令。
指令一律用 `storage.cli(cmd)` 組字串：`f'"{sys.executable}" -m health_index.deploy.storage {cmd}'`。

| 代碼 | 第一層（主管） | 第二層（工程師） |
|---|---|---|
| registry_missing | **找不到原本的模型資料，系統已暫停新增與建模。** 請聯絡工程師，不要重新建立產線。 | 上次（{t}）模型資料在 `{上次 models_dir}`，有 {N} 條產線、{M} 個模型版本；目前程式指向 `{models_dir}`，那裡沒有 `registry.json`。工作區記有使用版本的產線代號：{pids}。① 資料夾被搬走：把整個資料夾放回原處，或設定 `HEALTH_INDEX_MODELS_DIR` 指到新位置後重新啟動；② 有備份：關閉程式後執行 `{cli('verify <備份.zip>')}`，確認後解壓放回；③ 確定不要舊資料：`{cli('acknowledge --yes')}` |
| registry_corrupt | **模型資料檔損壞，系統已暫停新增、建模與刪除。** 請聯絡工程師。 | `{path}` 無法讀取（{細節}），系統沒有更動它。請關閉程式並從備份還原這個檔案；可先執行 `{cli('verify')}` |
| registry_replaced（較舊） | **模型資料比上次少了 {N} 條產線，可能是還原到較舊的備份；系統已暫停新增與建模。** | 少了：{清單}。若放錯備份，請放回較新的版本；確定要用這份，執行 `{cli('acknowledge --yes')}` |
| registry_replaced（不同） | **目前的模型資料和上次不是同一份，系統已暫停新增與建模。** | 上次的 {清單} 不在 `{models_dir}` 的登錄中…（同上） |
| incidents_missing | **找不到原本的事件紀錄，未結事件數暫時無法確認；系統先不開新事件。** | `{path}` 上次有 {n} 件（最大編號 INC-{k:04d}），現在{找不到檔案／只有 {cur} 件}。請從備份還原 `incidents.json` |
| incidents_corrupt | **事件紀錄檔損壞，未結事件無法確認；系統不會開新事件。** 產線狀態照常顯示。 | `{path}` 無法讀取（{細節}），系統沒有更動它。請從備份還原 |
| workspace_moved（逐線） | **有 {k} 條產線找不到上次使用的版本紀錄，這些產線暫不顯示分數。** | 上次的資料工作區在 `{上次 data_dir}`，目前是 `{data_dir}`。請把 `HEALTH_INDEX_DATA_DIR` 指回原處，或放回備份後重新啟動；確定不再使用：`{cli('acknowledge --yes')}` |
| workspace_moved（提醒） | 目前的資料工作區不是上次那一份，以前上傳的資料與報告可能在別處。 | 上次在 `{上次 data_dir}`；確認無誤後執行 `{cli('acknowledge --yes')}` 可消除這則提醒 |
| workspace_orphans | 資料工作區有 {k} 筆使用版本紀錄不屬於目前任何產線（不影響目前顯示）。 | 代號：{pid（r n）…}。若是登錄被換掉，請先處理；確定不再需要：`{cli('acknowledge --yes')}`（只標記，不刪除紀錄） |
| legacy_pending | 見 §1.3 | 見 §1.3 |

逐線文字（產線列「建議下一步」欄與產線明細；狀態一律「無法判斷」，健康度顯示「尚無有效分數」）：
- L2（workspace_moved）：「這條線上次使用工作區 r{n}（紀錄在 `{上次 data_dir}`）；目前的資料工作區找不到這筆紀錄，所以暫不顯示分數，也不會改用舊模型。」
- L3（分岔，`HeadForked`）：「這條線在 {k} 個位置各有一份使用版本紀錄（{ns1} r{a}，{t1}；{ns2} r{b}，{t2}），無法判斷哪一份是目前版本，所以暫不顯示分數。請工程師處理。」
- L4（封存證據或 binding 壞掉、登錄找不到這條線）：沿用現行 `workspace_error` 文字。

事件頁：`incidents_corrupt`／`incidents_missing` 時用上表文字取代清單，**不得顯示「目前沒有符合條件的事件」**。
registry 讀不到時事件照常列出，產線名稱欄改顯示代號，並加一行「模型資料目前無法讀取，產線名稱以代號顯示」。

### 3.5 一條線壞掉不得拖垮整頁
`demo.assets_overview(..., workspace_dir=None, storage_ctx=None)`：
- `workspace_dir` 為 None：完全照舊（既有測試語意）。
- 有給 `workspace_dir`：`storage_ctx` 沒給時，用 `models_is_default=False, legacy_dirs=()` 自建。
  1. `st = storage.inspect(ctx)`，放在 `overview["storage"]`；最後若可以就呼叫 `storage.remember(ctx, st)`。
  2. registry 讀不到（corrupt）→ `assets=[]`，**不拋錯**。registry 不存在時本來就是空的。
     workbench 看到 `storage` 有阻擋代碼時，**不顯示**「還沒有可監看的製程」和新增引導，改顯示 §3.4 的文字。
  3. 每條線的 `workspace.asset()`、`_score_current()` 各自 try，錯誤只寫在該線的 `workspace_error`。
  4. `st.lines` 裡有標記的線：不呼叫 `_score_current`（不得退回舊模型），直接 `data_unavailable`＋L2 文字。
  5. 事件計數：`inc_store.list()` 只讀一次並 try。失敗時每條線的 `active_incidents=None`，`overview["incidents_error"]`＝訊息，`status_summary` 的「未結事件」顯示「無法確認」。
  6. `plant_status` 計算不變（`data_unavailable` 本來就有）。
- `fleet.line_detail_data`：`workspace.head()` 包進既有 try（拋錯 → `workspace_error`）。L2 的線回傳 `workspace_error`＝L2 文字，不做舊版評分。
  `_fleet_metrics` 頁首加上同一個 `wb.storage_notices`。

### 3.6 讀取點清單（registry／incidents 讀不到時每一處的行為；不接受「沒列到」）
| 位置 | 現況 | 修改後 |
|---|---|---|
| demo_app:257 首頁 | try → 通用 notice | assets_overview 不拋錯；頁首 storage_notices |
| demo_app:269 設定頁 | try → notice(str(exc)) | 頁首 storage_notices；有阻擋代碼時隱藏新增表單，`except` 改用 storage_notices 呈現 |
| demo_app:557 `_registered_process_active` | 抓 ValueError → False | 不變（RegistryUnreadable 是 ValueError，結果視為未啟用，fail-safe） |
| demo_app:598-606、620-628（點產線、設定頁建模按鈕） | 無 try | 加 `except ValueError: return no_update…`。registry 讀不到時總覽本來就沒有產線可點，這只是競態下的保底 |
| demo_app:845-857 精靈建模 | try → 「建模失敗：{e}」 | 不變；訊息即擋板或 RegistryUnreadable 的文字 |
| demo_app:954、958-990 `_run` | 無 try | §3.3 第 3 點 |
| demo_app:1183-1184 事件頁 | try → 通用 notice | §3.4 事件頁規則；名稱查詢另外包 try |
| demo_app:1201-1212 認領／關閉 | try → notice(str(exc)) | 不變（訊息含「未做任何更動」） |
| demo_app:1220 匯出事件 CSV | 無 try | `except ValueError: return no_update` |
| demo_app:1231、1297 `_workspace_head` | 無 try | 由 §2.5 的 `_workspace_head` 吞錯回真值處理 |
| demo_app:1293 歷史頁 | try → 「載入歷史失敗」 | 不變 |
| demo_app:1439 事件篩選名稱 | 只抓 KeyError | 改抓 `(KeyError, ValueError)` → 顯示代號 |
| demo_app:1451-1452 事件證據 | try | 不變 |
| fleet:242 產線總覽 | assets_overview | 同首頁 |
| fleet:264 產線明細 | try → 降級文字 | 不變（head／model_history 拋錯都會被接住） |
| frontend/replay_workspace.py:181 製程下拉 | 無 try | `except ValueError` → 選項只剩一個 `disabled` 的「模型資料無法讀取」 |
| frontend/data_workspace.py（read_model_catalog） | 已 try | 不變 |
| demo.event_overview／ingest_incidents | 拋錯 | 不變（CLI／測試路徑 fail loud） |

---

## 4. 同名重建（B_1s／B_1r）怎麼走出死路
- 身分包含建立時間，同名重建一定是不同的線 → 舊綁定、舊驗證報告都不會套到新線上，新線是乾淨的「待建模」。§3 的阻擋代碼會先擋住「在資料不見的狀態下重建」。
- 使用者用 `acknowledge --yes` 確認放棄舊資料後：manifest 重設為目前實況，舊的孤兒使用版本列寫入 `replay_head_released`
  （只標記，**不刪除任何列或封存紀錄**），`registry_missing` 和 `workspace_orphans` 就不再出現。
- 新線拿到的代號會避開舊代號（§5），事件也不會混在一起。

---

## 5. 代號撞號與模型檔覆寫（P0-4 後半）
- `assets._slug` **不改**（純中文名稱仍退回資料集名稱；不加隨機碼，代號可重現。紅隊 2 建議）。
- `AssetStore.create_process(..., reserved: Iterable[str] = ())`：`existing = {全部製程 id（含已刪）} | set(reserved)`，原本的 `-2、-3` 迴圈不變。
- `storage.reserved_ids(ctx)`：以下四項的聯集——
  事件裡出現過的所有 `product`（事件檔讀不到就拋錯，§3.3 第 5 點）、
  DATA_DIR 所有 head 的 process_id（唯讀連線；含已釋放的列）、
  MODELS_DIR 內所有 `*__v*.joblib` 檔名取 `__v` 前的部分、
  `batch_analyses` 不涉及代號，不列入。
  `demo.create_process(..., reserved=...)` 由 demo_app 的兩個建立點傳入。
- `demo.build_model_for_process`：第 920 行 `save` 之前，若目標 `.joblib` 已存在 → 回傳 `saved=False, block_reason='artifact_exists'`，
  訊息為「模型檔 `{stem}.joblib` 已存在（不屬於目前登錄），為避免覆蓋舊模型，本次未建立。請工程師執行 verify 查看，把該檔移到別處（不要刪除）後重試。」
  **絕不覆寫。** 精靈對 `artifact_exists` 顯示這段原因，不顯示「波動太大」。
- 既有測試 `test_id_slug_from_chinese_name_and_dedup` 只檢查「不同」和「ASCII」，仍成立。

---

## 6. 工具（P0-4）：`python -m health_index.deploy.storage`
模組 `src/health_index/deploy/storage.py`，同時放 §1 `resolve_dirs`、§3 `inspect/remember/require_writable/reserved_ids`、§2.3 的唯讀 head 解析。
執行方式：`.\.venv\Scripts\python.exe -m health_index.deploy.storage <指令>`。venv 已用 editable 安裝，**不需要設 PYTHONPATH**（紅隊 2 已查證 `.pth`）。
畫面上的指令一律用 `sys.executable` 組成。共通參數 `--models-dir`、`--data-dir`；沒給就用 `resolve_dirs`。
輸出全部是中文白話，每行以「[正常]／[問題]／[提醒]」開頭；有問題時結束碼 1。**沒有任何指令會刪除或搬走來源資料。**
所有讀取都是唯讀：SQLite 用 `mode=ro`，不建立不存在的路徑。

| 指令 | 行為 |
|---|---|
| `verify [<備份.zip>]` | 不給參數：檢查目前資料，並附上 §3 的判定、兩個資料夾位置、身分集合摘要、舊位置狀態（取代原本的 `status`）。給 zip：先拒絕帶絕對路徑或 `..` 的成員（zip-slip），再解到暫存目錄檢查。檢查項目：backup_manifest 每個檔的 SHA256 相符、沒有多或少的檔；registry 與 incidents 可解析；registry 裡**每個模型（含已軟刪）**的 `.joblib` 是否存在（缺的列出檔名，不補造）；**資料夾裡沒有被登錄引用的 `.joblib`**（列出，不動）；`PRAGMA integrity_check`；catalog 每筆索引指向的封存檔存在且摘要相符；每個 head 指到存在的 binding；每條線的使用版本解析結果（分岔、讀不到）；孤兒列與已釋放的列；batch_analyses 檔數。 |
| `backup [--out <資料夾>]` | 先探測 `127.0.0.1:{HEALTH_INDEX_PORT 或 8051}`，有人監聽就拒絕（「程式似乎仍在執行，請先關閉」）；`catalog.sqlite3-journal`／`-wal` 存在也拒絕。**工具無法確認程式已停止（NOT VERIFIED），停機由操作者負責**，輸出會明講這一點。複製順序：① SQLite 用 `Connection.backup` 從唯讀連線取一致副本；② `artifacts/` 等其餘 DATA_DIR 檔；③ MODELS_DIR：先 `registry.json`、`incidents.json`、`storage_manifest.json`，再 `*.joblib` 與 `batch_analyses/`。封存流程是先寫檔再寫索引，照這個順序，索引指到的檔一定在。MODELS_DIR 與 artifacts 在複製前後各算一次 SHA256，不一致就中止，不留下半個 zip。排除 `*.tmp`。產出 `health_index_backup_<YYYYmmdd-HHMMSS>.zip`（預設放在 `<專案>/data/backups/`），內含 `models/…`、`workspace/…`、`backup_manifest.json`（時間、來源路徑、workspace_id、身分集合摘要、每個檔的相對路徑／大小／SHA256）。先寫暫存檔，自我 verify 通過後才改名；目標已存在就拒絕。 |
| `import-legacy [--from <舊資料夾>] [--dry-run]` | 來源預設是 §1.3 舊位置中有資料的那一個；有兩個以上時列出並要求 `--from`，不猜。目標＝目前 MODELS_DIR，不可等於來源。**先完整規劃再動手**：目標已有 `registry.json` 且內容不同 → 全部不做並說明；其他同名但內容不同的檔 → 列為衝突、不覆寫、結束碼 1；內容相同 → 略過（可重入）。範圍包含 `batch_analyses/` 整棵子樹；排除 `storage_manifest.json`、`IMPORTED_FROM.json`、`*.tmp`。每個檔先寫成同資料夾的暫存檔並核對 SHA256，再用 `os.link(暫存, 目標)` 落地（目標已存在會 `FileExistsError`，絕不覆寫），最後刪掉暫存。若檔案系統不支援 hard link，改用 `open(目標, 'xb')` 串流寫入。來源前後的 SHA256 不變。完成後寫 `<MODELS_DIR>/IMPORTED_FROM.json`（來源、指紋、時間、每檔摘要），並列出缺檔與孤兒檔（同 verify）。 |
| `acknowledge [--ignore-legacy] [--release-head "<namespace>|<pid>" ...] --yes` | 沒有 `--yes`：只印出「將重設或放棄追蹤的內容」，不做任何事。有 `--yes`：DATA_DIR manifest 的 registry 項改成目前實況（registry 不存在就清空），舊值存進 `acknowledged`；目前所有孤兒 head 寫進 `replay_head_released`（reason=`acknowledge`）；MODELS_DIR manifest 移除目前以外的 workspace 項，`last_workspace` 改成目前這一個；`--ignore-legacy` 記錄舊位置路徑與指紋；`--release-head` 釋放指定的一列（必須存在，用來解分岔）。**不刪除任何資料檔或 SQLite 列。** |

不做 `restore` 指令。還原步驟：關閉程式 → `verify <zip>` → 解壓到原位置或空資料夾 → 必要時設環境變數。新的身分規則下，放到別的路徑也不會退版。不做 `rebind`、`ensure-id`、`status`。

輸出範例（以合成情境說明，非實機）：
```
[正常] 來源：C:\…\old_models（未更動）
[正常] 目標：D:\…\data\models
[正常] 9 個檔案都已在目標且內容相同，這次沒有複製任何檔案。
[提醒] 登錄記載的模型檔 line-a__v2.joblib 在來源就不存在，未補造；該版本在新位置一樣無法使用。
[提醒] 來源有未被登錄引用的模型檔 line-b__v2.joblib，已照原樣複製；之後若重建 line-b，系統會拒絕覆寫它。
```

---

## 7. 測試隔離（`tests/conftest.py`，新檔）
```python
"""WHY: 預設 MODELS_DIR 改到專案 data/models 之後，任何 import frontend.demo_app 的測試若沒設環境變數，
就會把模型、事件、manifest 寫進使用者的真實資料夾。conftest 在收集任何測試模組之前強制指到暫存目錄。"""
import atexit, os, shutil, tempfile
_ROOT = tempfile.mkdtemp(prefix="health_index_pytest_")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(_ROOT, "models")   # 強制覆寫，不用 setdefault
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(_ROOT, "workspace")  # 開發者 shell 指向真實資料也不能被測試寫入
atexit.register(shutil.rmtree, _ROOT, True)
```
- 必須放在模組頂層。demo_app 第一次 import 時，就把路徑固化進 `_dw.register`／`_fleet.register`／`_bq.register` 的閉包，事後 monkeypatch 改不到。
- 再加一個 session 範圍的 autouse fixture：開始時記下專案 `data/models`、`data/workspace` 的檔案清單與 mtime（**只讀**），
  結束時比對；有變動就讓 session 失敗（T2b）。佐證：紅隊在 `%TEMP%\health_index_demo_models\batch_analyses` 看到當天被碰過，main_findings 也記錄 catalog 曾被 import 副作用碰過。
- 測試中 MODELS_DIR 屬於「有指定」，舊位置檢查自動關閉；要測舊位置的測試明確傳 `legacy_dirs=[tmp]`。
- 子行程測試（`test_workspace_recovery`、`test_direct_ui_startup`）會繼承或自設環境變數，不受影響。

---

## 8. 要補的測試（紅→綠；WHY＝這條不成立時，會漏掉哪個真實失敗）
新檔：`tests/test_storage_safety.py`（主體）、`tests/test_storage_tool.py`（CLI）、`tests/test_storage_ui.py`（callback 參數化）。
另外少量加在 `tests/test_assets.py`、`tests/test_replay_workspace.py`。夾具沿用 `test_replay_workspace.ready` 的綁定流程。

| # | 測試 | 對應 | WHY |
|---|---|---|---|
| T1 | `resolve_dirs`：未設環境變數、TEMP 改成任意值時，模型目錄都是 `<專案>/data/models`；有設時照用 | P0-1、B_6 | 預設跟著 %TEMP% 走時，系統清理（F3 已發生）或換帳號就會看到空系統 |
| T2 | 測試期間 `demo_app._MODELS_DIR/_DATA_DIR` 在 pytest 暫存根下，不等於專案 `data/*`，也不是任何舊位置 | 隔離 | 隔離失效時，跑測試就會改寫真實資料，而且沒有任何測試會紅 |
| T2b | session 結束時，專案 `data/models`、`data/workspace` 的檔案清單與 mtime 沒有變 | 隔離 | 有 import 副作用碰過真實 catalog 的前例 |
| T3 | 已套用 r1 後，**只把 MODELS_DIR 複製到新路徑**並只用新路徑：`head/current/history`、首頁都是工作區 r1，回退預覽可做；在新路徑 commit 一次 → rev2 寫回**原本那一列**（`replay_heads` 仍只有 1 列），`previous_id` 為 r1，5 秒內完成 | B_4、F4 | 綁定若仍依路徑，搬資料夾後甲線會靜默退回 v1，燈號由綠變紅，看起來像真的異常 |
| T4 | MODELS_DIR＋DATA_DIR 一起搬：同 T3，事件數不變，`inspect` 為 ok，manifest 路徑更新 | B_3 | 整組搬家（換電腦）是實際用途 |
| T5 | 套用 r1 後，把 registry.json 換回**套用前的位元組**（同一次建立）：仍是 r1。另一種：換成少一條線的舊備份 → `registry_replaced`（較舊備份文字），`acknowledge --yes` 後恢復 ok | 還原不退版、不誤報 | 「照文件從備份還原」若反而退版或永遠被擋，就破壞了唯一安全的路 |
| T6 | 人工造出舊版程式留下的分岔（同一身分、兩個 namespace、兩條互不相連的鏈）：該線「無法判斷」並列出兩個路徑，**不是** v1；`prepare_change` 被拒；`legacy_write_guard` 給 False；`acknowledge --release-head` 後恢復成另一條鏈，而且兩列都還在 | 舊資料分岔 | 不能靠時鐘猜；也不能沒有出路 |
| T7 | 同名重建（created_at 不同）：舊報告在新線預覽被拒（`身分`）、新線 head 為 None、首頁「待建模」。同一份登錄的位元組複本放在另一路徑：**可以**使用同一份報告與使用版本（Q3） | 身分規則 | 重建的線不得借用舊證據；搬家（＝複本）必須沿用 |
| T8 | B_1：已記住狀態後清空 MODELS_DIR（DATA_DIR 有綁定）→ `assets_overview` 不拋錯；`registry_missing` 含原路徑與 pids；首頁不出現「還沒有可監看的製程」；`require_writable('registry_write')` 拋錯，且 registry 檔沒有被建立 | B_1 | B_1 原本整頁打不開，照指示新增還會走進死路 |
| T9 | U_1：同 T8 但沒有綁定 → `registry_missing`＋`incidents_missing`；事件頁顯示「找不到原本的事件紀錄」，不是「目前沒有符合條件的事件」 | U_1 | 外觀和首次安裝一樣，未結事件無聲歸零 |
| T10 | 全新空路徑：`fresh`；`require_writable` 不擋；**`inspect` 執行後 models_dir、data_dir 都還不存在，也沒有任何 manifest 或 sqlite 檔**；CLI `verify --data-dir <不存在的路徑>` 執行後該路徑仍不存在 | 不誤擋、不亂建 | 檢查動作若會建出空工作區，打錯路徑時就會在錯的位置留下東西，之後的判定也會失真 |
| T11 | registry 截半：頁首顯示損壞（兩層文字）；`create_process` 拋 `RegistryUnreadable`；位元組不變；設定頁不出現新增表單 | B_2、U_2 | 原本損壞＝空名冊，照指示新增會把所有產線紀錄蓋掉 |
| T12 | incidents 截半：首頁兩條線照常顯示，未結事件「無法確認」；事件頁顯示損壞說明；`open_incident` 拋錯且位元組不變；`_run` 評分畫面照常產出，事件檔未被改 | incidents 損毀 | 原本一個事件檔壞掉就整個首頁打不開；擋板若放在 960 之後，評分畫面仍會壞 |
| T13 | 一條線的封存證據壞掉、另一條線的 binding 檔讀不到、第三條線正常：第三條照原狀態顯示 | 一線不拖垮整頁 | 原本任何一條綁定線出事，所有產線都看不到 |
| T14 | B_5b：已記住後，DATA_DIR 指到新的空資料夾 → 綁定的甲線 L2 並含上次路徑；未綁定的乙線照常 v1；`require_writable('commit_binding'／'open_incident', 'tep')` 被擋；`_run(tep)` 回 notice，**不顯示 v1** | B_5b | 設定沒跟著改，就會靜默退回 v1 |
| T15 | DATA_DIR manifest 記得 M1，MODELS_DIR 改指向空的 M2 → `registry_missing`（文字含 M1），**不是** fresh；被擋 | 指錯資料夾 | 升級當天或環境變數打錯時最容易發生 |
| T16 | 登錄含已刪 `tep`、事件含 `tep-9`、DATA_DIR 有 `tep-2` 的 head、MODELS_DIR 有孤兒 `tep-3__v1.joblib` → 新增「驗證 丙線」（dataset=tep）拿到的代號不在這四者中、是可重現的 `tep-N`；head 為 None、狀態「待建模」 | 中文名撞號 | 原本新線拿到被綁定的 `tep`，被套上別條線的狀態 |
| T17 | 資料夾已有 `{pid}__v{next}.joblib`（孤兒）時建模：`saved=False, block_reason='artifact_exists'`，原檔位元組不變，登錄沒變 | 不覆寫 | 舊模型被蓋掉後，從備份還原 registry 指到的會是別的模型 |
| T18 | `backup` → 清空兩個資料夾 → 解壓回原路徑：首頁 r1、歷史、回退、事件數相同，`inspect` 為 ok | 對照組 | 新邏輯不得讓「照文件還原」被誤判成資料不見 |
| T19 | 備份 zip `verify` 成功；改一個位元組、刪一個成員、多塞一個檔 → 失敗並點名該檔；含 `../x` 成員 → 拒絕且沒有寫出 | 可驗證、zip-slip | 驗不出損壞的備份要到真正需要時才會發現不能用 |
| T20 | 以 `HEALTH_INDEX_PORT` 指向測試自己開的 socket → `backup` 拒絕；monkeypatch 讓來源檔在複製中途改變 → 中止；兩種情況都不留下 zip 或暫存檔 | 一致性 | 程式執行中備份可能拿到半套資料 |
| T21 | `import-legacy`：來源 SHA256 前後相同；第二次執行複製 0 檔；目標有同名不同內容 → 不覆寫、結束碼 1；目標已有不同 registry → 什麼都不做；只有 `batch_analyses` 的來源也會匯入；目標檔在規劃後才出現 → 不覆寫 | P0-4 | 使用者的唯一副本可能被毀 |
| T22 | 合成情境：登錄記載的 `.joblib` 缺檔（含已軟刪模型）、另有孤兒 `.joblib` → `verify` 與 `import-legacy` 都列出，不產生假檔 | Rule 12 | 默默略過會讓使用者以為資料完整 |
| T23 | `inspect(models_is_default=True, legacy_dirs=[有資料])` → `legacy_pending`，`registry_write` 被擋，不搬任何檔；只有 batch_analyses 也算；指定 MODELS_DIR 時不回；匯入或 `--ignore-legacy` 後不再回；舊位置內容改變後會再回 | P0-1、Q1 | 不提醒＝使用者以為舊資料消失而重建；自動搬＝違反裁決 |
| T24 | `acknowledge`：沒有 `--yes` 不改任何檔；有 `--yes` 後判定 ok、可以新增；所有資料檔與 SQLite 既有列不變；`acknowledged` 有舊值；孤兒列進 `replay_head_released` | 有出路但不會誤觸 | 原本 B_1s 在程式內無路可修；但出路若一鍵就消掉警告，又會把資料不見蓋過去 |
| T25 | `registry_missing` 狀態下連續呼叫 `assets_overview` 多次 → 兩份 manifest 位元組不變 | 不自我粉飾 | 若讀取時把 manifest 改成目前的空集合，下一次刷新警告就消失了 |
| T26 | manifest 正常操作不誤報：軟刪一條線 → ok；從未有事件且沒有 incidents.json → ok；remember 在寫完 DATA_DIR manifest 後被中斷（monkeypatch 讓第二次寫入拋錯）→ 下一次 `inspect` 不誤報；新增產線成功後立即清空 MODELS_DIR → `registry_missing`（create 後 remember 已記下） | 正常操作不被擋 | 誤報會讓使用者養成按 acknowledge 的習慣，保護就失效了 |
| T27 | 兩條綁定線，軟刪其中一條 → 另一條仍是 r1，`inspect` 為 ok | 紅隊 1 情境 | 軟刪是 registry 寫入，不得拖累其他線 |
| T28 | 參數化：{registry_corrupt, registry_missing, incidents_corrupt} × {首頁 `_home_metrics`、產線總覽 fleet、產線明細 `line_detail_data`、設定 `_settings_metrics`、事件 `_events_body`、回播頁製程下拉 `catalog`、`_run`、`_dl_incidents`}：不拋例外；畫面含對應的第一層標題；registry／incidents 位元組不變 | 不整頁錯誤 | 只測一個 callback 時，其他頁拋錯仍會是綠燈（Rule 9） |
| T29 | 頁首第二層的指令字串以 `"{sys.executable}" -m health_index.deploy.storage` 開頭 | 可直接執行 | 現場 shell 的 `python` 多半不是 venv，複製貼上會 ModuleNotFoundError |
| T30 | `test_assets.py`：registry 截半後 `create_process` 拋錯、位元組不變；`IncidentStore.open_incident` 在事件檔截半後拋 `IncidentsUnreadable`、位元組不變 | 底線 | 整個設計的前提 |

既有測試：
- **會翻轉（需裁決，Q3）**：`test_first_activation_rejects_recreated_process_or_another_registry` 的前半段（第 129–131 行，`other.json` 位元組複本被拒）。
  後半段（重建 → 拒絕、head 為 None）仍成立。implementer 只能把前半段改成「複本可沿用」，加上 WHY 註解，並在回報中明列，**不得順手改其他斷言**。
- 應原樣通過：`test_registry_reuse_and_missing_files_do_not_rebind`（訊息仍含「登錄」「身分」）、`test_corruption_cannot_fall_back_to_old_green_result`、
  `test_quiesced_full_backup_restores_every_evidence_kind_at_original_namespace`（它第 352 行的註解「absolute path is part of process identity」已不正確，但 Rule 3 不改，只在回報中標記）、
  `test_source_only_change_and_concurrent_commit_have_one_winner`、`test_home_fleet_exports_and_stale_legacy_routes_share_frozen_evidence`。
  若有任何一條需要改，implementer 必須 surface，不得默默改測試。
- 注意：有給 `workspace_dir` 的 `assets_overview` 現在會寫 manifest 到測試暫存目錄。比對整個目錄清單的測試，目前只看 `artifacts/`（已查 `test_workspace_recovery.py:350,371`），預期不受影響；如果受影響要 surface。

---

## 9. 文件要改的句子（只改相關句）
**docs/guides/deploy_guide.md**
- 第 131 行：「介面預設把模型 `.joblib`、`registry.json`、`incidents.json` 與 `batch_analyses/` 存在專案 `data/models`（與 `data/workspace` 同在 `data/` 底下，不進版控）；可用 `HEALTH_INDEX_MODELS_DIR` 指定。舊版預設的 `%TEMP%\health_index_demo_models` 可能被系統清理；若首頁提示舊位置有資料，請先關閉程式，再執行 `.\.venv\Scripts\python.exe -m health_index.deploy.storage import-legacy` 匯入（不會刪除來源）。」
- 第 135 行末句改為「長期使用請定期關閉程式後執行 `… storage backup`。」
- 第 149 行「模型仍從原 `HEALTH_INDEX_MODELS_DIR` 讀取」後補「（預設 `data/models`）」。
- 第 176 行最後兩句改為：「需與模型資料夾一起備份。使用版本以『製程代號＋建立時間』辨識，與路徑無關，整組或單獨搬到別的路徑都不會退版；同一份登錄的複本不要同時搭配同一個資料工作區使用。」
- 第 200 行改為停機備份流程：「關閉程式 → `… storage backup`（zip 內含 SHA256 清單；工具無法確認程式已關閉，請自行確認）→ 還原前 `… storage verify <zip>` → 解壓到原位置或空資料夾 → 核對首頁版本、驗證報告與回退紀錄。找不到或損壞時首頁會明講路徑，並暫停會覆寫舊紀錄的動作。本次未認證執行中的熱備份或實體斷電。」（刪除「更換 registry 路徑需要另作遷移…」，這句已不成立。）
- 第 289 行「預設仍使用暫存目錄下的 `health_index_demo_models`。」改為「預設使用專案 `data/models`。」

**docs/operator_manual.html**（第 181 行那段 `<p>`）改為：
「這些檔案預設存在專案的 <code>data</code> 資料夾（模型在 <code>data/models</code>，上傳資料與報告在 <code>data/workspace</code>），不會被系統自動清除。搬家或換電腦時請整個 <code>data</code> 一起搬，並請工程師先做備份。若首頁出現『找不到原本的模型資料』『事件紀錄檔損壞』這類提示，代表資料不見或損壞，系統已暫停可能覆蓋舊紀錄的動作；請聯絡工程師，不要重新建立產線。」

**docs/design/data_model_lifecycle.md**（只改兩句；Rule 7 標記）
- §4 第 90 行「JSON 損毀視為空」後加：「（2026-10 P0-3 已改：損毀時拋錯並擋寫入）」。
- §10.3 最後一點改為：「製程身分＝製程代號＋建立時間；登錄路徑只作紀錄，搬移目錄不退版。同一份登錄的複本視為同一份。（2026-10 P0-2，取代『絕對路徑即命名空間』）」

---

## 10. 待使用者裁決／確認（implementer 先照建議做，回報時逐項列出）
- **Q1 舊位置有資料、新位置還是空的時，要不要擋下新增產線？** 建議：**擋**（兩位紅隊一致）。
  不擋的話，使用者先新增一條線後，`import-legacy` 會因為「目標已有不同 registry」整批拒絕，只能手動合併。擋的代價是新使用者若舊位置有資料，必須先選「匯入」或「不使用」。兩條路都附可直接貼上的指令。
- **Q2 `~/.health_index/models` 要不要列為自動偵測的舊位置？** 這是分岔線 C1 的預設位置，不是 codex 的。建議：**列入**。
  紅隊唯讀查到，這台電腦的實際資料就在那裡（6 條製程紀錄，2 條未刪，被引用的 5 個模型檔都在，另有一個未被引用的 `tennessee-eastman-2__v2.joblib`）；`%TEMP%` 只剩一個空的 `batch_analyses/`。
- **Q3 產線身分改為「代號＋建立時間」（不看路徑）。** 這是 P0-2「搬家不退版」在邏輯上的必然結果：系統無法區分「搬家」和「複製」。
  影響：同一份登錄的複本放在別處時，會沿用同一份驗證報告與使用版本；codex 測試 `test_first_activation_rejects_recreated_process_or_another_registry` 的前半段會翻轉。
  同名重建仍然被拒，因為建立時間不同。若不接受，就只能回到「搬家必須跑遷移工具」的做法（原設計的 registry_id＋別名表＋rebind），紅隊 1 已指出那套做法有多處死路。建議：**接受**。
- **Q4 舊模型檔撞名時，建模的處理方式。** 建議：**拒絕並說明**，請工程師把孤兒檔移走（不是刪除）。另一個做法是自動跳號，例如直接建 v3，但要改 `record_build` 的版號規則，Rule 3 不建議。
  這台電腦在匯入舊資料後，重建 `tennessee-eastman-2` 就會遇到這個情況。

### 風險與取捨（Rule 2／3／7／12）
**Rule 7 衝突（擇一）**：codex §10.3「絕對路徑就是命名空間、搬家不是遷移」vs 使用者 P0-2「搬資料夾／換電腦不退版」→ 採後者。
保留 codex 的核心不變式：身分仍包含「哪一次建立」，所以同名重建仍然被拒。放棄的只有「另一路徑的複本被拒」（Q3）。

1. **複本共用使用版本**：同一份登錄的兩份複本同時搭配同一個 DATA_DIR 時，會共用使用版本。commit 在交易內解析，所以不會分岔，但兩邊看到的是同一條鏈。用文件說明，不加偵測。
2. **建立時間撞秒**：兩份**獨立**登錄的同代號製程在同一秒建立，會被視為同一條線。只有腳本或手寫夾具才可能出現（現場由 UI 以伺服器時間產生），列為殘餘風險，不處理。
3. **manifest 只看「上次有、現在沒有」**：被換成「包含上次全部內容的另一份」（超集合）時偵測不到。這種情況身分比對仍會正確套用，不會造成資料錯置。
4. `validate()` 的冪等鍵含 namespace：搬家前後用同一個 request_id 重試，會被判成「內容已變更」（fail-loud，可接受）。
5. 多個 DATA_DIR 輪流搭配同一份有綁定的登錄，會出現 `workspace_moved`。合法但少見，用 `acknowledge` 解除；文件說明。
6. `head()` 有綁定列時，每次都讀 registry 與 binding 封存檔（數 KB）。首頁每條線多讀幾次，可接受；實測過慢再在單次 overview 內快取。
7. manifest 寫入點有三處：overview、新增後、建模後。若在這三處之外做了寫入（例如軟刪）、還沒刷新資料就被清，那次變化不會被記到。軟刪不改變身分集合（已軟刪的仍在 list 裡），影響有限。
8. 分岔只會出現在舊程式留下的資料。新程式在交易內解析使用版本，不會產生分岔。

不做（Rule 2／3）：
- 不自動搬或複製任何使用者資料；啟動時不寫 registry；**registry 格式完全不變**（不加 registry_id）。
- 不刪除任何綁定列、封存紀錄、模型檔；釋放只是另一張表上的標記。
- 不做 `restore`、`rebind`、`status`、熱備份、網路磁碟多機共用。
- 不改 `AssetStore`／`IncidentStore` 的檔案格式，也不換成 SQLite。
- 不順手修「健康度一長串小數」與「綁定線低分卻綠燈」（不在範圍；後者已標 NOT VERIFIED，屬另案）。
- 不改五層判斷鏈、`interface.py`、任何偵測數學（Rule 3、Rule 5）。
- 型別關卡：新程式碼要加型別標註，不得新增 mypy 錯誤（以 `scratchpad/p4/cmp2.py` 比對）。

未驗證（Rule 12）：
- 「持有 RESERVED 時，另一個連線讀取不受影響、寫入會等到逾時」：**兩位紅隊已各自實測成立**（timeout=1 時約 1.2 秒後拋 locked），本設計依此安排 §2.4。
- 每個頁面 callback 都能在測試中直接呼叫：`_run`、`_dl_timeline` 已由既有測試證實可行；其他頁 **NOT VERIFIED**，由 T28 實測。不可直接呼叫的，改測它背後的純函數，並在回報中說明。
- `os.link` 在 NTFS 可用；FAT 與網路磁碟 **NOT VERIFIED**，會退回 `open('xb')`。
- port 探測只能說明「有東西在聽」，不能證明程式已停止（**NOT VERIFIED**），文件與輸出照實說。

實機事實更正：原設計寫「實機 `~/.health_index/models` 缺 `tennessee-eastman__v1.joblib`」是**錯的**，已刪除。
兩位紅隊唯讀查證：該檔存在（310225 bytes），registry 引用的 5 個檔都在；實際的異常是孤兒檔 `tennessee-eastman-2__v2.joblib`。T22 改用合成情境。

---

## 11. 檔案異動清單
- 新增：`src/health_index/deploy/storage.py`、`tests/conftest.py`、`tests/test_storage_safety.py`、`tests/test_storage_tool.py`、`tests/test_storage_ui.py`
- 修改：
  - `src/health_index/deploy/assets.py`：`RegistryUnreadable`、`_load` 遇損毀拋錯、`create_process(reserved=)`。
  - `src/health_index/deploy/events.py`：`IncidentsUnreadable`。
  - `src/health_index/deploy/replay_workspace.py`：`_same`、`_created_at`、`resolve_head`（純函數）、`HeadForked`、`head`／`history`／`current`／`prepare_change`／`validate` 的身分比較、`commit_change` 在交易內解析並寫回原列、`legacy_write_guard`、`asset` 的 try、`all_head_process_ids`。
  - `src/health_index/deploy/demo.py`：`assets_overview` 的 storage 與逐線隔離、刪除 993–1006 行、`create_process(reserved=)`、`build_model_for_process` 不覆寫。
  - `frontend/demo_app.py`：`resolve_dirs`、擋板、§3.6 讀取點、`_workspace_head`、頁首提示、create／build 後呼叫 remember。
  - `frontend/workbench.py`：`storage_notices`（兩層）；有阻擋時不顯示空狀態與新增引導；未結事件「無法確認」。
  - `frontend/fleet.py`：逐線 try、頁首提示。
  - `frontend/replay_workspace.py`：commit 擋板、製程下拉保底。
  - `tests/test_assets.py`（T30）、`tests/test_replay_workspace.py`（Q3 翻轉的那一段，需標明）。
  - `docs/guides/deploy_guide.md`、`docs/operator_manual.html`、`docs/design/data_model_lifecycle.md`（兩句）。
- **不改**：`src/health_index/deploy/data_workspace.py`（原設計要加的 `registry_namespace` 已不需要）、`candidate_workspace.py`、任何偵測模組。

---

## 紅隊意見處理表

### 紅隊 1（資料完整性與遷移安全）
| # | 意見 | 處理 | 說明 |
|---|---|---|---|
| M1 | 同路徑升級「全部相符才搬」會造成死路與退版；應改為逐列處理 | **以更上游的方式解決（不採逐列遷移）** | 改採紅隊 2 的身分規則後，沒有「路徑鍵 → 新鍵」遷移，所以不會出現 kept_unmatched、整批不搬、rebind 全有全無等問題。所提測試已轉成 T27（軟刪一條綁定線，另一條仍 r1）與 T13（binding 讀不到只影響該線）。「binding 讀不到但 pid 在登錄」的列以 `workspace_error` 明講，不靜默退回 v1：§2.3 第 3 點 |
| M2 | head／commit／guard／bound 都要用 canon；搬家前的使用版本偵測不能只掃路徑鍵；還原升級前的 registry 位元組後不得退版 | **接受目標，以新規則達成** | `resolve_head` 不分 namespace，只看身分，head、commit、guard、history、inspect 共用同一個函數（§2.3–2.4）。還原 registry 位元組 → 建立時間相同 → 仍是 r1（T5）。不會在沒有任何說明的情況下顯示 v1：pid 不在登錄、分岔、讀不到都會拋錯，並走「已綁定」路徑 |
| M3 | manifest 誤報或互鎖：(a) 沒有事件檔不算 missing (b) 計數要含已刪 (c) 改存身分集合、用 ⊄ 判定 (d) remember 不被提醒類代碼擋 (e) 寫入順序 | **全部接受** | §3.1、§3.2；T26 涵蓋 (a)(b)(e)，T5／T15 涵蓋 (c) |
| M4 | registry_missing 不得要求「同一個 models_dir」；remember 要更新路徑；路徑正規化 | **接受** | §3.2 registry_missing 條件；§3.1 remember；§1.1 `_norm`；T15 |
| M5 | 建模會覆寫已存在的 .joblib；reserved 要含 joblib 檔名 | **接受** | §5；T16、T17；Q4 |
| M6 | 「實機缺 tennessee-eastman__v1.joblib」是事實錯誤 | **接受，已更正** | §10 末的更正；T22 改為合成情境；verify 列出孤兒檔與已軟刪模型的檔 |
| M7 | inspect、status、verify 必須純讀，不得建構 Workspace；T10 原本的斷言不可能成立 | **接受** | §3.2「純讀的規定」；§6；T10 改寫 |
| S1 | EXCLUSIVE 試鎖測不出閒置中的程式；建議 port 探測；規定複製順序 | **接受** | 刪除 EXCLUSIVE 試鎖，改為 port 探測＋前後 SHA256＋明講 NOT VERIFIED；順序依建議（§6 backup）；T20 |
| S2 | `_run` 擋板要放在 958 之前 | **接受** | §3.3 第 3 點；T12 |
| S3 | RegistryUnreadable 會從所有讀取點冒出來，需逐一列出 | **接受** | §3.6；T28 |
| S4 | workspace_missing 與 bindings_moved 文字互相誤導 | **不再適用** | 已沒有 bindings_moved；workspace_moved 以身分集合判定，不會因為搬家誤報 |
| S5 | 舊登錄在第一次寫入前仍依路徑綁定，建議加 `ensure-id` | **不採納** | 已不用 registry_id；舊登錄不需要任何升級步驟就能搬家 |
| S6 | `legacy_dirs` 改為必填參數 | **接受** | §1.3、§3.2 |
| S7 | import-legacy 用 os.link／獨佔建立，不用 os.replace；排除 manifest 等檔 | **接受** | §6 import-legacy；T21「目標檔在規劃後才出現」 |
| S8 | verify 要防 zip-slip | **接受** | §6；T19 |
| S9 | Q1 建議擋 | **接受為建議** | §10 Q1（仍請使用者確認） |
| S10 | validate 冪等鍵含 namespace，要寫進風險 | **接受** | §2.4、§10 風險 4 |
| S11 | T2 加 session 結束時專案資料夾不變的檢查 | **接受** | §7、T2b |

### 紅隊 2（現場使用與簡單性）
| # | 意見 | 處理 | 說明 |
|---|---|---|---|
| M1 | 「缺 tennessee-eastman__v1.joblib」是捏造 | **接受，已更正** | 同紅隊 1 M6 |
| M2 | P0-2 過度設計；改用（id, created_at）身分，不遷移、不寫 registry、不需要 rebind 或別名表；若堅持 registry_id 須舉出反例 | **採納**（Rule 7 擇此） | 我找不到「registry_id 判對、身分規則判錯」的現場情境（§2.1）。另外補了兩點紅隊 2 沒提到的細節：① 多候選時用 `previous_id` 鏈做結構判定，鏈不相連就判為分岔、明講，並提供 `--release-head` 出路，不看時鐘；② commit 寫回原列，主鍵被另一次建立佔用時加上 `#created_at`，不覆寫。codex 測試前半段翻轉列為 Q3 |
| M3 | 所有讀取點在三種狀態下的行為要列出，並加參數化測試 | **接受** | §3.6、T28 |
| M4 | fresh 不能只看目前的 models_dir | **接受** | 同紅隊 1 M4；T15 |
| M5 | 畫面上的指令要能直接貼上執行（用 sys.executable），刪掉 PYTHONPATH 說明 | **接受** | §3.4、§6、T29 |
| M6 | batch_analyses 也在 MODELS_DIR 底下，要納入舊位置判定、匯入、備份、驗證 | **接受** | §1.3、§6、T21、T23 |
| M7 | Q1 懸空，要明列；~/.health_index 是否算舊位置 | **接受** | §10 Q1、Q2 |
| M8 | inspect／CLI 用 mode=ro，不實例化 Workspace；T10 限縮 | **接受** | 同紅隊 1 M7 |
| S1 | CLI 精簡為 backup／verify／import-legacy／acknowledge | **接受** | §6 |
| S2 | 拿掉隨機 hex，保留 reserved 與 -N | **接受** | §5 |
| S3 | backup 上鎖檢查證明不了已關閉；改為前後 SHA256 | **接受** | 同紅隊 1 S1 |
| S4 | registry_replaced 要涵蓋「還原較舊備份」的文字與測試 | **接受** | §3.2 子型別、§3.4、T5 |
| S5 | 頁首兩層（主管白話／工程師細節） | **接受** | §3.4 |
| S6 | workspace_other 併入 workspace_missing | **接受** | 合併成 `workspace_moved`，以等級區分逐線阻擋與提醒 |
| S7 | T24（交易內升級的鎖）可刪 | **接受** | 讀取路徑已不寫 SQLite；原 T24 刪除，交易內解析由 T3 的「5 秒內完成」與既有並行測試涵蓋 |
| S8 | 新增與建模成功後也要呼叫 remember | **接受** | §3.1、T26 |
| S9 | 文件依最後選定的方案重寫，刪除 rebind 相關句子 | **接受** | §9 |
