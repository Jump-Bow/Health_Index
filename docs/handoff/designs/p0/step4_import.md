# P0-11 定稿設計：儀表無效值宣告 ＋ 時區下拉與換算核對

> 角色：設計者（唯讀）。基準：分支 `fix/p0-2026-10` @ `f236ca1`（工作樹另有 3b 進行中的未提交變更，本文件以函式名定位）。
> 原設計：`scratchpad\p0\step4\design.md`。兩視角紅隊：資料正確性與相容性（`step4\rt_data\`）、現場操作與簡單性（`step4\rt_field\`）。逐條處理表見 §11。
> 本輪設計者補做的查證：`scratchpad\p0\step4\tzcheck.py`（pytz 2026.3、pandas 2.3.3）。結果：`pytz.common_timezones` 共 433 項；去掉沒有 `/` 的名稱與 `Etc/`、`US/`、`Canada/`、`Brazil/`、`Chile/`、`Mexico/` 開頭的名稱後剩 418 項，全部都能被 `pd.Timestamp(...).tz_localize` 換算；pytz 查名稱不分大小寫，`'asia/taipei'` 在 pandas 也能換算。Dash 4.4.1 的 `dcc.Dropdown` 支援 `search_order`（已讀 `dash/dcc/Dropdown.py`）。

---

## 0. 結論摘要

匯入者在「確認資料的意義」裡，於小標題 **「儀表無效值（選填）」** 下多填兩樣：
1. **儀表無效值代碼**：全檔共用，例如 `-9999, 99999`。
2. **儀表量測極限（下限、上限）**：逐參數填。只能填感測器量程或物理上不可能的值，**不能填規格界限或操作範圍**。

符合宣告的格子在保存時改成 NaN，不補值也不刪列。旗標**不另外存**：逐窗只報「哪支儀表、幾筆、原檔哪幾列」，直接從 NaN 和既有的 `source_row` 欄算出來；分類（代碼、超出極限、原檔空白、nan/inf 文字）只記在快照層級的 `summary.declared_invalid`。所以不需要 `frame.attrs`，也就不會有效能和傳遞的問題。

沒有宣告時，mapping、資料檔和快照身分都跟現在一模一樣。量測極限若被誤填成規格界限，會把真的偏移遮掉，因此系統會偵測「從範圍內逐步越過界線」的情形並醒目提醒（只提醒，不擋）。

評分不改 runner：含 NaN 的時段照舊是 `unavailable / nonfinite_input`，報告加上指名儀表的說明，另外揭露「有幾次超標被無法判讀的時段打斷」。

時區改成可搜尋的下拉選單：常用時區排前面，加上 418 個「區域/城市」名稱，各帶別名供搜尋（例如 UTC+8、台北）。換算核對表固定多一欄「台灣時間」，並附一句說明系統的假設；檔案時間跨過日光節約切換時醒目提示。後端以換算器實際使用的 pytz 為準，拒收 `Etc/GMT±N`、`EST`／`MST`／`HST`、`CST6CDT` 這類名稱，也拒收 `Factory`。時間錯誤一律改成中文並附原檔列號。

---

## 1. 現況（原設計試算重現，`p011\trial_result.json`）

情境：3 個 X（FEED、TEMP、PRES），視窗 20，台灣時間 08:00 起每分鐘一筆，A 產品 300 列。PRES 第 230–234 筆是 -9999（原檔列 232–236），TEMP 第 262 筆是 99999（原檔列 264）。

| 項目 | 現況結果 |
|---|---|
| 匯入摘要 `invalid_x` | `{FEED:0, TEMP:0, PRES:0}`，-9999 和 99999 被當成真值 |
| 含 5 筆 -9999 的時段 | HI 0.547，raw=True，pending，沒有說明是儀表問題 |
| 含 1 筆 99999 的時段 | HI 0.705，**healthy** |
| 候選訓練段含缺值 | 被擋，但訊息是通用句，沒說是哪支儀表、哪幾列 |
| 時區填 `UTC+8`、`Taipei` | 顯示英文內部錯誤訊息 |
| 時區填 `Etc/GMT+8` | **保存成功，但時間差 16 小時** |
| 時區填 `EST`（7 月） | 換算結果差 1 小時（紅隊 rt1 實測：13:00Z，紐約當時應為 12:00Z） |
| 日光節約切換、時間重複、2026-02-30 | 英文或中英混雜的訊息，沒有列號 |
| 時間帶時差字串、Excel 原生日期 | 換算正確，需保持 |
| 驗證／候選畫面的「原因」 | 直接顯示英文代碼 `nonfinite_input` |

---

## 2. 資料流（改後）

```
上傳（不變）
 → parse_file：read_upload（不變）
     ＋ edges：每欄頭 3 筆、尾 3 筆的原值字串與原檔列（供時間核對，不重讀檔）
     ＋ raw_range：每欄「原檔最小值（列）／最大值（列）」（從 frame.to_numpy(dtype=object) 一次算完，不逐欄 frame[c]）
 → [新] 時間換算核對（選時間欄或時區時即時顯示；用和保存相同的 _clock 規則）
 → 保存 create_snapshot
     spec = canonical_mapping({...mapping, header_row})   ← 空宣告不寫入；有宣告時排序、去重，並把 -0.0 正規化成 +0.0
     normalize_frame(raw, spec)
        _clock(值, 時區, 原檔列)   ← 錯誤訊息改中文加列號；只有遇到沒寫時差的時間才驗證時區名稱
        同機台時間順序：保留 time_index(ordered=True)；拋例外時才逐列找出第一個重複或倒序的位置，組成中文訊息
        X 數值解析（不變）→ 非有限值（空白、nan/inf 文字）→ NaN（既有）
        [新] 套用宣告：等於代碼 → NaN；有限值超出量測極限 → NaN
        summary.invalid_x（每欄 NaN 總數，語意不變）
        [新，只有宣告時] summary.declared_invalid
     資料檔 payload = {schema_version:1, columns}（**完全不變，不加任何旗標鍵**）
     identity 公式不變
 → read_snapshot（不變；frame 不帶 attrs）
 → score_snapshot（DataWorkspace.evaluate、CandidateWorkspace.compare、ReplayWorkspace.validate 共用）
     poll_once 不改：NaN 時段 → unavailable / nonfinite_input，連續計數歸零（既有）
     [新] 這種時段加 point['invalid_inputs'] = {模型參數: {source, rows, source_rows(≤5)}}（直接數 NaN）
     [新] result['invalid_inputs']（依參數彙總）、result['interrupted_by_unavailable']（都只有在有內容時才加鍵）
 → 共用 reason_text(point) → 報告、驗證視窗表、候選曲線 hover 一律顯示中文
 → CandidateWorkspace.prepare：擋的條件不變，訊息指名儀表、筆數、原檔列，並建議可以改從哪裡開始
 → CandidateWorkspace.suggest（3b 合併後）：含 NaN 的列視為斷點
 → ReplayWorkspace.validate（3d 合併後）：checks 加一項 invalid_inputs
```

---

## 3. 改動點（以函式名定位）

### 3.1 `src/health_index/deploy/data_workspace.py`

| 函式 | 改動 |
|---|---|
| **新** `zone_trap(zone) -> str \| None` | 純函式（不分大小寫）。符合 `^(Etc/)?GMT[+-]\d{1,2}$` → 回傳「Etc/GMT+8 的正負號和一般寫法相反，實際代表 UTC−8…」（依名稱算出實際正負號）；符合 `^(EST\|MST\|HST)$` 或 POSIX 規則名稱 `^[A-Z]{3}\d{1,2}[A-Z]{3}$`（例如 CST6CDT、EST5EDT）→ 回傳「這是固定時差或美國規則的縮寫，常被誤認（CST6CDT 是美國中部時間，不是台灣時間）…」；`Factory` → 回傳「不是真實時區」。其他名稱回傳 None。`_zone` 和 `selected_snapshot` 的舊快照警告共用這個函式。 |
| **新** `_zone(zone)` | 空白 → 「沒有寫時差的時間必須選時區」；`zone_trap` 有訊息 → 拋該中文訊息；`pytz.timezone(zone)` 失敗 → 「找不到時區「UTC+8」。請從清單選擇，台灣請選 Asia/Taipei（台灣）；不要手打 UTC+8 或 GMT+8。」回傳**原字串**，不改寫，以維持 identity。換算器（pandas 2.x）實際就用 pytz，所以「驗證通過」等於「換算得了」。pytz 不分大小寫：`asia/taipei` 以前能保存，現在照樣接受，identity 不變。 |
| `_clock(values, zone)` → `_clock(values, zone, rows=None)` | 逐格檢查時帶出 `rows[i]` 和原始文字。只有欄位裡真的有「沒寫時差」的值時才呼叫 `_zone`（時間帶時差時，選任何時區的既有行為都不變）。`time_index` 失敗時逐格重試，找出第一個出錯的列（只在失敗時跑）。混用有時差和沒時差的寫法、日光節約不存在或重複的時刻，都改成中文加列號。`raise … from exc` 保留給開發者看，但訊息不再附英文原文。換算結果和現在逐位元相同。 |
| `normalize_frame(frame, mapping)` | ① `_clock(..., rows=source_rows)`（`source_rows` 的計算往上移一行）。② 同機台時間順序：**保留** `time_index(group['timestamp'], ordered=True)`；`except` 時才用 `np.diff(asi8) <= 0` 找第一個違規位置，組成中文訊息（列出機台、兩列列號、原始時間文字）；規則本身不變。③ X 解析迴圈裡分類計數：`blank`（NA 或空白字串）和 `nonfinite_text`（float 成功但不是有限值，例如 nan、inf、1e400）。④ 有宣告時呼叫 `_invalid_rule(mapping)`：先比代碼（`np.isin`，精確相等；-0.0 等於 0.0），再對**有限值**比量測極限（`< low` 或 `> high` 才算超出，**等於界線仍有效**，和 `detectors/dqi_x.sanity_check` 的物理界限語意一致）；命中的格子設成 NaN。⑤ 只有 mapping 有宣告時，summary 才加 `declared_invalid`（結構見下）。⑥ 只套用在 X（features）。 |
| `summary.declared_invalid` 結構 | `{欄: {code, out_of_range, blank, nonfinite_text, runs, longest_run, first_rows(≤5), out_of_range_values: [min, max] \| None, suspected_real_excursion}}`，只列有任何 code 或 out_of_range 命中的欄；宣告了但都沒命中時是 `{}`（代表「宣告過、沒找到」）。`runs` 和 `longest_run` 以同一機台的時間順序計算被遮蔽格子的連續段。數值都是有限值，`_json(allow_nan=False)` 安全。 |
| `suspected_real_excursion` 規則（暫定） | 在同一欄、同一機台，逐一檢查每段連續 out_of_range：取段前最後一個有效值 `v_prev`、段內第一個被遮蔽的值 `v_first`，再取該欄有效值的典型步距 `typ = median(\|diff\|)`。`typ > 0` 且 `\|v_first − v_prev\| ≤ 10·typ` 時，視為「從範圍內逐步越過界線」，計 1 段。斷線代碼（例如 99999）的跳動比典型步距大好幾個數量級，不會被計入；真的製程漂移（紅隊 rt2：PRES 從 3 漂到 14、跨過 10）會被計入。倍數 10 是**暫定**值，NOT VERIFIED on real plant data，只用來提醒，不影響判定。 |
| **新** `_invalid_rule(mapping)` | 解析與驗證。`invalid_codes`：可以是數字或數字字串；`nan`、`inf`、非數字 → 中文錯誤並指出是哪個值；`''`、空白字串視為沒填。`valid_ranges={欄: [下限\|None, 上限\|None]}`：`''`、空白字串、None 都等於沒填；`inf`、`-inf`、`nan` → 中文錯誤（「PRES 的量測上限不能是無限大」）；欄位必須是已選的 X；兩端都有值時下限必須小於上限；非數字 → 中文錯誤，指出欄位和值。所有數值都 `+ 0.0`（去掉負零）。回傳 `(codes 排序去重的 float list, ranges dict)`。 |
| **新** `canonical_mapping(mapping)` | 經 `_invalid_rule` 正規化後，**只有非空時**才放回 `invalid_codes`、`valid_ranges`（codes：排序去重的 float；ranges：只留至少一端有值的欄，欄名排序）。None、`[]`、`{}`、`{欄: [None, None]}`、`{欄: ['', ' ']}` 都等於沒宣告。 |
| **新** `clock_preview(values, rows, zone, n=3)` | 純函式，用 `_clock` 換算頭尾各 n 筆。回傳 `rows=[{row, raw, utc, taipei}]`、`aware`、`assumption`（假設句）、`dst_changes`（第一筆到最後一筆之間，所選時區 UTC 時差改變的日期；做法是用 `pd.date_range(..., freq='D', tz='UTC').tz_convert(zone)` 比對每天的 utcoffset，只用公開 API）。錯誤沿用 `_clock` 拋出的中文 ValueError。前端核對表使用；保存時不呼叫。 |
| **新** `invalid_points(block_x, piece_rows, columns, sources)` | 小工具：回傳 `{參數: {source, rows, source_rows(≤5)}}`，直接數 NaN。`score_snapshot` 和 `CandidateWorkspace.prepare` 共用，確保兩邊口徑一致。 |
| **新** `reason_text(point)` | 純函式，把一個時段的 reasons 轉成中文。`nonfinite_input` 時段如果有 `invalid_inputs` → 「PRES 5 筆無效值（原檔列 232–236）」；舊報告沒有這個欄位 → 「資料有空白或無效值」；其他 reason 照原樣（Rule 3）。報告、驗證、候選三個畫面共用。 |
| `score_snapshot(...)` | 每個區塊做一次 `xv = block[source_cols].to_numpy(dtype=float)`（原本就有），對 `status=='unavailable'` 且含 `nonfinite_input` 的時段，以 `invalid_points(xv[s:e], …)` 加上 `invalid_inputs`。最後彙總：`result['invalid_inputs']={參數: {source, windows, rows}}`；`result['interrupted_by_unavailable']` 是「`raw_alarm` 為 True，且同一 segment 的前一個或後一個時段是 unavailable」的時段數。**兩個鍵都只在有內容時才加**；status 判定和 runner 都不改。**不讀 `frame.attrs`。** |
| `DataWorkspace.create_snapshot(...)` | `spec = canonical_mapping({**mapping, 'header_row': int(header_row)})`；其餘不動（payload 不加鍵）。 |
| `DataWorkspace.read_snapshot(...)` | **不改。** |

不動：`interface.py`、`runner.poll_once`、`HealthIndex`、`bundle`、`sources`、`policy`、`upload`、`read_upload`、`evaluate`（它已經把 rec 整份放進報告）。

### 3.2 `src/health_index/deploy/candidate_workspace.py`（3b、3c、3e 也會動；等 3b 合併後再改）

| 函式 | 改動 |
|---|---|
| `prepare(inputs)` | 只換 `if not np.isfinite(x).all(): raise …` 那一行的訊息。用 `invalid_points` 產生「訓練範圍內有儀表無效值：PRES 5 筆（原檔列 232–236）」；如果 `rec['summary'].get('declared_invalid')` 有該欄，就加上分類（「此資料版本依宣告標為無效：代碼 5 筆」）；最後附上「可改從 2026-09-01 11:57（台灣時間，訓練範圍內最後一筆無效值之後）開始」。判斷條件不變。 |
| `suggest(...)` | **必做**（原設計寫「選做」，已改）。3b 合併後只加一個條件：模型來源欄含 NaN 的列不可落在建議的訓練範圍內。候選起點要多加「NaN 列的下一列」，並檢查 `[first, first+n)` 範圍內沒有 NaN。主代理應在 3b 實作時就把這個條件轉告；若當時沒有轉告，P0-11 在 3b 之後補上。 |

### 3.3 `src/health_index/deploy/replay_workspace.py`（3d 合併後才改，追加一項）

- `validate`：判定就緒的邏輯**不改**（`unavailable_windows == 0` 才 ready，Q2 若改裁決才動）。在 3d 新增的 `checks` 清單（`{code, ok, text}`）裡**追加** `code='invalid_inputs'`：當任一 role 的 `results[role].get('invalid_inputs')` 不為空時，`ok=False`，text 寫明「驗證範圍內有 N 個時段因儀表無效值無法判讀：PRES 5 筆（台灣時間 11:40–11:59）…。請把驗證範圍改到 12:00 之後，或縮到 a～b。」a～b 是範圍內最長、且不含無法判讀時段的連續區間。這樣 3d 的 `prepare_change` 錯誤訊息列出未通過的 checks 時，就會自動帶出這段具體原因，不再只顯示通用句。
- 這是 P0-11 自己負責的追加，不交給 3c 或 3d（原設計 §5.6 寫「給 3c／3d 引用」，但 3c／3d 定稿設計裡沒有這一項，等於沒人做）。

### 3.4 `frontend/data_workspace.py`

| 位置 | 改動 |
|---|---|
| **新** `timezone_options()`（模組層，只算一次） | 母集是 `pytz.common_timezones`，只留含 `/`、而且不是 `Etc/`、`US/`、`Canada/`、`Brazil/`、`Chile/`、`Mexico/` 開頭的名稱（418 項），再加上 `UTC`。常用的排在最前面：Asia/Taipei、UTC、Asia/Shanghai、Asia/Hong_Kong、Asia/Tokyo、Asia/Seoul、Asia/Singapore、Asia/Ho_Chi_Minh、Asia/Bangkok、Asia/Kolkata、Europe/Berlin、America/Chicago、America/Los_Angeles、America/New_York；其餘依字母排。標籤含時差，例如 `Asia/Taipei（台灣，UTC+08:00）`、`America/Chicago（美國中部，UTC−06:00／UTC−05:00）`，取當年 1 月和 7 月的時差，用 pytz 計算。每個選項帶 `search` 別名：Asia/Taipei 加 `UTC+8 GMT+8 CST 台北 台灣 Taipei`，Asia/Shanghai 加 `UTC+8 北京 Beijing 上海 中國`，UTC 加 `GMT Z 格林威治 國際標準時間`，其他常用時區也加中文城市名。結果不含 CST6CDT、EST、Factory、US/*、ROC、PRC。 |
| `layout()` 時區欄 | `dcc.Input(id='dm-timezone')` → `dcc.Dropdown(id='dm-timezone', options=timezone_options(), value='Asia/Taipei', clearable=False, searchable=True, search_order='original')`。**id 和值的型別不變**，`save_snapshot` 的 State 不用改。說明文字見 §5.1。 |
| `layout()` 新區塊 | 時區欄下方放 `html.Div(id='dm-clock-check')`。「製程參數 X」下方加小標題「儀表無效值（選填）」，底下放 `dcc.Input(id='dm-invalid-codes', type='text')`。`dm-units` 改成 6 欄：參數｜單位｜原檔最小（列）｜原檔最大（列）｜量測下限｜量測上限；中間兩欄唯讀，最後兩欄可編輯。主欄位格線（dm-grid）不動。 |
| `parse_file` | `dm-parsed` 多存兩樣。`edges={'rows': [頭 3 列、尾 3 列的原檔列], 'values': {欄: [6 個原值字串]}}`：只有 `datetime`／`date`／`pd.Timestamp` 用 `pd.Timestamp(v).isoformat(sep=' ')`，其他型別（包括 Excel 只有時間的 `datetime.time`）一律 `str(v)`；這段用 try 包住，**不得讓預覽失敗**。`raw_range={欄: [min, min_row, max, max_row]}`：用 `frame.to_numpy(dtype=object)` 取一次，逐欄 `pd.to_numeric(errors='coerce')` 後只看有限值；全部都不是數字的欄不列。用 to_numpy 是為了避開「每取一欄就深拷貝一次 `attrs['source_rows']`」的既有問題（§7 P1）。成本：紅隊實測 10 萬列 × 60 欄約 1.46 秒；256 欄的耗時 NOT VERIFIED，實作時要量，超過 5 秒就在預覽訊息寫「正在計算各欄最小／最大值」並回報（Rule 6）。 |
| **新 callback** `clock_check(parsed, time_col, zone)` | 呼叫 `clock_preview`，畫出核對表（§5.2）；失敗時顯示同一則中文錯誤。只用 edges，不重讀檔。 |
| `units(features, old, parsed)` | 保留已填的 `unit`、`low`、`high`；`raw_min`、`raw_max` 從 `dm-parsed.raw_range` 帶入（多一個 State）。 |
| **新** `declaration_fields(codes_text, unit_rows)`（純函式） | 拆解代碼文字：分隔符可以是半形或全形逗號、頓號、空白；`−`（U+2212）和全形 `－` 正規化成 `-`。從單位表取 `low`、`high`，`''` 和空白字串視為 None。**完全沒有輸入時回傳 `{}`。**數字驗證交給後端 `_invalid_rule`（只有一套口徑）。 |
| `save_snapshot` | 多一個 State `('dm-invalid-codes','value')`；`spec = dict(..., **declaration_fields(...))`；成功訊息依 `rec['summary'].get('declared_invalid')` 產生（§5.3）。 |
| `selected_snapshot` | 資訊列改成「當地時間（mapping.timezone）＋ UTC」；有 `declared_invalid` 時逐欄列出筆數和分類；`zone_trap(mapping.timezone)` 有訊息時（例如舊快照用了 Etc/GMT+8 或 EST）加上警告（§5.4）。 |
| `report_view(report)` | 有 `result.invalid_inputs` 時，把「另有 N 個完整視窗因資料無效而無法判讀」改成依儀表列出；有 `interrupted_by_unavailable` 時加上醒目提示（§5.5）；hover 的狀態改用 `reason_text`；「核對紀錄與分段原因」加一行無效值宣告（來自 `report['snapshot']['mapping']` 和 `summary.declared_invalid`）；資料起訖加上當地時間。沒有這些鍵的舊報告照舊顯示。 |
| **新** `local_span(summary, zone)` | 把 summary 的 UTC 起訖轉成所選時區字串；時區無法辨識時只顯示 UTC。 |

不改：曲線、報告圖、時間線的時間軸（仍是 UTC，標題已寫明）。

### 3.5 `frontend/replay_workspace.py`、`frontend/candidate_workspace.py`（各改一行；3c／3d 也會動）

- `frontend/replay_workspace.py` 的 window_rows：`reasons='; '.join(p['reasons'])` → `reasons=reason_text(p)`。
- `frontend/candidate_workspace.py` 的曲線 customdata：`', '.join(p['reasons'])` → `reason_text(p)`。
- 驗證報告畫面：有 `interrupted_by_unavailable` 時加一句提示（文字同 §5.5）。位置跟著 3d 的 checks 區塊。

### 3.6 相依套件

`pyproject.toml`、`requirements.txt` 加 `pytz`。程式直接 import pytz；pandas 3 已不再保證會裝 pytz。改用 pytz 驗證之後，本功能**不再依賴 tzdata**（pytz 自帶時區資料庫），紅隊指出的「Windows 沒裝 tzdata 時全部時區都會被拒」不會發生。註：pandas 3 用 zoneinfo 換算；兩邊名稱只差 `Factory`（已拒收），2026 年時差完全一致（紅隊 rt1 已查證）。

---

## 4. 快照身分相容

- **公式不變**：`identity = sha256(_json({upload, mapping=spec, parse, data_digest}))`。
- **沒宣告就一位元都不變**：`canonical_mapping` 確保 spec 不會出現新鍵；資料檔 payload 這次完全不加鍵，`data_sha256` 只看 columns；summary 不加 `declared_invalid`（summary 本來就不在 identity 裡）。原設計試算 C 已證明：現行程式遇到 `invalid_codes=[]` 會分裂出第二份快照，正規化之後 identity 和舊快照相同。
- **同一份宣告只有一個身分**：代碼排序、去重、`+0.0`；`[-9999, 99999]`、`['99999', '-9999.0']`、`[0.0]`、`[-0.0]` 各自正規化後一致。
- **有宣告就是新版本**：解讀不同就分版（docs/design/data_model_lifecycle.md §3.1 把品質旗標規則列為資料來源解讀的一部分）。宣告了但 0 筆命中，仍然是新版本，保存訊息會寫明（§5.3）。
- **時區**：下拉送出的字串和以前手打的一樣（預設 `Asia/Taipei`），identity 不變。後端用 pytz（不分大小寫）驗證，`asia/taipei`、`ROC`、`US/Eastern` 這類以前能保存的名稱照常接受，identity 不變；只拒收陷阱名稱（Etc/GMT±N、EST、MST、HST、POSIX 規則名稱、Factory），而且只影響**新的**保存。舊快照照常讀取、評分，畫面加警告。
- **可追溯**：報告的 `report['snapshot']` 是整份快照紀錄（含宣告與 `declared_invalid`）；無效格的原值仍在密封的原始上傳檔裡；用同一份 mapping 重跑 `normalize_frame`，結果逐位元相同。

---

## 5. 畫面文字草稿（白話）

### 5.1 匯入表單
- **原始時間的時區**（下拉，可搜尋）
  - 提示：可搜尋城市或時差，例如 Taipei、台北、UTC+8
  - 說明：只用在「沒有寫時差」的時間（例如 2026-09-01 08:00）。從 PI 匯出的時間如果沒寫時差，通常是 PI 伺服器的當地時間；不確定的話，請看下方的「時間換算核對」。時間本身已經寫了 +08:00 這類時差時，系統直接採用。
- 小標題：**儀表無效值（選填）**
  - **儀表無效值代碼**，提示「例如：-9999, 99999」。說明：儀表斷線或通訊中斷時，系統常寫入固定數字。填了以後，等於這些數字的格子會標成「無效」：不補值、也不刪列，評分時該時段顯示「無法判讀」。不知道代碼是什麼，請先問儀控或 PI 管理者，不要猜。旁邊的「原檔最小／最大」可以幫你看出檔案裡有沒有這類數字。
  - 單位表的 **量測下限／量測上限**，表下說明：**只填儀表物理上量不到的值**，例如壓力計量程 0–25 bar；超出這個範圍代表儀表故障或斷線，不是製程超規。**不要填規格界限、管制界限或操作範圍**：超規的真實數值必須留著，系統才能告警。剛好等於上下限的數值仍算有效。不填就不檢查。

### 5.2 時間換算核對（`dm-clock-check`）
- 標題：**時間換算核對（保存前請看一眼）**
- 假設句（沒寫時差時）：系統會把第 2 列的「2026-09-01 08:00」當成 **Asia/Taipei 的 08:00** 保存，也就是台灣時間 2026-09-01 08:00。如果這份檔案是從 PI 以 UTC 匯出、時間沒寫時差，請改選 UTC。
- 表頭：原檔列｜原始時間｜系統保存的國際標準時間（UTC）｜台灣時間（工廠時鐘）
- 例：選 Asia/Taipei：`2｜2026-09-01 08:00:00｜2026-09-01 00:00｜2026-09-01 08:00`；改選 UTC：`2｜2026-09-01 08:00:00｜2026-09-01 08:00｜2026-09-01 16:00`（台灣時間欄和原始時間差 8 小時，一眼就看得出來）。
- 表下：這份資料第一筆是台灣時間 ○○、最後一筆是 ○○。請對照你在 PI 輸入的匯出起訖時間；對不上就代表時區選錯了。
- 帶時差的檔案：這份檔案的時間已經寫明時差（例如 +08:00），系統直接採用，上方的時區選項不影響保存的時間。
- 跨日光節約（醒目）：注意：這份資料的期間內，America/New_York 在 2026-03-08 切換了日光節約時間。請確認原始時間有沒有跟著切換（DCS 若全年都用標準時間，選這個時區會有一段差 1 小時）。

### 5.3 保存結果
- 有命中：**資料版本已保存。** 依你的宣告標為無效：PRES 5 筆（等於代碼 -9999，在 1 處連續出現，最長 5 列）、TEMP 1 筆（等於代碼 99999）。每一處無效值都會讓「包含它的整個評分時段」顯示「無法判讀」：不算健康也不算告警，也不能拿來建立新的正常基準。原始檔保留原值，隨時可以查。
- 只宣告、沒有命中：**資料版本已保存。** 因為多了無效值宣告，這是一個新的資料版本（和沒宣告的版本不同）。已記錄你宣告的代碼 -9999、99999；這份資料裡沒有符合的數值。
  - → TF-2（090d65e）起改成「已記錄你宣告的…；這份資料裡沒有符合的數值，沒有任何一筆被標為無效。」（第一次保存時沒有「沒宣告的版本」；取代審查 F-S8 的「0 命中也是新版本，要講清楚」）。
- 超過一半被標為無效（橘色）：注意：PRES 有 82% 的數值被標為無效，請確認代碼或量測極限有沒有填錯。
- 懷疑是真實偏移（橘色、醒目）：注意：PRES 有 1 段數值是從範圍內**逐步**越過量測上限 10（被標為無效的值是 10.04～14.0），看起來像真實的製程偏移，不像儀表故障。量測極限只能填儀表量程或物理極限；如果 10 是規格界限或操作範圍，請清空後重新保存，否則這段偏移會被當成「無法判讀」而不會告警。

### 5.4 資料版本資訊（`selected_snapshot`）
- 840 列 · 資料時間 2026-09-01 08:00 ～ 21:59（Asia/Taipei）＝ UTC 00:00 ～ 13:59 · 取樣間隔 60 秒 · 時間間隔不連續 0 處 · 無效 X 儲存格 6 個（依宣告標為無效：PRES 5、TEMP 1；其餘為原檔空白或 nan/inf 文字）。原始檔保留；尚未判定品質。
- 舊快照用了陷阱時區：注意：這份資料保存時選的時區是 Etc/GMT+8，實際代表 UTC−8（正負號和一般寫法相反）。如果原始時間是台灣時間，所有時間都差了 16 小時；請改選 Asia/Taipei 重新保存一份。（EST、CST6CDT 等名稱用對應的說明文字）

### 5.5 檢查報告（`report_view`）、驗證、候選
- 取代原句：有 2 個時段無法判讀（不算健康也不算告警）：PRES 1 個時段、共 5 筆無效值；TEMP 1 個時段、共 1 筆無效值。
- 明細（最多 10 列，其餘寫「…另有 N 個」）：11:40–11:59（Asia/Taipei）：PRES 5 筆無效值，原檔列 232–236
- 持續性提示（醒目）：有 3 個超標時段緊鄰「無法判讀」的時段。無法判讀的時段會把連續告警的計數歸零，所以這些超標是否其實持續存在，系統無法判斷；請查看曲線，必要時處理儀表後重新匯入。
- 核對紀錄：無效值宣告：代碼 -9999、99999；量測極限 PRES 0–25 bar（隨此資料版本保存）。沒宣告時寫「未宣告無效值代碼與量測極限」。
- 驗證視窗表、候選曲線 hover 的「原因」欄：PRES 5 筆無效值（原檔列 232–236），不再出現 `nonfinite_input`。
- 候選 `prepare`：訓練範圍內有儀表無效值：PRES 5 筆（原檔列 232–236；此資料版本依宣告標為無效：代碼）。系統不補值，也不刪列拼接。可改從 2026-09-01 11:57（台灣時間）之後開始，或改選其他範圍。
- 驗證未就緒（3d 的 checks 項目）：驗證範圍內有 1 個時段因儀表無效值無法判讀（PRES 5 筆，台灣時間 11:40–11:59），不能算成已驗證。請把驗證範圍改到 12:00 之後，或縮到 08:00～11:39。

### 5.6 時間與宣告的錯誤訊息（全部中文、附列號）
- 找不到時區「UTC+8」。請從清單選擇，台灣請選「Asia/Taipei（台灣）」；不要手打 UTC+8 或 GMT+8。
- 「Etc/GMT+8」的正負號和一般寫法相反，實際代表 UTC−8。請改選地區名稱，台灣請選「Asia/Taipei（台灣）」。
- 「CST6CDT」是美國中部時間，不是台灣的 CST；「EST」是固定 UTC−5，不含日光節約。請改選地區名稱，例如 Asia/Taipei 或 America/New_York。
- 第 42 列的時間是空白。系統不會補時間，請在原檔補上後重新匯入。
- 第 103 列的時間「2026/09/01 09:40」格式無法確認，請改成「2026-09-01 09:40」這種「年-月-日 時:分」的寫法；Excel 的日期儲存格也可以。
- 第 101 列的時間「2026-02-30 08:00:00」不是存在的日期或時刻，請修正原檔。
- 時間欄混用兩種寫法：第 2 列有寫時差（例如 +08:00），第 3 列沒有。請統一後重新匯入。
- 機台 R-101 第 152 列的時間「2026-09-01 10:29:00」和上一筆（第 151 列）重複。同一機台的時間要由早到晚、不能重複；系統不會自動排序或刪除。（倒序時改寫成「比上一筆早」）
- 第 5 列的時間「2026-03-08 02:00:00」在 America/New_York 剛好遇到日光節約時間切換，這個時刻不存在（或出現兩次），無法確定是哪一個。請用寫明時差的時間（例如 -05:00）或 UTC 重新匯出。
- 無效值代碼「abc」不是數字。多個代碼請用逗號分開，例如：-9999, 99999。
- 無效值代碼不能是 nan 或無限大。／PRES 的量測上限不能是無限大或 nan；不限制請留空。
- PRES 的量測下限「x」不是數字。／PRES 的量測下限要小於上限（目前是 10 ～ 0）。／TEMP 不是已選的製程參數，不能設定量測極限。

---

## 6. 評分呈現與實測影響

| 情境 | 結果 | 出處 |
|---|---|---|
| FX3（PRES 5×-9999、TEMP 1×99999），宣告代碼 | 兩個時段由 pending／healthy 改成 **unavailable**，`invalid_inputs` 指名儀表；報告由 attention（valid 15）改成 partial（valid 13、unavailable 2） | 原設計 trial B |
| 只宣告量測極限（PRES 0–10、TEMP 0–200） | 同樣抓到 | trial B |
| 乾淨資料加上宣告 | 0 命中，對正常資料零影響 | trial B |
| **誤把規格界限當量測極限**（PRES 從 3 漂到 14，填 0–10） | raw 15→7、persisted 14→6、unavailable 0→10，**最嚴重的最後 8 個時段變成無法判讀** | 紅隊 rt2 `a.*` |
| **間歇性斷線碼**（持續偏移中，每隔一個時段夾一筆無效值） | persisted **14→0**，狀態在「無法判讀／待確認」間交替，永遠不會亮紅燈 | 紅隊 rt2 `b.*` |

處理：
- 第 4 列：在匯入時用 `suspected_real_excursion` 醒目提醒，加上欄名與說明文字防範（§3.1、§5.1、§5.3）；是否要升級成「必須確認才能保存」交給使用者決定（§8 Q5）。
- 第 5 列：維持 runner 歸零（不改骨架），用 `interrupted_by_unavailable` 在報告、驗證畫面揭露（§5.5）；要不要改 runner 交給使用者決定（§8 Q3）。
- 不做「降級評分」（只用剩下的儀表算）：凍結的模型需要全部 X，少一支就要換模型或重訓，違反「不重訓、不猜」。

---

## 7. 風險與不做的事

**風險**
1. **驗證／啟用變嚴**：真實資料若零星有 -9999，宣告後含該時段的驗證範圍就是 `technical_ready=False`（既有規則）。和 3d 的「預設驗證範圍＝訓練段之後到最後一筆或整份資料」疊加後，可能出現「誠實宣告反而過不了，沒宣告卻能通過」的情況。緩解：3d 的 checks 加上具體的改範圍建議（§3.3）；規則本身由 §8 Q2 決定，**必須在 3d 實作預設範圍前裁決**。
2. **量測極限被當成規格界限**：真實偏移會變成無法判讀（§6 第 4 列）。緩解：欄名、說明、原檔最小／最大、逐步越界提醒。殘餘風險是使用者無視提醒。
3. **持續告警被打斷**（§6 第 5 列）：用 `interrupted_by_unavailable` 揭露，不改 runner。
4. **代碼和真值撞號**（例如把 0 當代碼，但某參數 0 是合法值）：保存訊息逐欄列出筆數、處數和最長連續長度；超過一半時加強警告。撞號比例常遠低於一半，所以逐欄筆數一律顯示，不只在超過門檻時才顯示。
5. **核對表只看頭尾各 3 筆**：檔案中段的時間錯誤要到保存時才會報出（但會附列號）。日光節約切換已用逐日時差比對涵蓋整段期間。
6. **逐步越界的倍數 10 是暫定值**，沒有真實廠資料驗證（NOT VERIFIED）。它只影響提醒，不影響判定。
7. **並行批次衝突**：`data_workspace`（後端與前端）可以隨時做（P0-11a）；`candidate_workspace.prepare`／`suggest`、`replay_workspace.validate` 的 checks、兩個前端的 reason 那一行，要等 3b／3c／3d 合併後才做（P0-11b，§10）。
8. **parse_file 多算最小／最大值的成本**：10 萬列 × 60 欄約 1.46 秒（紅隊實測）；256 欄的耗時 NOT VERIFIED，實作時要量並回報。

**不做（列為後續）**
- 自動偵測或「建議」可能的斷線代碼（違反「不猜」）。只顯示原檔最小／最大值這個事實。
- 文字狀態碼（PI 的 `I/O Timeout`、`Bad Input` 等）：目前仍以「含非數值，請修正原檔列 […]」擋下，不會默默收下 → §8 Q4。
- 每個參數各自一組代碼 → §8 Q1。
- 凍結值（DCS freeze）偵測：未接上 deploy 路徑，不在 P0-11 範圍。
- 曲線、報告圖、時間線的時間軸改成當地時間。
- 「固定 UTC+08:00（不含日光節約）」這類固定時差選項 → §8 Q6。
- **P1（既有問題，不在本步驟修）**：CSV 原始 frame 的 `attrs['source_rows']` 是 Python list，pandas 2.3.3 每取一欄就深拷貝一次（紅隊微基準約 76 ms 一次；`normalize_frame` 對 256 欄的檔案可能多十幾秒，端到端耗時 NOT VERIFIED）。建議改成 numpy 陣列，另案處理並附測試。本設計的新程式碼都避開逐欄 `frame[c]`。
- `float('1_000')` 會被接受成 1000（紅隊 rt1 觀察到的既有行為），不在本步驟範圍。
- 改 `runner.poll_once`、`HealthIndex`、`interface.py`（骨架，Rule 3）；補值、刪列、插補。

---

## 8. 待使用者裁決

（原 Q5「預設 Asia/Taipei、不加『已核對時間』勾選」：現場紅隊同意建議，核對表也改成固定顯示台灣時間加假設句，所以由設計者直接定案，不再列入問題。）

- **Q1 代碼範圍**：全檔共用一組（建議，最簡單；保存時逐欄列出命中數，撞號看得出來）／每個參數各自一組。
- **Q2 驗證範圍含無法判讀時段**（**要在 3d 實作預設範圍之前裁決**）：(a) 維持「含任何無法判讀時段就不能啟用」，畫面具體建議改到哪一段（建議）；(b) 無法判讀時段另計，有效時段夠就能啟用，但誤報率的分母要排除這些時段，畫面列出排除了幾段並以橘色標示（要動 3c／3d 的關卡）。
- **Q3 持續告警遇到無法判讀時段**：實測持續偏移中每隔一段夾一筆斷線碼時，持續告警從 14 段變成 0 段、永遠不會亮紅燈。(a) 維持歸零，報告與驗證畫面醒目揭露「有 N 次超標被無法判讀時段打斷」（建議，P0 先做這個）；(b) 改成「跳過：不歸零也不累加」，要改 runner，影響首頁和時間線，建議另案。
- **Q4 文字狀態碼**：要不要讓匯入者也能宣告文字代碼（例如 `I/O Timeout`）並標為無效？實作不難，但需要現場確認 PI／DCS 匯出實際會出現哪些文字。
- **Q5 量測極限的保護強度**：偵測到「數值從範圍內逐步越過界線」（像真實偏移）時，(a) 只醒目提醒、照樣保存（建議）；(b) 必須勾選「我確認這是儀表量程，不是規格界限」才能保存。
- **Q6 固定時差選項**：海外有日光節約的廠，如果 DCS 全年用標準時間，拿掉 Etc/GMT±N 之後就沒有正確的選項可選。(a) 先不做（建議；台灣與中國沒有日光節約）；(b) 加上標示清楚的「固定 UTC+08:00（不含日光節約）」白名單選項，內部對應 Etc/GMT-8。

---

## 9. 測試清單（紅→綠；先寫測試。用新檔，避免和並行批次衝突）

新檔：`tests/test_data_workspace_invalid.py`（後端）、`tests/test_data_workspace_time.py`（時間）、`tests/test_data_workspace_ui_p011.py`（畫面）。P0-11b 的測試在 3b／3c／3d 合併後加到 `tests/test_candidate_workspace_p011.py`、`tests/test_replay_workspace_p011.py`（新檔）。

**無效值宣告**
1. `test_declared_sentinel_window_is_unknown_not_healthy`：用真的 HealthIndex bundle 跑 FX3 情境。沒宣告時，該時段仍被評分（不宣告就不動）；宣告後該時段 `status=='unavailable'`、`raw_alarm is None`，`invalid_inputs` 指名 PRES 5 筆（原檔列 232–236）、TEMP 1 筆。**WHY**：儀表斷線不能被算成健康。
2. `test_measurement_limits_keep_boundary_values_and_separate_blank_and_nan_text`：量測極限 0–10 時，-9999 被標為無效，剛好 0 和 10 不被標；`declared_invalid` 裡 `blank`（空白格）、`nonfinite_text`（'nan'、'inf'、'1e400'）、`out_of_range` 三類分開計數。**WHY**：不能誤殺界線上的真值；分類錯了，追溯時就說不清楚。
3. `test_declared_values_are_nan_not_dropped_and_no_hidden_side_channel`：列數和 `source_row` 不變；只有宣告的格子變成 NaN，其餘值逐位元相同；`summary.declared_invalid` 的筆數、`runs`、`longest_run`、`first_rows` 正確；`read_snapshot` 回傳的 frame `attrs == {}`；10,000 個宣告無效格的快照，資料檔 payload 只有 `schema_version` 和 `columns` 兩個鍵。**WHY**：不補值也不默默剔除；大量無效格不能拖慢評分。資料紅隊實測，attrs 裡放 list 會讓每個時段多花約 100 ms；用結構斷言取代計時，避免 CI 抖動。
4. `test_undeclared_snapshot_identity_and_data_are_byte_identical`：identity 和 `data_sha256` 要等於**先在 f236ca1 上跑出來、寫死在測試裡的值**；`invalid_codes` 為 None 或 `[]`、`valid_ranges` 為 `{}`、`{'pressure': [None, None]}`、`{'pressure': ['', ' ']}` 時，都回傳同一個快照 id，快照數仍是 1。**WHY**：報告、候選、使用中版本都靠快照 id 互相引用。
5. `test_declaration_identity_is_canonical`：`[-9999, 99999]` 和 `['99999', '-9999.0']` 同一個 id；`[0.0]` 和 `[-0.0]` 同一個 id，而且存下的 mapping JSON 是 `0.0`；和沒宣告的 id 不同；宣告了但 0 命中仍是不同 id，且 mapping 留有宣告。**WHY**：同一個解讀不能因為輸入順序或負零分裂成兩個版本。
6. `test_invalid_declaration_errors_are_plain_chinese`：代碼填 `abc`、`nan`、`inf`，上限填 `inf`、`nan`，下限 ≥ 上限，範圍設在非 X 欄，都要拋出含中文、指名值或欄位的 ValueError，而且不含 `could not convert`、`Out of range float values`、`invalid literal`。**WHY**：看不懂的訊息等於沒擋。
7. `test_report_names_instrument_and_keeps_declaration`：走 `DataWorkspace.evaluate` 完整路徑。報告的 `result.invalid_inputs` 以模型參數名列出來源欄和筆數；`report.snapshot.mapping.invalid_codes` 和 `summary.declared_invalid` 都在；重開報告內容相同。**WHY**：需求 (2)(4)。
8. `test_range_declaration_does_not_silently_hide_real_excursion`：用紅隊 rt2 的情境（PRES 從 3 漸漂到 14，量測極限 0–10）→ `declared_invalid['PRES']['suspected_real_excursion'] >= 1`，保存訊息含「看起來像真實的製程偏移」；對照組（99999 斷線碼，量測極限 0–200）→ `suspected_real_excursion == 0`。**WHY**：量測極限若被填成規格界限，會把最該抓的偏移變成「無法判讀」；如果系統對這件事保持沉默，就違反成功判準第 2 條。
9. `test_intermittent_unavailable_breaking_persistence_is_disclosed`：rt2 的「每隔一段夾一筆斷線碼」情境 → `result['interrupted_by_unavailable'] > 0`，報告畫面含「是否其實持續存在，系統無法判斷」；乾淨資料不出現這個鍵。**WHY**：宣告本身可能讓紅燈永遠停在待確認（persisted 14→0）；不揭露的話，使用者會以為沒事。

**時間與時區**
10. `test_zone_traps_are_rejected_for_naive_times`：沒寫時差的時間配上 `Etc/GMT+8`、`EST`、`CST6CDT`、`Factory`、`GMT+0`，都拋中文錯誤（Etc/GMT+8 的訊息含「UTC−8」「Asia/Taipei」；CST6CDT 的訊息含「美國中部」）。**WHY**：這些名稱合法，換算卻會默默差 1 到 16 小時。
11. `test_zone_names_accepted_before_still_accepted`：`asia/taipei`、`ROC`、`US/Eastern` 照常保存，換算結果和 identity 等於在 f236ca1 上寫死的值。**WHY**：既有流程用同一組設定重新匯入時，不能突然被拒，身分也不能改變。
12. `test_unknown_zone_message_is_plain`：`UTC+8`、`Taipei`、`GMT+8`、`''` → 中文訊息、含使用者輸入的字，不含 `invalid literal`、`UnknownTimeZoneError`。
13. `test_aware_strings_and_excel_native_times_unchanged`：帶 +08:00 的字串，選任何時區（含 `Etc/GMT+8`）時 start 都是 `…T00:00:00+00:00`；Excel 原生日期 08:00 配 Asia/Taipei → 00:00Z，identity 等於寫死的值。**WHY**：既有正確行為不能變。
14. `test_time_errors_name_the_source_row`：參數化 blank、`2026-02-30`、`2026/09/01 09:40`、重複、倒序、混用時差寫法，CSV 和 XLSX（含表頭列＝2、中間空白列）都要檢查。訊息要含正確的「第 N 列」，而且不含 `timestamp must be`、`day is out of range`。順序檢查仍經過 `time_index(ordered=True)`：monkeypatch 讓它拋例外，確認是由它觸發的。**WHY**：十萬列的檔案沒有列號就找不到錯誤；規則不能偏離 preprocess/temporal 的定義。
15. `test_dst_gap_and_overlap_name_row_and_reason`：America/New_York 的 2026-03-08 02:00 和 2026-11-01 01:30 → 中文、含列號和「日光節約」。
16. `test_clock_preview_matches_saved_conversion_and_shows_taipei`：`clock_preview` 的 UTC 欄等於 `create_snapshot` 之後的 `summary.start/end`；選 zone=UTC 時台灣時間欄等於原值 +8 小時，假設句含「改選 UTC」；期間跨過 2026-03-08 的 America/New_York 檔案，`dst_changes` 含 2026-03-08。**WHY**：核對表必須能讓人一眼看出「檔案其實是 UTC」這個最常見的錯誤；原設計的「當地時間」欄對沒寫時差的時間永遠等於原值，看不出錯。
17. 既有的 `test_time_is_real_unique_ordered_within_machine`、`test_missing_date_or_ambiguous_date_is_not_invented` 必須照舊通過。

**畫面**
18. `test_timezone_dropdown_is_curated_and_searchable`：`dm-timezone` 是 Dropdown，`value=='Asia/Taipei'`，第一個選項是 Asia/Taipei，`searchable`，`search_order=='original'`；選項不含任何 `Etc/`、`US/`、`CST6CDT`、`EST`、`Factory`、`ROC`；Asia/Taipei 的 `search` 含 `UTC+8` 和 `台北`；**每個選項都能被 `pd.Timestamp('2026-07-01 08:00').tz_localize(value)` 換算**，也都通過 `_zone`。**WHY**：選單裡不能有選了一定報錯、或意思相反的名稱。
19. `test_clock_check_callback_shows_assumption_and_taipei_column`：用假的 `dm-parsed` edges 呼叫 callback：輸出含原檔列、UTC、台灣時間和假設句；壞時區顯示中文錯誤。
20. `test_parse_file_edges_never_break_preview`：edges 含 `datetime.time`、`date`、None、數字時，`parse_file` 成功，值都轉成字串。**WHY**：Excel 只有時間的儲存格不能讓整個預覽壞掉。
21. `test_declaration_fields_empty_and_fullwidth`：`declaration_fields('', 上下限都是 '' 的單位列)` 回傳 `{}`；`'−9999，99999'` → 兩個代碼。
22. `test_units_table_keeps_inputs_and_shows_raw_extremes`：增刪 X 之後，已填的單位和上下限都保留；原檔含 -9999 時，PRES 的「原檔最小」顯示 -9999 和原檔列 232。**WHY**：預覽只有 8 列；如果看不到 -9999，工程師根本不知道要宣告。
23. `test_save_message_lists_per_column_hits_runs_and_new_version`：保存訊息逐欄列出筆數、處數和最長連續長度；宣告了但 0 命中時含「新的資料版本」。
24. `test_report_view_lists_unknown_windows_by_instrument`：有 `invalid_inputs` 的報告畫面含「PRES」「無法判讀」「-9999」；沒有這些鍵的舊報告照常顯示（既有的 `test_report_uses_its_own_snapshot_model_and_unknown_quality` 不變）。
25. `test_snapshot_info_local_time_and_legacy_trap_warning`：資訊列含當地時間和 UTC 起訖；mapping 時區為 `Etc/GMT+8` 時含「UTC−8」警告，`EST` 時含對應警告。

**P0-11b（3b／3c／3d 合併後）**
26. `test_candidate_training_with_declared_invalid_is_blocked_with_rows_and_restart`：`prepare` 的錯誤訊息含「PRES」「5」「原檔列」，以及可以改從哪個時間開始；避開那段之後可以建立。
27. `test_suggest_never_proposes_range_with_invalid_rows`：含 NaN 的資料，`suggest` 回傳的訓練範圍拿去 `prepare` 一定成功。**WHY**：避免「建議 → 被擋」的來回。
28. `test_validation_with_invalid_window_explains_and_suggests_range`：`validate` 的範圍含宣告無效時段 → `technical_ready is False`；`checks` 有一項 `code=='invalid_inputs'`、`ok is False`，text 含儀表名、台灣時間時段和建議範圍；`prepare_change` 的錯誤訊息含這段文字，**不只是通用句**。若 Q2 改判為 (b)，這條要跟著改。
29. `test_replay_and_candidate_views_show_chinese_reasons`：驗證視窗表和候選 hover 不出現 `nonfinite_input`，而是含「PRES 5 筆無效值」。

**關卡**：`pytest tests/` 全綠（現行基線加上新增測試）；mypy 不新增錯誤（用 `scratchpad\p4\cmp2.py` 比對）。

---

## 10. 實作順序與交接

- **P0-11a（隨時可做，衝突面最小）**：`src/health_index/deploy/data_workspace.py`、`frontend/data_workspace.py`、`pyproject.toml`、`requirements.txt`，以及測試 1–25。開工前先確認 3d 是否也改到 `data_workspace`（step3 定稿 §7 列的是 replay_workspace 和 frontend/replay_workspace）。
- **P0-11b（3b、3c、3d 都合併之後）**：`candidate_workspace.prepare` 的訊息、`suggest` 的 NaN 斷點、`replay_workspace.validate` 的 checks 項目、`frontend/replay_workspace.py` 和 `frontend/candidate_workspace.py` 各一行，以及測試 26–29。
- **需要主代理現在就轉告的事項**：(1) 給 3b 實作者：suggest 要把含 NaN 的列當成斷點（§3.2）；(2) 給 3d 實作者：checks 的 `{code, ok, text}` 結構要讓後續批次能追加項目，而且 `prepare_change` 要列出所有未通過項目的 text；(3) **Q2 要在 3d 實作預設驗證範圍之前請使用者裁決**。

---

## 11. 紅隊意見處理表

### 資料正確性與相容性紅隊（rt_data）

| # | 意見 | 處理 | 說明 |
|---|---|---|---|
| D-M1 | 旗標以 list 放在 attrs，評分非常慢 | **接受，改得更徹底** | 完全拿掉 attrs 旗標和 payload 的 `invalid_flags` 鍵（也採納現場紅隊的 F-S2）。逐窗只用 NaN 和 `source_row` 計算，分類只放在快照 summary。測試 3 用結構斷言（attrs 為空、payload 只有兩個鍵）守住，不用計時，以免 CI 不穩定。 |
| D-M2 | 合理範圍會把真實偏移變成無法判讀 | **接受（五點全做）** | (1) 改名為「量測下限／上限」，說明寫明不可填規格界限；(2) summary 記 `out_of_range_values` 的最小與最大值和筆數；(3) `suspected_real_excursion` 確定性規則，醒目提醒、不擋；(4) 測試 8；(5) 寫進 §6、§7 風險 2，另立 §8 Q5。 |
| D-M3 | 間歇斷線讓持續告警永遠不成立 | **接受** | Q3 附上 14→0 的實測數據；新增 `interrupted_by_unavailable`，報告和驗證畫面醒目揭露；測試 9。 |
| D-M4 | 時區清單含 Factory 和固定時差陷阱，570 項有誤 | **接受（和 F-M2 合併）** | 母集改用 `pytz.common_timezones`，再依 F-M2 篩掉舊別名：418 個區域/城市名稱加 UTC（設計者 tzcheck.py 實測，全部能換算）。後端用 pytz 為準，加 `zone_trap` 拒收清單。「570 項」已更正，原風險 6 已不存在。 |
| D-M5 | 驗證、候選畫面仍顯示英文 nonfinite_input | **接受** | 新增後端純函式 `reason_text`，兩個前端各改一行（§3.5），列入 P0-11b 交接，不再寫「本步驟不改」。 |
| D-S1 | 正負零正規化 | 接受 | `_invalid_rule` 把所有數值 `+0.0`；測試 5。 |
| D-S2 | 上下限填 inf／nan、空字串 | 接受 | inf／nan 以中文拒收；`''` 和空白字串等於沒填；測試 4、6、21。 |
| D-S3 | nan/inf 文字被歸成「原檔空白」 | 接受 | 宣告時 summary 分開計 `nonfinite_text`；沒宣告時文字改成「原檔空白或 nan/inf 文字」；測試 2。 |
| D-S4 | 時區名稱大小寫 | **部分接受，改用更相容的做法** | 不拒收。後端用 pytz（不分大小寫）驗證，`asia/taipei` 照常接受、identity 不變，比「拒收並提示正確寫法」更不會打斷既有流程；測試 11。 |
| D-S5 | 跨日光節約提示；固定時差選項 | 接受／轉給使用者 | `clock_preview.dst_changes` 用逐日時差比對、只用公開 API，醒目提示；固定時差選項列為 §8 Q6。 |
| D-S6 | edges 遇到 datetime.time 會壞掉 | 接受 | 只有 datetime／date／Timestamp 用 isoformat，其他一律 `str()`，並包 try；測試 20。 |
| D-S7 | tzdata 相依 | **部分接受，換一種解法** | 改用 pytz 驗證後不依賴 tzdata；改在相依清單明列 `pytz`（程式直接 import，pandas 3 不保證會裝）。 |
| D-S8 | suggest 的 NaN 斷點應為必做 | 接受 | §3.2 改成必做，§10 列為現在就要轉告 3b；測試 27。 |
| D-S9 | Q2 若放寬，誤報分母要排除 unavailable | 接受 | 寫進 Q2 選項 (b)。 |
| D-S10 | 共用代碼時逐欄列出命中數 | 接受 | 保存訊息一律逐欄列出（§5.3）；測試 23。 |
| D-S11 | 既有的 `attrs['source_rows']` 深拷貝 | 接受，列為 P1 | 本步驟不修（Rule 3）；新程式碼用 `to_numpy` 避開；§7 已列出。 |

### 現場操作與簡單性紅隊（rt_field）

| # | 意見 | 處理 | 說明 |
|---|---|---|---|
| F-M1 | 「當地時間」欄對沒寫時差的時間永遠等於原值，看不出錯 | **接受** | 改成固定的「台灣時間（工廠時鐘）」欄，加上假設句和「第一筆／最後一筆的台灣時間，請對照 PI 匯出起訖」；帶時差的檔案維持原樣；測試 16、19。設計者確認原 trial 的 Etc/GMT+8 預覽確實「當地＝原值」。 |
| F-M2 | 清單含 CST6CDT 等陷阱、舊別名、Factory，搜尋不到 UTC+8 | **接受** | 只留區域/城市名稱加 UTC，`search` 別名加上 UTC+8、台北、北京等；`search_order='original'`（已確認 Dash 4.4.1 支援）；後端 `zone_trap` 拒收 POSIX 規則名稱和 EST、MST、HST；測試 10、18。舊別名（ROC 等）雖從選單移除，後端仍接受（見 D-S4），所以舊流程的 identity 不受影響。 |
| F-M3 | 「合理範圍」會被填成規格界限 | **接受** | 和 D-M2 一起處理：改名為「儀表量測極限」、加上說明文字、保存訊息提醒、測試 8。mapping 鍵名維持 `valid_ranges`，docstring 寫明是「儀表物理量程」。 |
| F-M4 | 選填欄沒有線索，FX3 會原樣重現 | **接受** | 單位表加「原檔最小（列）／原檔最大（列）」唯讀欄，緊鄰量測極限欄；parse_file 用 `to_numpy` 計算；成本已列 Rule 6 回報義務；測試 22。只陳述事實，不自動建議代碼，和「不猜」不衝突。 |
| F-M5 | 驗證未就緒原因沒人負責；和 3d 預設範圍疊加 | **接受** | Q2 標明要在 3d 前裁決；P0-11b 在 3d 的 checks 追加 `invalid_inputs` 項目，附具體範圍建議（§3.3）；測試 28；§10 列入轉告事項。 |
| F-S1 | 保留 time_index(ordered=True) | 接受 | 只在例外路徑定位列號；測試 14 用 monkeypatch 證明順序檢查仍由 time_index 觸發。 |
| F-S2 | 簡化分類旗標、拿掉 attrs | 接受 | 見 D-M1。 |
| F-S3 | 警告門檻改用時段來看 | 接受 | 保存訊息一律列出處數和最長連續長度，並說明「每一處都會讓整個時段無法判讀」；「超過一半」降為加強警告。 |
| F-S4 | suggest 必做，prepare 附可改用的起點 | 接受 | §3.2、§5.5；測試 26、27。 |
| F-S5 | 表單版面 | 接受 | 「儀表無效值（選填）」小標題；6 欄單位表；dm-grid 不動。 |
| F-S6 | 時區說明寫 PI；search_order | 接受 | §5.1；§3.4。 |
| F-S7 | 同意 Q1、Q3、Q4、Q5 的建議 | 接受 | 原 Q5 由設計者定案並從問題清單移除（前提 F-M1 已做到）；Q1、Q3、Q4 保留給使用者確認，Q3 補上實測數據。 |
| F-S8 | 0 命中也是新版本，要講清楚 | 接受 | §5.3；測試 23。 |

依 CLAUDE.md「審核獨立性」：本定稿已經過兩個視角的獨立紅隊，但上表的處理（尤其是新加的 `suspected_real_excursion` 規則、`interrupted_by_unavailable` 的定義、pytz 驗證策略）是設計者自己的推理，尚未被獨立複審。實作前或實作後的驗證階段，建議由主代理另派一位未接觸本推理的驗證者，用紅隊 rt2 的情境重跑測試 8、9 的數據。
