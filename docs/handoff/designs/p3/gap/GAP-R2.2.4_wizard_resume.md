# GAP-R2.2.4 建模精靈關掉或重新啟動服務後可以接著做（缺口功能批設計）

- 日期：2026-10-14（初稿）；同日修訂（第 2 版）。來源：`docs/handoff/designs/p3/P3-10_full_acceptance.md` §3.6.3「① R2.2.4 建模精靈關掉或重啟後接著做｜無｜開功能批」；使用者 2026-10-14 裁決 P3-10 Q1 (a)（47 項上線必要、缺口功能批可以和 P1、P2 並行設計）。
- 基準程式：分支 `fix/p0-2026-10` @ **`067e863`（HEAD）**。工作樹裡 UI-G4 批次未 commit 的 `frontend/`、`src/`、`tests/` 改動**不列入依據**。一律以「檔案:函式」定位，行號只是參考。
- 狀態：**修訂稿**。初稿經兩位獨立紅隊（技術正確與相容；現場落地與簡單性）審查，兩位都判「改了再用」；本版逐條處理（§12），並列出初稿漏掉與審錯的地方（§13）。**本版新改的做法沒有經過第二輪紅隊**：建模日誌改成獨立小檔、精靈上方提示代替「自動接著做」、「載入完成」改用「設定全部對上」判斷（不再用 20 秒逾時）、只在換關與離開精靈時保存。依 CLAUDE.md「審核獨立性」，回填 `post_p2_plan.md`／`README.md` 或動工前，主代理要再派 ≥2 視角只審這幾處。
- 本設計者唯讀，只寫本檔。量測：初稿在 `scratchpad\p3gap\R2.2.4\`；修訂時複核在 `scratchpad\p3gap\r224_rev\`（`git archive HEAD` 複本、`data/tep` 唯讀副本、`HEALTH_INDEX_DATA_DIR`／`MODELS_DIR` 設到自己的 `run` 目錄並 assert、印出 `health_index.__file__` 確認在複本內；探針 `probe\recheck.py`、`cbkeys.py`、`writers.py`、`chain.py`）；紅隊探針在 `scratchpad\p3gap\rt_r224_tech\probe\`。沒有啟動網頁伺服器。量測後核對：`data/workspace/catalog.sqlite3` sha256 仍為 `af899543…0f808f6e`，`data/models` 不存在。

---

## 0. 白話摘要

### 要解決什麼

- **建模做到一半，進度只記在這個瀏覽器分頁裡。** 按 F5、關掉瀏覽器、換一台電腦，進度就沒了，要從第①關重新選資料、勾參數、選正常基準段、填每段筆數。已經建好的「待啟用版本」其實還在系統裡，但精靈接不回去。
- **按「建立模型」之後服務被關掉**（例如有人關了視窗、電腦重開），分兩種：
  - **比較常見**：新增產線時按了「建立模型」，在等驗收的那幾秒（實測合成資料約 4 秒、TEP 示範資料約 12 秒）裡服務被關 → 留下一條**沒有任何模型的產線**。可以在監控設定手動移除，不是死路，但很容易被忽略。為既有產線建模時遇到同樣情況，什麼都不會留下。
  - **很少見**：剛好在「模型檔寫完、登錄還沒寫」那一瞬間（毫秒級）被關 → 模型檔留在資料夾，**下次同一條線建模會被擋下**「模型檔已存在…請工程師…移到別處後重試」，現場人員走不下去，要找工程師。
- 這是 64 項需求的 **R2.2.4**（上線必要、原型 35 核心之一）裡**上線前一定要過的 3 個小項**：①關掉瀏覽器或重開服務後回到原來那一關、前面的設定都在；②過程中左側選單一直停在同一項；③存檔途中出事，重開後不留孤兒紀錄。

### 做完會怎樣

- 精靈每次按**「下一關」「上一關」或離開精靈畫面**時，把進度存在伺服器上（不是這台電腦的瀏覽器），畫面寫「已保存（15:41:02）」。**還沒按下一關的那一關的改動，關掉瀏覽器就不會留下**——畫面上會寫明。
- 「監控設定」頁多一區 **「未完成的建模」**：列出每份沒做完的建模——哪條線、做到第幾關、建好了沒、誰開始的、誰最後改的、日期與時間。按 **「接著做」** 就回到原來那一關：資料、參數、選段方式與段落、每段筆數、這條線的停機門檻值都在；已經建好的待啟用版本和它的驗收結果也接得回來。
- 從產線按「建立／更換模型」或按「新增監控產線」時，精靈照常從第①關開始，但**上方會提示**「這條線有一份王小明 10/14 15:20 做到第③關的建模〔接著做〕」，**要接才按**——不會自動把很舊的、別人的、已經做完的帶進來。
- 接著做時，要**重新填**的是：自家資料第②關「我確認…」兩個勾選與依據、停機門檻的理由；姓名一律用頁首「目前使用者」（不會把上一個人的名字帶回來）。頁首還沒填名字時會先提醒。
- **服務重新啟動時自動收拾中斷的建模**：版本其實已經存好的，記下來（之後接著做會接回）；存到一半的模型檔搬到旁邊的資料夾（**不刪除**），不再擋住下一次建模；這次剛建、一個版本都沒有的新產線收回（和現在「建模失敗不留空殼」同一套規則）。
- 兩個分頁（或兩個人）同時改同一份時，**不會互相蓋掉**：後改的那個分頁會看到說明並停止保存；它仍可以按「建立模型」，版本照常存成待啟用，只是不記進那份建模。
- 已經啟用為現役、被其他版本取代、或產線已移除的草稿**自動結束**，不再出現在清單和提示裡（紀錄留著）。

### 花多少

- **3 個開發批，先做最要緊的**：批 1 建模中斷的收拾（後端加建模紀錄，沒有新畫面，小）；批 2 換關保存、清單、接著做第①～③關、放棄（最大，估計約和 UI-L2、UI-L3 同級——那兩批各約 1,000～1,300 行含測試；NOT VERIFIED）；批 3 接回已建好的版本（第④／⑤關）。
- **執行成本**（實測）：每次保存約 4～8 毫秒，一次建模大約存 5～10 次。接著做時要重算一次「自動建議的正常基準段」：TEP 示範資料全選參數約 7 秒、有取消勾選參數時約 13～14 秒（自家資料未量）；這段時間精靈上方寫「正在載入上次的建模設定」，不能按「建立模型」。首頁燈號、自動監控、評分的計算量**不變**。
- 硬碟：每份草稿約 2～5 KB；中斷留下的模型檔每個約 100～300 KB（只有「很少見」那種情況才會有）。
- **不需要動偵測器數學。**
- **要您決定 3 件事**（§9），都附建議：什麼時候做、批次品質模型精靈要不要一起、從產線進精靈時要不要自動接著做。其餘幾件已照您先前的裁決定好（§9 末段），要改請指名。

---

## 1. 需求原文與現況

### 1.1 原文（照錄 `docs/handoff/designs/p3/sources/tree_full.txt`；LF 正規化 sha256 `17a6fdb5…08b8`，本設計者重算相符）

- **id**：R2.2.4　**priority**：must　（原型 35 核心 ★）
- **statement**：「建模是現場工程師能獨立走完的單一導引流程，入口有三種：新建；從事件「接受為新常態」進入（按鈕由 R5.3.1 提供）；從既有版本衍生（換新資料、改參數、儀表校正後的偏移修正）。後兩種入口會預填基準段或設定，並在候選的「來源」欄記錄事件編號或來源版本。流程在同一個工作區依固定步驟進行：選資料 → 圈基準段 → 選變數 → 建立 → 驗收證據 → 送審；步驟提示與按鈕依 R0.4.2。進度在伺服器端自動保存，瀏覽器關閉或程序重啟後，可以從原步驟續做。草稿有擁有者：其他人開啟時為唯讀，擁有者可以移交（例如交接班），移交留紀錄。多步存檔具原子性，中途失敗不留半成品。任何入口產生的都是新候選，不會改動現役版本（R2.4.1）。」
- **first_principle**：「建模常被現場打斷。20 分鐘的工作，若因跳頁、關瀏覽器或重開機而遺失，人就不會再用。兩人同時改同一份草稿，會互相覆蓋。「新常態」如果沒有合法出口，現場只會用靜音或調鬆門檻來規避。」
- **acceptance**：「在第 5 步關閉瀏覽器，以及在第 5 步殺掉程序後重啟：兩種情況都回到第 5 步，前 4 步的設定都保留。全程左側導覽的選中項不變。在寫完工件、寫入中繼資料之前注入失敗：重啟後沒有孤兒紀錄。第二位工程師開啟同一份草稿：唯讀；移交後可以編輯，紀錄查得到。從事件進入：基準段已預填事件之後的生產時段，候選的來源欄顯示事件編號。」
- **審查者精簡版對這一項的說明**（`docs/handoff/designs/p3/sources/review_extract.json` `phase2_redteam[1].overbuilt_leaves[13]`，本設計者已核對原文）：降為「must-lite：單一入口導引加上重啟可續做。衍生入口與草稿移交降為 later。」理由句的後半是「原型只需單一入口的導引流程，加上中斷可續做；這也是 batch-AVM 精靈本身。」——**也就是審查者把 9 步批次精靈看成這一項的精靈**。P3-10 §1.3 判 R2.2.4 現況時只看「5 步精靈」，兩者讀法不同，見 §2.2、§9 Q2。

**子項切分**（P3-10 §3.2.1 的演算法：依「。」切；本設計者用腳本重切，5 句）與分級（P3-10 §3.6.2，使用者 Q1 (a)）：

| 子項 | 原文 | 級別 | 本設計 |
|---|---|---|---|
| R2.2.4-a | 在第 5 步關閉瀏覽器，以及在第 5 步殺掉程序後重啟：兩種情況都回到第 5 步，前 4 步的設定都保留。 | **必要** | 做（批 b、c） |
| R2.2.4-b | 全程左側導覽的選中項不變。 | **必要** | 做（新路徑都停在「監控設定」；既有對應已有測試，§6） |
| R2.2.4-c | 在寫完工件、寫入中繼資料之前注入失敗：重啟後沒有孤兒紀錄。 | **必要** | 做（批 a） |
| R2.2.4-d | 第二位工程師開啟同一份草稿：唯讀；移交後可以編輯，紀錄查得到。 | 限期（`SHIFTS`） | 不做；本設計只「偵測衝突、不互相蓋掉」，留下建立人、最後修改人與事件紀錄供日後擁有者與移交使用；**不做任何會在 -d 時要反轉的行為**（例如自動把別人的草稿帶進來，§9 Q3） |
| R2.2.4-e | 從事件進入：基準段已預填事件之後的生產時段，候選的來源欄顯示事件編號。 | 限期（`SHIFTS`） | 不做（依賴 R5.3.1「接受為新常態」按鈕，同為限期） |

- 「第 5 步」的讀法：原文流程有 6 步（選資料→圈基準段→選變數→建立→驗收證據→送審），第 5 步是「驗收證據」；本系統精靈是 5 關（①資料與參數、②正常基準段、③每段筆數、④建立模型並驗收（含啟用）、⑤完成）。**兩種讀法都滿足**：接著做回到「存檔時所在的那一關」，包括第⑤關；第④關的驗收結果與第①～③關的設定都接回來（§10 第 3 點）。
- statement 裡有、acceptance 裡沒有的要求（P3-10 §3.2.1：不判定）：三種入口中的「從事件」「改參數／儀表校正衍生」、步驟順序與「送審」、草稿擁有者。本設計不做（§2.2）。「任何入口產生的都是新候選，不會改動現役版本」HEAD 已成立（P0-6、3c：一律存成待啟用版本）。

### 1.2 現況（以 HEAD `067e863` 為準）

| 項目 | 現況 | 路徑:函式 |
|---|---|---|
| 精靈畫面與關卡 | 5 關；「下一關」在第①關檢查至少 2 個參數、第④關要有建好的模型才能到第⑤關 | `frontend/demo_app.py:_wizard_view`、`_render_steps`、`_wstep`；`frontend/workbench.py:legacy_next` |
| 進度存在哪裡 | 全部在瀏覽器分頁記憶體：`wstep`、`wiz-proc`、`wiz-created`、`wizard-bundle`、`wizard-pending`、`golden-spec`、`auto-runs`、`preview-store` 等 `dcc.Store` 都**沒有** `storage_type`；第①～③關的輸入框沒有 `persistence` | `frontend/demo_app.py` 版面；P1-UI-G4 規格 L63 也記錄「按 F5 重新整理才清空」 |
| 同一分頁暫離再回來 | 「監控設定」的「繼續上次的基準設定」：只換畫面，分頁裡的一切都保留（含第②關勾選）；只在這個分頁有進度、產線沒被移除時可按 | `demo_app.py:_settings_view`、`_resume_ready`、`_route`（`settings-resume`→`wizard`） |
| 重新整理或用新分頁開 `?page=wizard` | 改開「監控設定」，標題「建模精靈沒有進行中的進度」，說明「…已改開監控設定，請從這裡重新開始。」 | `demo_app.py:_url_target`、`_URL_NO_WIZARD`、`_sync_url`；`tests/test_line_page_l2.py` T-U5 `("?page=wizard", "settings", None, "建模精靈")` |
| 進精靈時會清空的 callback | 以 `wiz-proc` 為 Input 的 11 個（`app.callback_map` 實測，初稿、紅隊、修訂者三次一致）：`_fwer_try`、`_golden_preview`、`_invalidate_legacy`、`_reset_wiz_confirm`、`_reset_wiz_created`、`_reset_wiz_stopgap`、`_resume_ready`、`_wiz_api_range_reset`、`_wiz_bind`、`_wiz_source`、`_wiz_stopgap_box` | 同檔各函式 |
| 「新增產線」不沿用上一次的資料（G2 V8） | `_wiz_source` 被 `wiz-proc` 觸發、而且不是為既有產線建模時，若沒有 `preset` 就把資料清成 None；`_wiz_bind` 在「這次精靈已建立產線」分支對資料與資料來源都回 `no_update` | `demo_app.py:_wiz_source`、`_wiz_bind`；`tests/test_ui_residue_g2.py` T-V13 |
| 誰會寫這些值（修訂者 `callback_map` 實測） | `dataset.value`：`_wiz_bind`、`_wiz_source`；`feature-sel`、`window`、`golden-range`、`golden-segs`：`_on_dataset`；`golden-mode`：`_golden_modes`、`_auto_golden`；`golden-spec`：`_golden_preview`；**`auto-runs`：只有 `_auto_golden`（按「重新自動挑選」）**；**`wiz-name.value`：沒有任何 callback**；`policy-refresh`：只有 `_policy_saved_refresh`；`wstep`：`_enter_wizard`、`_open_step`、`_wstep`、`_invalidate_legacy` | 探針 `r224_rev\probe\writers.py`、`cbkeys.py` |
| 「重設成同一個值也會連鎖重跑」 | Dash 不比對值，寫同一個值照樣觸發下游（P1-UI-G3 兩位驗證者在瀏覽器實測） | `docs/devlog/2026-10-11.md`「驗證」；`tests/test_ui_priority_shell_g3.py` T-E12 |
| `_invalidate_legacy` | 6 個 Input（`wiz-proc`、`dataset`、`feature-sel`、`golden-spec`、`window`、`wiz-name`）**任一被寫入**就把建好的版本從精靈拿掉；**每次都寫 `wstep`**（`wiz-proc` 觸發→1，其他→最多 4） | `demo_app.py:_invalidate_legacy` |
| 判斷規則存檔後 | `policy-refresh` 讓 `_golden_preview` 重送同一個選段規格，間接觸發 `_invalidate_legacy` 把建好的版本拿掉；啟用區 `_wizard_activation` 另以 `policy-refresh` 為 Input 重算 | `demo_app.py:_golden_preview`、`_wizard_activation` |
| 輸入框送出時機 | `wiz-sg-value` 有 `debounce=True`；`wiz-name`、`wiz-sg-reason`、`window` 沒有（每打一字送一次） | 修訂者 `probe\recheck.py`（走訪 `app.layout`） |
| 第②關「我確認…」區塊 | 只有自家資料（`_wsd.is_own`）才顯示 | `demo_app.py:_golden_modes`（`wiz-confirm-box` 的 style） |
| 建模存檔的步驟 | `_build` →（新產線）`demo.create_process` →（有衝突時）`demo.set_line_policy` → `demo.build_model_for_process`：驗收 → `save(bundle, path)` 寫模型檔 → `AssetStore.record_build(activate=False)` 寫登錄 | `demo_app.py:_build`；`src/health_index/deploy/demo.py:build_model_for_process`（`save` 約 L1465、`record_build` 約 L1470） |
| 建模失敗時 | 拋例外、沒存檔、模型檔已存在、寫停機門檻失敗四個出口，都把這一下新建的產線收回（軟刪除、留稽核） | `demo_app.py:_discard_new_line`；`demo.py:discard_new_process`（P1-UI-G3） |
| **程序在建模途中被關掉** | 上面的收回只在 Python 例外時執行。程序被殺時：①驗收途中（數秒）→ 新產線留下沒有模型的空殼（既有產線什麼都不留）；②模型檔寫完、登錄還沒寫（毫秒級）→ `<產線>__v<N>.joblib` 留在模型資料夾、登錄沒有它；下一次同線建模版本號還是 N，被 `_artifact_exists` 擋下（「…請工程師執行 verify 查看，把該檔移到別處（不要刪除）後重試。」）；③停機門檻已寫入、日誌沒來得及記 → 收回產線時會留下「沒有產線在用的設定」 | `demo.py:_artifact_exists`、`discard_new_process`；`storage.py:_model_file_lines` |
| 關掉瀏覽器但服務照跑 | 已按下的建模在伺服器上照樣做完、存成待啟用版本，但精靈接不回去 | 推論自 `_build` 是一般 HTTP 請求（NOT VERIFIED） |
| 服務重開但分頁沒關 | 服務以 `debug=False` 執行、不會自動重新載入頁面；分頁記憶體的進度還在，callback 無狀態，理論上照常可用 | 推論（NOT VERIFIED） |
| 服務入口 | 只有 `demo_app.py` 的 `if __name__ == "__main__": app.run(...)`；部署指南 L45 寫「不要同時啟動兩份」 | 修訂者 `git grep "app.run("` |
| 建模與啟用分開 | 任何入口只產生待啟用版本，不動現役 | P0-6、3c |
| 左側導覽 | 精靈畫面歸「監控設定」 | `frontend/workbench.py:PARENTS["wizard"]="settings"`；`tests/test_navigation_ui.py:50` 已鎖 |
| 批次品質模型 9 步精靈 | 中間結果放在模組層快取，服務重開就沒有；重新整理也不恢復 | `frontend/batch_wizard.py` L44–L51；`docs/guides/deploy_guide.md` L386 |
| **HEAD 既有小問題（本設計不修，§13）** | `auto-runs` 沒有記是哪一份資料；`_golden_preview` 判斷能不能沿用只比模式（自家資料另比每段筆數）。在資料 A 按過「重新自動挑選」再換資料 B，第②關的綠框與「建模方式」預告可能用 A 的段（建模本身不受影響，`_build` 只用規格字串） | `demo_app.py:_golden_preview`（`same` 那一行）；讀程式推論，NOT VERIFIED（沒有在瀏覽器實測） |

**HEAD 對三個必要子項的判定（讀程式推估）**：-a 不通過（沒有任何伺服器端進度）；-b 現有畫面成立，但 -a 需要的「接著做」路徑還不存在；-c 不通過（孤兒模型檔＋死路、空殼產線、殘留的停機門檻設定）。

### 1.3 現在的資料流

```
瀏覽器分頁記憶體（wiz-proc、wstep、各輸入值、wizard-bundle/pending）
   │  F5／關閉 → 全部消失（伺服器端沒有任何進度）
   ▼
按「建立模型」→ _build ─┬─ create_process（新產線，寫登錄）
                         ├─ set_line_policy（必要時，寫 policy.json）
                         └─ build_model_for_process ─ 驗收（數秒）─ save(模型檔) ─ record_build(寫登錄)
                                     ▲ 程序在這幾步之間被殺：G3 的收回不會執行 → 空殼產線／孤兒檔／殘留設定
```

---

## 2. 目標與不做的事

### 2.1 目標

1. 「建立連續監控基準」精靈的進度**存在伺服器**（資料工作區資料夾），按「下一關」「上一關」或離開精靈時保存。
2. 關掉瀏覽器、換電腦、重開服務後，從「監控設定 → 未完成的建模」或精靈上方的提示按「接著做」，**回到存檔時那一關**，第①～③關的設定都在；**已建好的待啟用版本與驗收結果也接回第④／⑤關**。（-a）
3. 過程中左側選單一直停在「監控設定」。（-b）
4. 服務在建模途中被關掉：重開後**沒有孤兒紀錄**——已存好的版本照實記下；沒登錄的模型檔搬開（不刪除）、不再擋下一次建模；這次剛建、沒有版本的產線收回，連同它的停機門檻設定；照實說明。這一項**不依賴草稿**：沒有草稿的建模（例如升級當下開著的分頁）也受保護。（-c）
5. 兩個分頁或兩個人改同一份時，**不無聲互相蓋掉**。
6. 不冒名：姓名一律取頁首目前使用者；「我確認…」不預勾；停機門檻的理由不帶回。
7. 不把很舊、已經做完、被別的版本取代、或別人的草稿**自動**帶進精靈。

### 2.2 不做的事（以及留給誰）

| 不做 | 理由／留給誰 |
|---|---|
| 草稿擁有者、他人唯讀、移交（R2.2.4-d） | 使用者 P3-10 Q1 (a)：限期 `SHIFTS`。本設計留下 `created_by`／`updated_by`／`history`，日後那一批在同一份檔加 `owner` 與移交（加法）。AD 前姓名是自己填的（P3-4） |
| 從事件「接受為新常態」進入、改參數／儀表校正衍生入口（R2.2.4-e、statement） | 限期 `SHIFTS`；依賴 R5.3.1 的按鈕（同為限期） |
| 批次品質模型 9 步精靈的接著做 | **要您決定**（§9 Q2）。審查者精簡版寫這一項的精靈「也是 batch-AVM 精靈本身」（§1.1），P3-10 §1.3 卻只看 5 步精靈。建議只做 5 步精靈，並在 P3-10-a 的標準寫明 R2.2.4-a 綁哪個精靈、把批次精靈的續做登記成**限期**子項（不掛在 GAP-E 底下：GAP-E 是「批次從精靈建模、逐批評分、上總覽、下鑽到 tag」整條路，已依 P3-10 Q3 (a) 列已知沒涵蓋；它的補救句雖然寫「在 R2.2.4 的驗收加一條批次專屬情境」，但那是端到端情境，不是續做） |
| 資料管理「建立候選」等流程的中斷原子性 | R2.2.4 原文「多步存檔具原子性」沒有限定精靈；本設計的 -c 只涵蓋建模精靈的 `_build`。資料管理「建立候選」先寫封存檔、後寫 SQLite，中斷時會不會留下沒被索引的封存檔：**NOT VERIFIED**（`storage.verify` 只檢查「索引指向的檔存不存在」，不檢查反方向）。由 P3-10-c 盤點時核實，不過再開功能批 |
| 每打一個字就保存 | 驗收句只要求「回到第 5 步、前 4 步的設定都在」；到第 5 步一定按過 4 次「下一關」。每字保存會多出請求順序、成本兩個不確定處（§3.10） |
| 從產線進精靈時自動接著做 | 建議不做（§9 Q3）：會把舊的、做完的、別人的草稿帶進來，也和 R2.2.4-d（他人唯讀）方向相反 |
| 精靈裡的「從頭開始（放棄這份）」 | Rule 2：不接就是從頭開始（上方提示不按即可）；要清掉舊草稿到清單按「放棄」 |
| 進度寫進網址、重新整理自動跳回精靈 | 會動 UI-L2 的網址規則與鎖住它的測試；多份草稿時也不知道該跳哪一份 |
| 自動刪除舊草稿 | Rule 2；結束的草稿只標「已結束」、留著當紀錄（每份 2～5 KB） |
| 把精靈改成原文的 6 步順序、加「送審」 | 只在 statement、不在驗收句；啟用關卡已承擔「送審」的角色（D2） |
| 修 HEAD 的 `auto-runs` 沒記資料名稱（§1.2 最後一列） | 不在本項範圍（Rule 3）；本設計只讓「接著做載入中」不用舊的 `auto-runs`。交主代理另排（建議 17a 或 UI-W 判斷） |
| 改偵測器數學（`detectors/`、`health.py`）、改登錄或模型檔格式、改共用的 `runner.atomic_json_write` | 不需要 |

---

## 3. 設計

### 3.1 白話流程

```
進精靈（新增產線／為某條線建模／資料管理「用這份資料建第一個基準」）
  上方：有相關的未完成建模就列出〔接著做〕；不按就照常從第①關開始
  第①關選資料、勾參數 ──「下一關」──► 伺服器建立一份草稿；之後每次換關、離開精靈都保存
  ……第④關「建立模型」：先寫一份「建模紀錄」小檔 → 建模 → 存好後刪掉小檔、把「建好 v3」記進草稿
  第⑤關完成 ……

關掉瀏覽器／換電腦／服務重開
  └─► 監控設定 →「未完成的建模」→「接著做」（或精靈上方的提示）
        → 先「載入上次的設定」（約 7～15 秒，這段時間不能建模）→ 回到原來那一關，設定與 v3 都在

服務在建模途中被關掉
  └─► 服務重新啟動時，讀還留著的「建模紀錄」小檔自動收拾：
        v3 其實已存好 → 記下（草稿會接回）
        模型檔寫了、登錄沒寫 → 檔案搬到 models/_interrupted/（不刪），不再擋下一次
        新產線建了、還沒有版本 → 收回（同 G3），連同已寫入的停機門檻設定
```

### 3.2 資料格式與存放

**存放位置**

```
<DATA_DIR>/wizard_drafts/
  wd-<UTC 時間>-<8 位十六進位>.json         一份草稿（進行中與已結束都留著）
  wd-….json.lock                            讀→改→寫用的檔案鎖（filelock 鎖的是「路徑＋.lock」；不進備份）
<MODELS_DIR>/_building/
  bj-<UTC 時間>-<8 位十六進位>.json         一次建模的建模紀錄（建模成功或照 G3 失敗後刪掉；中斷的留著並標「已處理」）
  bj-….json.lock                            建模期間由建模那一個執行緒握著；程序被關掉時作業系統自動放開
<MODELS_DIR>/_interrupted/
  <原檔名去掉 .joblib>.<UTC 時間>.joblib     中斷建模留下、沒有登錄的模型檔（只搬不刪）
```

- 草稿放 `DATA_DIR`：判斷規則設定 `policy.json` 這類「畫面上編輯中的狀態」已經放在這裡。建模紀錄放 `MODELS_DIR`：它記的是模型檔與登錄之間的狀態，和它們放一起。`storage.backup` 用 `rglob` 打包兩個資料夾的所有檔案（`.tmp`、`.lock` 除外，`storage.py:_collect`），所以都會跟著備份、搬家（N1；紅隊已核實）。
- `_building/`、`_interrupted/` 是 `MODELS_DIR` 的子資料夾：`storage._model_file_lines`（verify）與 `storage.reserved_ids` 只看最上層 `*.joblib`（紅隊已核實），不會被當成「未登錄的模型檔」。
- **建模紀錄和草稿分開**（紅隊 T6、T8 的修法 (b)）：-c 的保護不靠草稿；建模紀錄只有建模那一個執行緒寫，不需要另外的讀改寫鎖，也不牽涉草稿的「誰改過」判斷。
- **不放絕對路徑**（P0-2 的教訓）：模型檔只記檔名，產線記代號與建立時間，資料記資料集名稱（`tep_tp`、`ws-…`）。
- 寫檔：草稿「拿 `file_lock(草稿路徑)` → 讀 → 改 → `runner.atomic_json_write`（暫存檔＋`os.replace`）」；建模紀錄由握鎖的執行緒直接 `atomic_json_write`。兩者都是 UTF-8。**不要求 LF**：`atomic_json_write` 用文字模式寫、沒有指定 `newline`，在 Windows 會寫出 CRLF（紅隊與修訂者都實測到）；這是資料檔不是 repo 檔，不為它改共用函式（Rule 3）。寫入前 `storage.require_writable(ctx, "registry_write")`；資料不見或損壞時不寫（P0-3、N2）。

**草稿檔（`schema_version` 1）**

```json
{
  "schema_version": 1,
  "id": "wd-20261014T072530Z-3f9a1c2e",
  "status": "open",
  "entry": {"mode": "new", "process_id": null, "dataset": null, "display_name": null,
            "preset": null, "prefill": null},
  "created_at": "2026-10-14T15:25:30+08:00", "created_by": "王小明",
  "updated_at": "2026-10-14T15:41:02+08:00", "updated_by": "王小明",
  "rev": 12, "last_tab": "t-5b1e9c0a",
  "step": 5,
  "settings": {
    "source": "demo",
    "dataset": "tep_tp",
    "name": "1號反應器",
    "features": null,
    "golden_spec": "auto_long",
    "window": 120,
    "stop_gap_value": null
  },
  "created": {"process_id": "reactor-1", "dataset": "tep_tp", "display_name": "1號反應器",
              "created_at": "2026-10-14T15:38:10+08:00", "attempts": 1},
  "built": {"process_id": "reactor-1", "model_id": "m-…", "version": 1,
            "at": "2026-10-14T15:38:10+08:00", "by": "王小明", "key": "<設定指紋>",
            "summary": {"golden_range": [0, 3000], "n_golden": 3000, "n_features": 50, "window": 120}},
  "notice": null,
  "history": [{"at": "…", "by": "王小明", "what": "建立"},
              {"at": "…", "by": "王小明", "what": "建好待啟用版本 v1"}],
  "closed": null
}
```

| 欄位 | 意思與規則 |
|---|---|
| `entry` | 進精靈時的目標，等於 `wiz-proc` 的 `mode`／`process_id`／`dataset`／`display_name`／`preset`，加上**原封不動保存**的 `prefill`（GAP-R2.1.1「去建模」帶入的產品、參數、來源產線、API 時段等，§4.3）。 |
| `settings` | 第①～③關的值，只存**會影響建模**的：`source`（`demo`／`workspace`；從 API 抓的資料已存成資料版本，記 `workspace`）、`dataset`、`name`、`features`（全選＝`null`，同 `_build` 的「全選→None」；子集＝清單）、`golden_spec`（選段規格原值：`"auto"`／`"auto_long"`、`{"range": [s, e]}`、`{"segments": [...]}`，或 GAP-R2.1.1 的 `{"auto", "product", "features"}`；選段方式、自選區間、勾選批次都由它推回）、`window`、`stop_gap_value`（第①關「這條線的停機門檻」值）。**不存**：任何姓名欄（停機門檻修改人、核對人、API 抓取人）、**停機門檻的理由**、第②關兩個「我確認…」勾選與依據、API 抓取表單與量測極限確認勾選、`auto-runs`（只有按「重新自動挑選」才有值，§1.2）。 |
| `created` | 這次精靈建立的新產線（同 `wiz-created`），另加 `created_at`（收回時要核對身分）；收回後只剩 `{"attempts": N}`。 |
| `built` | 這份草稿最後建好的版本與它的**設定指紋**（`key`，§3.4）；`summary` 是建模當下的摘要（第④關卡片用）。 |
| `rev`、`last_tab` | 每寫一次 `rev`+1；`last_tab`＝最後寫入的分頁代號，系統寫入（服務啟動時處理中斷）記 `"system"`（§3.3 衝突規則）。 |
| `notice` | 下一次接著做時要先顯示的說明（例如中斷處理的結果）；接著做之後清掉。 |
| `history` | 只記有意義的事件：建立、建好 vN、建模中斷與系統處理結果、放棄、自動結束。換關保存不記。 |
| `status`、`closed` | `open`／`closed`；`closed`＝`{at, by, reason}`。結束的草稿留在原地，清單不顯示。 |

- 讀到 `schema_version` 大於 1：當成「較新版本的程式存的，這一版讀不了」，清單列出但不能接著做，不改檔（降版時 fail loud）。讀不到或 JSON 損壞：清單列出原因，不改檔、不刪檔。
- 代號格式比照 P3-1 封存檔（`ec-<UTC 時間>-<8 位十六進位>`）。

**建模紀錄（`schema_version` 1）**

```json
{
  "schema_version": 1, "id": "bj-20261014T073810Z-a1b2c3d4",
  "started_at": "2026-10-14T15:38:10+08:00", "by": "王小明",
  "target": {"mode": "new", "process_id": null, "display_name": "1號反應器", "dataset": "tep_tp"},
  "new_line": {"process_id": "reactor-1", "created_at": "2026-10-14T15:38:10+08:00"},
  "line_policy": {"version": 37},
  "artifact": {"path": "reactor-1__v1.joblib", "version": 1},
  "draft": {"id": "wd-…", "tab": "t-…", "seen_rev": 12},
  "settings": {"…": "同草稿"}, "key": "<設定指紋>",
  "resolved": null
}
```

- `started_at` 就是 `_build` 的 `at`，`create_process` 與 `record_build` 的 `created_at` 都原樣用它（紅隊已核實），所以中斷處理可以用「代號＋時間」確認身分。
- `line_policy`：`null`＝沒有要寫；`"writing"`＝正要寫（J3a）；`{"version": N}`＝已寫入、寫入後的設定版本號（J3b）。
- `draft`、`settings`、`key` 是批 c 才加的欄位（加法，版本號不變）；批 a 時一律沒有。
- `resolved`：中斷處理後寫 `{at, by, actions, notice}`，檔案留著當紀錄；之後的掃描跳過已處理的。

### 3.3 保存（換關與離開精靈時）

新 callback `_autosave_draft`（`frontend/demo_app.py`）：

- **Input**：`wiz-proc.data`（只用來分辨「新的一次」）、`btn-next.n_clicks`、`btn-back.n_clicks`、`screen.data`（離開精靈）。
- **State**：`wstep`、`wizard-bundle`、`dataset.value`、`wiz-source.value`、`feature-sel.value`、`feature-sel.options`、`golden-spec.data`、`window.value`、`wiz-name.value`、`wiz-sg-value.value`、`wiz-created.data`、`wiz-draft.data`（新 Store，記憶體：`{tab, draft_id, rev, state}`）、`wiz-settled.data`（新 Store，§3.4）、`wb.CURRENT_USER`。
- **Output**：`wiz-draft.data`、`wiz-save-status.children`（新，放在第幾關標籤下方）。`prevent_initial_call=True`。
- **不用 `wstep` 當 Input**：`_invalidate_legacy` 每次被觸發都會寫 `wstep`（§1.2），掛 `wstep` 等於每改一個設定（含每打一字）都存一次。

規則（依序）：

1. 觸發者是 `wiz-proc`＝這個分頁開始**新的一次**（任何寫 `wiz-proc` 的入口都算，包括之後 GAP-R2.1.1 的「去建模」；Dash 寫同一個值也會觸發，所以連按兩次「新增」也分得出來）：`wiz-draft`＝`{tab: 沿用或新產生 "t-"+8 位十六進位, draft_id: wiz-proc.draft_id（接著做）或 None, rev: resume.rev 或 None, state: None}`，不寫檔。
2. 沒有 `wiz-proc`（這個分頁沒進過精靈）→ 不存。
3. 觸發者是 `screen` 而且 `screen == "wizard"`（進入精靈，不是離開）→ 不存。
4. 接著做而且還在載入中（§3.4 的「載入中」）→ 不存，狀態列寫原因。
5. `wiz-draft.state` 是 `conflict` 或 `closed` → 不存（狀態列維持原說明）。
6. 這次要記的關卡：「下一關」＝`wb.legacy_next(目前關卡, wizard-bundle, 參數)` 的結果（與 `_wstep` 同一個函式）；「上一關」＝`max(1, 目前−1)`；離開精靈＝目前關卡。
7. 還沒有草稿：**只有按「下一關」而且這次要記的關卡 ≥ 2** 才建立（只在第①關看看就離開的不留草稿）。建立時 `created_by`＝目前使用者（空白寫「未具名」）。
8. 有草稿：`storage.require_writable(..., "registry_write")` 被擋 → 不寫，狀態列寫原因；否則 `DraftStore.save(...)`。

`DraftStore.save(id, state, *, tab, seen_rev, by, at)` 的規則（-b 的 `wizard_drafts.py`）：

- 草稿已結束 → `closed`，不寫。
- **衝突**：`last_tab` 不是這個分頁、而且 `rev` 大於 `seen_rev` → `conflict`，不寫，回傳最後修改人、時間、`last_tab`（`"system"` 時畫面寫「系統（服務重新啟動時處理了中斷的建模）」）。
- **同一個分頁寫入一律放行**（不看 `seen_rev`）：同一分頁的建模（§3.5 `record_build`）會讓草稿 `rev` 前進、但分頁拿不到新的 `rev`；放行同分頁才不會在建模成功後被自己擋住。別的分頁或系統寫過之後 `last_tab` 就不是這個分頁，照樣會擋下。
- 內容（`step`、`settings`、`created`）與草稿相同 → `unchanged`，不寫（離開精靈常常沒改東西）。
- 其餘 → 寫入，`rev`+1、`last_tab`＝這個分頁、`updated_*`，回傳 `saved` 與新的 `rev`。
- 不提供「用我的覆蓋」（擁有者與移交是 R2.2.4-d，限期）。
- 同一分頁連按兩次「下一關」，兩個請求可能幾乎同時到：兩者都是同分頁、都放行，最壞是草稿記到前一次的關卡；下一次換關就會更新（§10 第 2 點）。

### 3.4 接著做（還原）

**入口**

| 入口 | 改什麼 | 結果 |
|---|---|---|
| 監控設定 →「未完成的建模」→「接著做」；精靈上方提示的〔接著做〕 | `_enter_wizard` 在**最後**加一個 Input `{"type": "draft-resume", "draft": ALL}`（參數放在最後、預設 None，既有 `_enter_wizard(None, [], 1, snapshot_id)` 的位置呼叫不受影響）；依 `ctx.triggered_id["type"]` 分派（現在把任何 dict 觸發者都當 `build-cta` 取 `t["pid"]`，`draft-resume` 會走錯路）；只看被按那一顆的值，重新掛載的按鈕（值 0 或 None）不算點擊（沿用 `_open_step` 的寫法）。**輸出不變**：仍是 `wiz-proc`、`screen`、`wstep` | 回到草稿那一關 |
| 從產線按「建立／更換模型」（`build-cta`）、「模型與版本」步驟條「去建第一個模型」 | **不變**（`_build_entry` 照舊）；精靈上方的提示列出這條線的未完成建模（§9 Q3） | 全新的一次＋提示 |
| 「新增監控製程」、資料管理「用這份資料建第一個基準」 | **不變**（G2 V8：新增產線不沿用上一次的資料）；精靈上方提示列出還沒做完的新增產線（最多 3 份） | 全新的一次＋提示 |

- `_enter_wizard`／`_build_entry`／`_open_step` 的輸出個數不變，UI-L2 的導覽測試表（`tests/test_line_page_l2.py` 的 `_OUTS`、`_NAV_WRITERS`）不用改；`btn-new` 仍回 `{"mode": "new"}`，`tests/test_line_page_l4.py` T-U15、`tests/test_workspace_datasets.py:508` 對 `wiz-proc` 整個 dict 的比對不受影響（初稿要在 `wiz-proc` 加 `session` 會讓它們變紅，本版不加）。
- 按「接著做」時核對不通過（清單畫好之後才改變）：不換頁；清單與精靈上方提示的 callback 也以同一個 `draft-resume` 為 Input，重畫並寫「這份不能接著做：{原因}」（不無聲不動，Rule 12）。

**接著做之前先核對**（`wizard_drafts.resume_payload(draft, …)`，純讀）

| 核對 | 不成立時 |
|---|---|
| 草稿讀得到、`schema_version` 1、`status` 是 open、沒有符合自動結束的條件（§3.6） | 清單不列（已結束）或停用「接著做」並寫原因 |
| 為既有產線建模：產線存在、未移除；這條線沒有改用資料管理的使用版本（`ReplayWorkspace.head` 為空，同 `_build_entry`） | 停用：「這條產線已移除」／「這條線已改用資料管理的使用版本，建模請到資料管理『建立候選』；這份只能放棄」 |
| 資料：示範資料在 `demo.available_datasets()`；自家資料 `workspace_datasets.snapshot_info` 讀得到 | 從第①關開始、資料清空，說明哪份資料找不到 |
| 參數：與這份資料的欄位取交集 | 拿掉不在的並列出；剩不到 2 個 → 改全選並說明 |
| 選段：自選區間夾在資料長度內；勾選批次只留還存在的；自家資料不能「勾選批次」 | 調整後說明；自家資料改「穩定優先」 |
| 每段筆數：≥ 10 的整數 | 改用這份資料的預設並說明 |
| 這次精靈建的新產線：還在、未移除 | 只留嘗試次數（同 G3 收回後），說明「再按建立模型會重新建立一條」 |
| 建好的版本（批 c）：登錄找得到、未刪除、**仍是待啟用**，**而且上面幾項都沒有被調整** | 不接回（版本仍在「模型與版本」），說明原因；關卡最多到第④關（有調整時回第①關） |

核對通過後組成 `wiz-proc`：`{mode, process_id, dataset, display_name, preset, prefill, draft_id, resume: {nonce, rev, step, settings, created, built, key, by, at, notices}}`。`settings` 是**調整後**的目標值，`key` 是它的設定指紋；`nonce` 每按一次「接著做」都不同。`btn-new`、`build-cta` 等一般進入**不帶** `draft_id`、`resume`。

**設定指紋**：`settings_key(dataset, features, golden_spec, window, name, stop_gap_value)`：參數排序（全選＝None）；區間轉整數；勾選批次排序；dict 規格依鍵排序（含 GAP-R2.1.1 的 `product`、`features`）；名稱去頭尾空白；門檻值轉數字。

**「載入中」的定義**：`wiz-proc.resume` 有值，而且 `wiz-settled` 不是 `{"nonce": 這次的 nonce, …}`。`wiz-settled`（新 Store，記憶體）＝`None`（載入中）／`{"nonce": n, "state": "settled"}`（設定全部對上）／`{"nonce": n, "state": "changed"}`（載入中被人改了設定）。**不用計時器、不設逾時**（初稿的 20 秒逾時沒有計時器、實測連鎖要 14 秒以上、逾時還會讓草稿忘記建好的版本，紅隊 T3）。

**還原：讓原本「一進精靈就清空」的 callback 認得接續**（都讀 `wiz-proc.resume`，不另讀伺服器；**只在「觸發者是 `wiz-proc`」或「載入中」時生效**，載入完成或被改過之後一律照舊——紅隊 T5）

| callback | 接續時 | 其餘 |
|---|---|---|
| `_wiz_source`（加 `State("wiz-settled")`，參數放在 `pulled` 之後、測試用的 `triggered` 之前） | 觸發者是 `wiz-proc`：選項依 **`settings.source`** 產生（不看目前 `wiz-source` 的值，它可能還是上一次的），值＝`settings.dataset`，**選項與值同一次送出**（devlog 2026-10-14 L4：Dash 4 的下拉選單在選項還沒到時收到值會清掉）。載入中由 `wiz-source` 觸發而且 `source == settings.source`：值＝`settings.dataset`（避免 `_wiz_bind` 改資料來源後的第二次觸發拿到舊的 `dataset` 而改選第一項）。`settings.dataset` 已不在選項 → 照舊（G2 V8 清空並請人選） | 照舊（含 G2 V8） |
| `_wiz_bind` | 新產線兩個分支（還沒建線；這份已建線）都把 `wiz-source` 設成 `settings.source`（現在「已建線」分支回 `no_update`、「還沒建線」分支只看 `preset`，`btn-new` 進來的草稿沒有 `preset`）。為既有產線照舊。**輸出個數不變** | 照舊 |
| 新 `_wiz_name_resume`（Input 只有 `wiz-proc`） | `wiz-name`＝`settings.name`（HEAD 沒有任何 callback 寫 `wiz-name`）。只有 `wiz-proc` 觸發，所以之後 `wiz-created` 等觸發不會把名稱改回去 | `no_update` |
| `_reset_wiz_created` | 回 `resume.created`（核對後） | None |
| `_reset_wiz_stopgap` | （`settings.stop_gap_value`，目前使用者，`""`）：**門檻值帶回、理由不帶回**、修改人＝目前使用者 | 照舊 |
| `_reset_wiz_confirm` | **不改**：兩個勾選與依據清空、核對人＝目前使用者 | — |
| `_on_dataset`（加 `State("wiz-proc")`、`State("wiz-settled")`，放在最後） | 載入中而且 `name == settings.dataset`：參數＝`settings.features`（null＝全選）、每段筆數、自選區間（規格是區間時）、勾選批次（規格是勾選時）；其他輸出照舊 | 預設值 |
| `_golden_modes`（加同上兩個 State） | 載入中而且 `name == settings.dataset`：選段方式依 `settings.golden_spec` | 照舊 |
| `_golden_preview`（加 `State("wiz-settled")`） | 載入中：用目前輸入算出的規格不等於 `settings.golden_spec`，或資料、每段筆數、參數還沒對上 → 圖與規格 `no_update`、讀數寫「正在載入上次的設定…」（不白算、也不送出錯的規格）；對上了才算，**而且不用 `auto-runs` 的舊值**（§1.2 最後一列） | 照舊 |
| `_build`（加 `State("wiz-settled")`，放在最後） | 載入中按「建立模型」→ 不建模，回（`no_update`，說明，`no_update`，`no_update`，`no_update`）——不清掉接回的版本 | 照舊 |

**`_invalidate_legacy` 的新規則**（加 `Input("policy-refresh")`、`State("wizard-pending")`、`State("wiz-settled")`、`State("wiz-sg-value")`、`State("feature-sel", "options")`、`Output("wiz-settled")`）

```
觸發者含 wiz-proc：
  有 resume → 關卡＝resume.step；有 built（批 c）→ 顯示它（wizard-bundle、第④關卡片、
              wizard-pending＝{process_id, model_id, version, key, resumed: nonce}）；wiz-settled＝None（開始載入）
  沒有 resume → 照舊（None、「設定已更新…」、關卡 1、None）；wiz-settled 不動
載入中（定義見上）：
  觸發者含 policy-refresh，或任何一個被觸發的輸入的新值不等於它的目標值
  （dataset↔settings.dataset、feature-sel↔features、golden-spec↔golden_spec、window↔window、wiz-name↔name，
   比對用 settings_key 的同一套正規化）
      → 當成有人改了設定：照舊作廢（同 HEAD 的四個輸出）；若作廢的是接回的版本，卡片多一句（§3.7）；
        wiz-settled＝{nonce, "changed"}（還原分支從此停止）
  否則，用目前全部的值算 key：key == resume.key → wiz-settled＝{nonce, "settled"}，其他不動
  否則 → 全部不動（還在載入）
其餘（一般情況）：
  觸發者含 policy-refresh 而且 wizard-pending 是空的 → 全部不動（沒有東西可作廢）
  wizard-pending.resumed 有值、觸發者不含 policy-refresh、而且目前 key == wizard-pending.key
      → 全部不動（接回的版本後面又被重送同一個值，例如載入尾聲的重複寫入）
  否則 → 照舊作廢（None、「設定已更新，請重新建立並驗收模型。」、關卡最多 4、None）
```

- **一般建模（不是接回的版本）的行為與 HEAD 完全相同**：任何寫入都作廢。初稿把「同值不作廢」套到所有建模，會讓判斷規則存檔後第④關卡片不更新、啟用區卻重算，兩處講不同的話（紅隊 T10）；本版只對接回的版本放寬，而且判斷規則存檔（`policy-refresh`）一律作廢，和 HEAD 經由 `_golden_preview` 間接作廢的結果相同。
- 為什麼載入中可以逐項比對：會寫這 6 個輸入的 callback（§1.2「誰會寫」）在載入中都改成直接給目標值；所以載入中出現「不等於目標」的寫入，只可能是人改的，或是漏改的 callback——兩者都照舊作廢，是保守的（最壞是要重建，不會把錯的版本留在畫面上）。
- 「永遠載入不完」（例如資料載入失敗、`_golden_preview` 沒有送出規格）：接回的版本留在畫面上，卡片寫的是建模當下的設定（`built.summary`）；精靈上方一直寫「正在載入…」，並寫「超過 1 分鐘還沒好…」的說明（§3.7）；不能建模、不保存；人一改設定就照舊作廢、恢復保存。不會無聲（Rule 12）。
- 第⑤關、啟用區、資料來源卡、「查看健康指標」都只讀 `wizard-pending`／`wizard-bundle`，接回後照常。「精靈不得借用別條線的模型」（`tests/test_navigation_ui.py` `test_resuming_training_cannot_use_the_last_viewed_other_process_model`）照樣成立：接回的是草稿自己 `built` 的那個版本。

**精靈上方的提示與接續說明**（新 callback `_wiz_draft_info`，Input：`wiz-proc`、`wiz-settled`、`{"type": "draft-resume", "draft": ALL}`；State：`wb.CURRENT_USER`；Output：`wiz-draft-info.children`）

- 沒有在接著做：依入口列出相關的未完成建模（先跑 §3.6 的自動結束檢查）。為既有產線＝`entry.process_id` 或 `created.process_id` 等於這條線的；新增產線＝`entry.mode == "new"` 的，最多 3 份、新的在前。每份一顆 `{"type": "draft-resume", "draft": id}`。
- 接著做、載入中：「正在載入…」。
- 接著做、載入完成或被改過：誰在何時做到第幾關、核對時的調整、`notice`；**自家資料、而且沒有接回建好的版本**時才寫「第②關『我確認…』要重新勾」並附一顆 `{"type": "wiz-goto-confirm", "n": ALL}`（新 callback `_goto_confirm` 只寫 `wstep`＝2，不碰導覽 Store）；停機門檻欄出現時寫「理由要重新填」；頁首沒填時寫「會記成『未具名』」。
- 動態按鈕一律用 pattern id（`app` 沒有 `suppress_callback_exceptions`）。

**左側導覽（-b）**：所有新路徑只會讓畫面是「監控設定」（清單、放棄、網址說明）或「建模精靈」（接著做、回第②關），兩者都亮「監控設定」（`PARENTS["wizard"]="settings"`，既有測試 `test_navigation_ui.py:50`）。本設計不新增任何寫導覽 Store（`screen`、`fleet-line`、`evt-product`、`hist-proc`）的 callback。

### 3.5 建模紀錄與中斷處理（多步存檔的原子性；批 a）

**`_build` 寫建模紀錄**（不論這個分頁有沒有草稿；`wizard_drafts` 不參與）

| 時點 | 做什麼 |
|---|---|
| J1 過了 `require_writable` 與所有「建立產線之前」的檢查（停機門檻衝突、自家資料規則）之後、`create_process` 之前 | `build_journal.open(models_dir, started_at=at, by, target)`：建立 `_building/bj-….json`，並拿 `file_lock(該檔, blocking=False)` **一直握到 `_build` 結束**（之後的程式包在 `try/finally`，`finally` 收尾放鎖）。**寫不了（磁碟、`LockBusy`）→ 不建模**，回失敗訊息（§3.7），什麼都沒建立 |
| J2 新產線建好後 | `new_line = {process_id, created_at}` |
| J3a 寫這條線的停機門檻之前 | `line_policy = "writing"` |
| J3b 寫入之後 | `line_policy = {"version": N}` |
| J4 寫模型檔之前（`build_model_for_process` 新的選填參數 `before_save(path, version)`，在 `save(bundle, path)` 前一行呼叫） | `artifact = {path: "<產線>__v<N>.joblib", version: N}`；寫不了 → `before_save` 拋錯 → 走 G3 的例外出口（收回新產線），不寫模型檔 |
| J5 成功（`record_build` 之後） | 刪掉這份建模紀錄 |
| J6 G3 的四個失敗出口 | `_discard_new_line` 做完之後刪掉這份建模紀錄 |

- `before_save` 預設 `None`＝行為不變；它讓紀錄**在檔案出現之前**記下確切檔名與版本號（UI 先偷看 `next_version` 會有競態）。
- 刪不掉（J5、J6 的刪檔失敗）不影響這次結果；下次服務啟動時中斷處理會看到它，依 R1／R2／R3 判斷後標「已處理」。

**中斷處理**（`build_journal.reconcile(registry_path, models_dir, data_dir, *, at, by="系統（服務重新啟動時處理中斷的建模）")`）——**只在服務啟動時跑**（`demo_app.py` 的 `if __name__ == "__main__":`，在 `app.run` 之前；P3-7-b 的背景先算燈號也在這條路徑，中斷處理只要毫秒級，排在它前面）。程序被強制結束後一定要重開服務，所以啟動時跑一次就涵蓋全部情況（紅隊 F13）。

1. `storage.require_writable(..., "registry_write")` 不通過 → 什麼都不做（P0-3）。
2. 對每份沒有 `resolved` 的建模紀錄：試著 `file_lock(該檔, blocking=False)`。**拿不到＝有別的程式正在用它建模 → 跳過**（部署指南 L45 已寫「不要同時啟動兩份」；這個鎖是不小心同時開兩份服務、共用資料夾時的保險，成本只有幾行）。拿得到＝中斷，依序判斷：
   - **R1 版本其實已存好**：登錄裡有一筆模型 `path == artifact.path` 而且 `created_at == started_at` → 不動登錄與檔案；`notice`＝R1。
   - **R2 模型檔寫了、登錄沒寫**：`<MODELS_DIR>/<artifact.path>` 存在、登錄沒有任何紀錄（含已刪除）引用它、檔案修改時間不早於 `started_at` → 搬到 `<MODELS_DIR>/_interrupted/`（`os.replace`，不刪除；同名就在檔名加時間），`notice`＝R2。三個條件少一個就**不動那個檔**（可能是舊登錄或備份還原要用的，P0-4），`notice`＝R2（無法確認）。
   - **R3 新產線還沒有版本**：`new_line` 有值（或 J2 之前中斷：登錄裡有一條 `created_at == started_at`、名稱、資料、建立人都相同的線），而且這條線沒有任何模型紀錄（含已刪除）→ `demo.discard_new_process(..., created_at, by=…, attempt=1, line_policy_version=…)`。`line_policy_version`：J3b 有值就用它；只有 `"writing"`（寫入途中或寫完還沒記下就中斷）→ 讀 `policy.read(data_dir)`，這條線（代號＋建立時間相同）有分線設定就傳目前的設定版本號，沒有就傳 None（紅隊 T9：不留下「沒有產線在用的設定」）。收回失敗 → 不吞錯，`notice` 寫失敗原因（同 G3「產線已建立但沒有模型，請到監控設定移除」）。
   - 最後在紀錄寫 `resolved = {at, by, actions, notice}`（檔案留著）。
3. 回傳處理清單；主控台印一行（「處理了 N 次中斷的建模：…」）。
4. 批 c 加：紀錄有 `draft` 時，把結果寫進那份草稿（R1：`built` 接上這個版本、`settings`／`key` 用紀錄裡的、`step = 4`；R3：`created` 改成只剩嘗試次數；`notice`、`history`），`last_tab = "system"`、`rev`+1。草稿已結束或寫不了 → 只留在建模紀錄裡。

**`storage.verify` 多一行提醒**（只加輸出、不改判定）：`_interrupted/` 有檔時印「[提醒] models/_interrupted/ 有 N 個中斷建模留下的模型檔（沒有登錄、不會被使用；確認後可以清掉）」（紅隊 T23：不讓它們無聲累積）。

**為什麼這樣算「沒有孤兒紀錄」**：登錄不會出現指向不存在模型檔的紀錄（模型檔先寫、登錄後寫，HEAD 已是這個順序）；模型資料夾最上層不會留下沒登錄、會擋住下一次建模的檔；不會留下這次建模建的空殼產線，也不會留下它的停機門檻設定；每一次中斷都有一份標「已處理」的紀錄。

**為什麼用「建模期間握著的檔案鎖」**：程序被強制結束時作業系統會放開鎖（`filelock.py` 用 `msvcrt.locking`；初稿在這台 Windows 實測：子程序握著時另一程序拿不到，`Popen.kill()` 後立刻拿得到，`R2.2.4\probe\lock_kill.py`）。網路磁碟上的鎖行為不可靠，沿用 `filelock.py` 的限制（NOT VERIFIED，手冊已寫不支援）。

### 3.6 草稿的結束：放棄、自動結束

| 動作 | 做什麼 | 不做什麼 |
|---|---|---|
| 清單「放棄…」：**這份建立的產線還在、而且沒有任何版本（含已刪除）** | 危險動作（`wb.danger_action` 紅框＋姓名）：草稿 `closed`（`reason`＝放棄、`by`＝填的姓名）＋`discard_new_process`（軟刪除、留稽核，同 G3） | 不刪任何版本、不刪模型檔；已有版本的產線不收回 |
| 清單「放棄…」：其他情況（不會收回任何東西） | 一般兩步：`html.Details`（摘要「放棄這份…」，展開後說明＋按鈕「確定放棄（記為 {目前使用者或未具名}）」）；草稿 `closed` | 同上 |
| 自動結束（`wizard_drafts.close_reason(draft, 登錄)`；在畫清單、畫精靈上方提示、按「接著做」時檢查，符合就結束） | ①建好的版本已是現役（「完成：v{N} 已啟用為現役」）；②建好的版本已刪除，或已不是待啟用（「v{N} 已不是待啟用（已刪除或已有其他版本啟用）」）；③這條線已有比建好的版本更新的版本（「這條線之後已有 v{M}」）；④為既有產線建模、產線已移除（「產線已移除」） | 沒有建好版本的草稿不因「這條線有新版本」結束（設定仍然有效） |

- 放棄的姓名欄 `{"type": "draft-discard-actor", "draft": …}` 加進 `wb.PREFILL_PATTERN` 與 `demo_app._PREFILL_KEYS`，由 `_prefill_actors` 帶入目前使用者（`tests/test_ui_common_g1.py` T-N3 會掃描名單）。
- 不另外在「啟用」的當下結束草稿：之後任何人看到它之前（清單、提示、接著做）都會先跑①，效果相同，也不必改啟用的 callback（Rule 3）。
- 結束的草稿如果正好是某個分頁正在做的，那個分頁的保存會停下並說明（§3.3）。
- 結束時寫 `history`；需要 `require_writable`，被擋時只是不列、不寫。

### 3.7 畫面文字原文

（「製程／產線」等用詞在實作時以 G5a／G5b 之後的用語表為準；本稿已用「產線」。字串不得含 `wb.BANNED_VISIBLE` 的詞。日期時間一律：今天只寫「15:41」，今年寫「10/02 15:41」，其他年寫「2025/12/30 15:41」。）

**監控設定頁新增區塊（放在「繼續上次的基準設定」那一列下方；`settings-drafts`）**

- 標題：「未完成的建模」
- 說明：「建模精靈按『下一關』『上一關』或離開精靈時，會把進度存在伺服器上（不是這台電腦的瀏覽器）。關掉瀏覽器、換一台電腦，或服務重新啟動之後，都可以從這裡接著做；還沒按下一關的那一關的改動不會保存。接著做會從伺服器載入最後保存的進度：第②關的確認與停機門檻的理由要重新填。放棄不會刪除已經建好的版本。」
- 沒有草稿：「目前沒有未完成的建模。」
- 每一列：「{標題}｜資料：{資料標題}｜做到第 {n} 關：{關名}｜{狀態}｜建立：{created_by} {日期時間}｜最後修改：{updated_by} {日期時間}」
  - 標題：為既有產線＝「「{產線名稱}」建立／更換模型」；新產線＝「新增產線「{名稱或資料標題}」」（已建立產線時加「（產線已建立）」）。
  - 狀態：「已建好待啟用 v{N}」／「還沒建模」。
  - 這個分頁正在做的那一份：**不放「接著做」**，寫「這個分頁正在做：按上方「繼續上次的基準設定」回到精靈（畫面上還沒保存的改動也在）。」
  - 按鈕：「接著做」；停用時旁邊寫原因（§3.4 核對表）。
  - `notice` 有值時在列下方用橘字顯示（R1～R3 文字）。
  - 放棄（會收回產線，紅框）：摘要「放棄並收回產線…」；後果「放棄這份建模之後就不能再接著做（紀錄會留著）。已經建好的版本不會刪除。這份建模建立、還沒有任何版本的產線「{名稱}」會一併收回（紀錄在「已移除的製程」）。」；姓名欄；按鈕 `wb.danger_label(actor, "放棄並收回產線")`。
  - 放棄（不收回，一般兩步）：摘要「放棄這份…」；展開「放棄之後就不能再接著做（紀錄會留著）。已經建好的版本不會刪除，仍在這條產線的「模型與版本」。」；按鈕「確定放棄（記為 {目前使用者或未具名}）」。
- 按了「接著做」但核對不通過：「這份不能接著做：{原因}」
- 單一檔案讀不到：「有一份未完成的建模讀不到（{原因}），請工程師查看 wizard_drafts 資料夾；其他的照常可以用。」（檔名用小字附在後面）
- 較新版本的程式存的：「有一份未完成的建模是較新版本的程式存的，這一版讀不了（沒有更動）。」
- 資料夾讀不到：「讀不到未完成的建模（{原因}）。建模精靈照常可以用，但這次的進度不會保存。」

**精靈上方（`wiz-draft-info`）**

- 提示（為既有產線）：「這條線有一份沒做完的建模：{最後修改人} {日期時間} 做到第 {n} 關（{狀態}）。〔接著做〕　不接的話照常從第①關開始，那一份會留在「監控設定 → 未完成的建模」。」
- 提示（新增產線）：「你有 {N} 份沒做完的新增產線：」逐份「「{名稱或資料標題}」{最後修改人} {日期時間} 做到第 {n} 關〔接著做〕」；超過 3 份加「其他 {M} 份在「監控設定 → 未完成的建模」。」
- 載入中：「正在載入上次的建模設定…（自動建議的正常基準段要重算，示範資料約 7～15 秒）。載入完成前不能按「建立模型」，也不會保存。超過 1 分鐘還沒好，可能有設定載不回來：請核對第①～③關；上次建好的版本在這條產線的「模型與版本」。」
- 載入完成：「接著上次的建模：{最後修改人} 在 {日期時間} 做到第 {n} 關。」最後修改人與目前使用者不同時加「（最後由 {姓名} 修改；現在的使用者是 {目前使用者}）」。
  - 自家資料、而且沒有接回建好的版本：「第②關的『我確認…』兩個勾選與依據要重新勾、重新填。〔回第②關勾選〕」
  - 停機門檻欄出現時：「這條線的停機門檻值已帶回，理由要重新填（寫入設定要留修改紀錄）。」
  - 頁首沒填目前使用者：「頁首還沒填目前使用者，這次的修改會記成「未具名」。」
- 核對時有調整：逐條列出，例如「參數 TAG_007、TAG_009 已不在這份資料裡，已拿掉」「資料版本「A 線 9 月」找不到，請在第①關重新選資料」「上次建好的版本 v3 已被刪除，這次不顯示它（其他版本在「模型與版本」）」。
- 精靈下方固定小字：「按「下一關」「上一關」或離開精靈時保存；這一關還沒按下一關的改動，關掉瀏覽器就不會留下。」

**保存狀態（`wiz-save-status`）**

- 「按『下一關』之後開始保存。」
- 「已保存（{HH:MM:SS}）」
- 「正在載入上次的建模，這段時間不保存。」
- 「這次沒有保存：{資料不見或損壞的原因}」
- 「沒有保存：這份建模在 {時間} 被{姓名／另一個分頁／系統（服務重新啟動時處理了中斷的建模）}改過。為了不互相蓋掉，這個分頁不再保存；請回「監控設定 → 未完成的建模」按「接著做」載入最新的。這個分頁仍可以建立模型，版本照常存成待啟用。」
- 「這份建模已放棄或已結束，不再保存。」
- 「讀不到這份建模的紀錄（{原因}），這次沒有保存。」

**第④關**

- 接回的卡片最上方：「接著上次：這是 {姓名} 在 {日期時間} 建好的版本 v{N}（{資料標題}；{k} 個參數；正常基準段第 {s}～{e} 筆之間共 {n} 筆；每段 {w} 筆）。下面是當時的驗收結果；能不能啟用依現在的判斷規則重新判斷。」（`n < e − s` 時表示不是連續一段；不寫成「第 s～e 筆」一整段。）
- 載入中被改了設定、作廢接回的版本：HEAD 文字「設定已更新，請重新建立並驗收模型。」後面加「上次建好的 v{N} 仍在這條產線的「模型與版本」，設定沒有要改的話可以到那裡查看或啟用，不必重建。」（旁邊要不要放一顆「到模型與版本」按鈕：只在有現成、不新增寫導覽 Store 的路由時才放；NOT VERIFIED，批 c 規格階段查。）
- 載入中按「建立模型」：「正在載入上次的建模設定，請等載入完成再按「建立模型」。這次沒有建模。」
- 建模成功但沒記進草稿：「這個分頁的進度沒有存到「未完成的建模」（{另一個分頁或系統改過／這份已放棄或已結束／讀不到}）；版本 v{N} 已存成待啟用，在這條產線的「模型與版本」。」
- 建模紀錄寫不了：「這次沒有建模：無法寫入建模紀錄（{原因}）。建模紀錄是服務中斷時收拾用的，寫不了就不建，避免留下沒人認領的檔案。」

**中斷處理的說明（`notice`；清單列下方與接著做時顯示）**

- R1：「上次按『建立模型』之後服務中斷，但版本 v{N} 已經存好（{日期時間}）；接著做會直接顯示它的驗收結果。」
- R2：「上次按『建立模型』時服務中斷，這次沒有留下版本。存到一半的模型檔已移到 models/_interrupted/（沒有刪除，可以請工程師確認後清掉）。接著做之後請再按一次『建立模型』。」
- R2（無法確認）：「找到同名的模型檔，但無法確認是這次中斷留下的，沒有搬動；下一次建模會被擋下，請工程師用維護檢查工具（verify）查看。」
- R3：「這次建立的產線「{名稱}」還沒有任何版本，系統已收回（紀錄在監控設定的「已移除的製程」）；再按一次『建立模型』會重新建立。」
- R3 收回失敗：「這次建立的產線「{名稱}」還沒有任何版本，系統收回失敗（{原因}）；可以接著做並再按一次『建立模型』（會沿用這條產線），或到監控設定移除它。」
- 主控台（服務啟動）：「處理了 {N} 次中斷的建模：{每次一句}」

**網址說明（取代 `_URL_NO_WIZARD` 的內容；標題「建模精靈沒有進行中的進度」不變）**

- 「這個分頁沒有進行中的建模精靈（重新整理或用新分頁打開時會這樣）。按過『下一關』的建模會保存：請在下方「未完成的建模」按「接著做」；要新建請按「新增監控產線」。」

**文件**：`docs/operator_manual.html` L111、L189 改寫成上面的行為；`docs/guides/deploy_guide.md` L76、L59–60 同步，L346 的資料夾說明加 `wizard_drafts/`、`_building/`、`_interrupted/` 與 verify 的新提醒；L386（批次精靈）依 §9 Q2。HEAD 既有訊息「請工程師執行 verify 查看」（`_artifact_exists`）不在本設計改，交 G5a 用語批。

### 3.8 舊資料相容

- **沒有要搬的舊資料**：HEAD 沒有任何伺服器端精靈進度。登錄、模型檔、待辦、判斷規則設定的格式都不變；`build_model_for_process` 只多一個預設 `None` 的參數。
- **升級當下開著的分頁**：記憶體裡的進度照常可用（沒有 `draft_id`）；下一次按「下一關」才建草稿。建模照樣寫建模紀錄（-c 不靠草稿）。
- **降版**：舊程式不認得 `wizard_drafts/`、`_building/`、`_interrupted/`，會忽略它們；草稿留著，再升版時照常可用；降版期間中斷的建模不會被收拾（舊程式本來就不收拾）。
- **備份、搬家、還原**（N1、R6.2.4）：三個資料夾都在 `storage.backup` 的範圍；沒有絕對路徑。
- `schema_version` 之後只做加法（例如 R2.2.4-d 的 `owner`、R2.2.4-e 的 `origin`），讀不懂的較新版本 fail loud（§3.2）。

### 3.9 稽核

- 草稿 `history`：建立、建好 vN、中斷處理結果、放棄（誰）、自動結束；結束的草稿不刪。
- 建模紀錄：中斷的留著並寫 `resolved`（誰、何時、做了什麼）。
- 登錄稽核沿用：新產線建立、模型建好（`build_pending`）、收回（`discard_new_process` 兩筆：清停機門檻、軟刪除）；服務啟動時的收回記「系統（服務重新啟動時處理中斷的建模）」。
- 換關保存不寫稽核（不是決定，只是暫存）；誰最後改的寫在 `updated_by`，清單看得到。
- 姓名都是頁首自己填的（UI-Q1）；AD 之後（P3-4）才有可信的身分。

### 3.10 為什麼不用更簡單的做法（Rule 2）

| 做法 | 為什麼不選 |
|---|---|
| Dash `storage_type="local"`／`persistence`，進度存在瀏覽器 | 換電腦、換瀏覽器就沒有；控制室共用電腦上會把上一個人的姓名與勾選留給下一個人（違反 UI-Q1「只記在這個分頁」）；Dash 的 persistence 只還原「使用者親手改的值」，被 callback 寫的值不還原；也解決不了 -c |
| 進度寫進網址 | 要動 UI-L2 的網址規則與鎖住它的測試；網址太長；多份草稿時不知道跳哪一份 |
| 只把存檔改成「先寫暫存檔再改名」 | 只解決 -c 的一半（還是可能在改名後、寫登錄前中斷），也沒解決 -a |
| 接續時整個精靈重新畫一份新的元件 | 新元件照樣觸發 `_on_dataset` 等回預設；改動更大 |
| 建模紀錄寫在草稿裡（初稿） | -c 會依賴「這個分頁剛好有草稿」；建模寫草稿又牽涉「誰改過」的衝突判斷（紅隊 T6、T8）；拆成獨立小檔更簡單，而且可以先做 |
| 每打一個字就保存（初稿） | 多出請求順序（要用計時判斷舊請求，而那個計時器重開機就歸零，紅隊 T7）與每次保存的檢查成本（紅隊 T15）；驗收句不需要 |
| 用 20 秒逾時判斷「載入完成」（初稿） | 沒有計時器、只在下一次觸發才判斷；實測連鎖要 13～14 秒，慢一點的電腦就超過；逾時後還會讓草稿忘記建好的版本（紅隊 T3）。改用「設定全部對上」，不需要猜時間 |
| 從產線進精靈時自動接著做（初稿） | 會把舊的、做完的、被取代的、別人的草稿帶進來（紅隊 F1、T17）；改成上方提示，多按一下 |
| 等待期間整頁鎖住（紅隊 T4 做法一） | 「永遠載入不完」時整頁鎖死就是死路；改用「載入中被改＝當成人改的、照舊作廢」（做法二） |

### 3.11 牽動的既有選擇（README §0.3-7；裁決後同步 `docs/design/user_choices.md`）

| 既有選擇 | 這份設計的影響 | 為什麼不違反／要記什麼 |
|---|---|---|
| UI-Q1 目前使用者只記在這個分頁 | 草稿在伺服器記 `created_by`／`updated_by`／`history` 的姓名 | UI-Q1 管的是頁首姓名存在哪、怎麼帶入；把「誰做的」寫進伺服器紀錄和停機門檻修改紀錄、稽核同一性質（HEAD 已如此）。不把任何姓名帶回輸入欄。user_choices UI-Q1「相關」加一行 |
| UI-G1：理由、勾選、依據不帶入（`tests/test_ui_common_g1.py` T-N3） | 接著做時理由、勾選、依據都不帶回 | 照舊成立；本設計明確沿用（初稿把停機門檻理由帶回，違反這一條，紅隊 T2） |
| P1-0 停機門檻設計 §4.1「輸入框不預填建議值」 | 接著做時帶回**這份草稿自己填過**的門檻值 | §4.1 防的是「直接按儲存系統的建議值」；帶回的不是建議值；理由仍要重填，寫入一樣要修改人與理由 |
| 畫面流程 G2 V8「新增產線不沿用上一次的資料」 | 「接著做」會帶回草稿的資料 | V8 防的是「新的一次」誤用上一次的資料；接著做是人指定那一份、同一次建模的延續。按「新增監控產線」照舊清空，只在上方提示 |
| UI-L2 網址規則 | 不改規則；只改 `_URL_NO_WIZARD` 的說明文字 | `tests/test_line_page_l2.py` T-U5 的期望改成新文字（§6） |
| UI-Q2「不用重選、沒有死路」 | 本設計的動機之一 | — |
| D2／P0-6 建模與啟用分開 | 接著做只接回待啟用版本，不自動啟用 | 照舊 |
| F-39 第 5 項（危險動作不加確認視窗） | 放棄草稿不收回產線時用一般兩步（展開＋確定） | 那不是危險動作（不刪任何版本），兩步只防誤按 |
| P3-10 Q1 (a)、Q3 (a) | R2.2.4-a/-b/-c 上線必要；GAP-E 列已知沒涵蓋 | 批次精靈的續做由 §9 Q2 決定，不掛 GAP-E |
| 手冊 L111、L189；部署指南 L59–60、L76、L346、L386 | 舊說法「不保證保留」「請從這裡重新開始」 | 批 b 改寫；L386 依 Q2 |

---

## 4. 與其他批次的關係（不重複；重疊的寫由誰負責）

### 4.1 P1 剩餘（`docs/handoff/README.md` §2.2、`next_batches.md`）

| 批次 | 關係 | 誰負責／怎麼避免重複 |
|---|---|---|
| UI-G4（🟨 進行中）、13a UI-G4b | 只改資料管理，不動 `demo_app.py`（G4 規格 §0）；P3-10 §1.3 把 R2.2.4 的「之後補證據」寫成 UI-G4，但 G4 不做伺服器端進度 | R2.2.4-a/-c 由本設計負責；動工前重讀 G4 commit |
| 15a P3-9-1 | 刪 `demo_app.py` 的死碼 | 同檔，批 b 排在其後 |
| 16／17 UI-G5a、G5b | 改精靈與監控設定的用語、建禁止詞掃描 | 批 b 的新字串在 G5b 之後寫一次就用最終用語；批 a 只有主控台與 verify 文字 |
| 17a 補測試與小修 | 修 `_build` 提早返回少一個值、加 AST 測試鎖住「每個 return 的個數＝輸出個數」（`specs/P1-17a.md` T-17a-6b） | **批 a 排在 17a 之後**（同改 `_build`）；本設計的 `_build` 新出口（J1 寫不了、載入中拒建）都回 5 個值，`tests/test_p1_fixups_17a.py` 列入要跑的檔 |
| 17b P3-7-a、18 UI-W、19 清理、20 T7 | 無重疊；若批 a 在 UI-W 前做，走查會量到 | — |

### 4.2 P2（`designs/p2/design_final.md`）

- **P2-G2**、**P2-Q3**（第④關卡片內容）：批 c 把 `_build` 成功出口的卡片抽成 `_built_card(...)`，建模當下與接回共用，P2 加在 `acceptance_card` 的內容**自動**出現在接回的卡片上；先做的那一批把共用函式留著即可。
- **P2-B1～B5**（批次精靈）：本設計不碰（§9 Q2）。

### 4.3 其他 P3 與缺口功能批

| 項目 | 關係 | 誰負責 |
|---|---|---|
| **P3-9-2** 型別關卡轉綠 | 之後新增的程式不得有型別錯誤 | 新模組 `build_journal.py`、`wizard_drafts.py` 0 錯誤；若批 a 在 P3-9-2 之前做，照「淨新增 0」 |
| **P3-1** 已知事件（b2 改 `build_model_for_process` 與啟用關卡；E：精靈第④關依事件狀態加一句、建模後自動檢查） | 同一個函式與同一張卡片 | `before_save` 與 P3-1-b2 同函式，後做的一批重對；第④關文字放進共用 `_built_card`。**R1（服務重開後才確認存好的版本）不會觸發 P3-1 的「建模後自動檢查」**：後做的那一批負責補上（NOT VERIFIED，看 P3-1 實作） |
| **P3-7-b** 服務啟動時在背景先算燈號 | 同在啟動路徑 | 中斷處理只要毫秒級，排在背景計算之前；互不依賴 |
| **P3-10** 全系統驗收 | R2.2.4-a/-b/-c 的證據；R2.2.4 綁哪個精靈（§9 Q2） | P3-10-a 定稿子項時寫明綁定；P3-10-c 引用 T-BJ4、T-WR3、T-WR8 與批 a、c 的行為驗證紀錄；資料管理路徑的原子性由 P3-10-c 核實（§2.2） |
| **GAP-R2.1.1**「可建模」提醒（同一波設計） | 它的「去建模」用 `wiz-proc` 的 `preset`＋`prefill` 進精靈；產生新的 dict 選段規格 `{"auto", "product", "features"}`；它 §4 寫「R2.2.4 保存精靈狀態時連同 prefill 與 dict 選段規格一起保存」 | **本設計負責保存與還原**：`entry.prefill` 原封不動存、接著做時放回 `wiz-proc.prefill`；`settings.golden_spec` 存原值（含 `product`），所以 `settings_key` 自然分得出「限定產品」與否。**協調點**：(1) R2.1.1 若最後不把 `product` 放進 `golden_spec`、只靠 `prefill` 傳，`settings_key` 要另加 `prefill.product`；(2) R2.1.1 依 `prefill` 預填第①關的 callback，在接著做的載入中要讓位給 `settings`（不然會把人改過的值蓋回 prefill）；(3) R1 接回的版本不會跑 R2.1.1「建模成功後寫 `product_watch`」，**後做的那一批**負責補上。初稿寫「限定產品的自動建議結果存在 `auto_runs`、接續時直接還原」沒有根據，已刪除 |
| **GAP-R0.4.1** 狀態表（色碼集中） | 清單的狀態字與橘字 | 若 R0.4.1 先做，清單用它的狀態色；否則沿用 `wb.notice` 的等級 |
| **GAP-R2.3.1** 每週預期誤報（改 `acceptance_card` 首屏） | 第④關卡片內容 | 同 P2-G2：共用卡片函式 |
| GAP-R1.1.2.3 資料中斷事件 | 無重疊（那是產線資料中斷，不是服務中斷） | — |
| R5.3.1、R2.2.4-d/-e（限期） | 日後的入口與擁有者 | 那一批在草稿加 `origin`／`owner`（加法）；本設計沒有「自動接別人草稿」的行為，不必反轉 |
| N6 草稿擁有者離職（已知沒涵蓋） | 依賴擁有者 | P3-4（AD 之後） |

---

## 5. 實作批次

每批照 `batch_protocol.md`（先寫測試、確認紅；新測試不得與既有重複；實作中只跑受影響的測試，commit 前全套一次；型別比對；變異驗證；≥2 視角獨立複審；devlog）。三批都不動偵測器數學、`benchmark.py`、登錄與模型檔格式、`runner.atomic_json_write`。

### P3-10-G-R2.2.4-a　建模中斷不留孤兒（建模紀錄、服務啟動時收拾；沒有新畫面）

- **範圍**：
  - 新模組 `src/health_index/deploy/build_journal.py`：`open(models_dir, *, started_at, by, target)`（回傳物件：`update(**fields)`、`close()`＝刪檔並放鎖；建立時拿 `file_lock(path, blocking=False)`）、`reconcile(registry_path, models_dir, data_dir, *, at, by) -> list[dict]`（§3.5 R1～R3）。
  - `demo.build_model_for_process(..., before_save=None)`：在 `save(bundle, path)` 前一行呼叫 `before_save(f"{stem}.joblib", version)`。
  - `demo_app._build`：J1～J6（J1 之後包 `try/finally`）；J1 寫不了 → 回 5 個值的失敗出口。
  - `demo_app.py` 的 `if __name__ == "__main__":`：`app.run` 之前呼叫 `reconcile` 並印一行。
  - `storage.verify`：`_interrupted/` 有檔時多印一行提醒（只加輸出）。
- **改動檔**：新 `src/health_index/deploy/build_journal.py`；`src/health_index/deploy/demo.py`（一個參數、一行呼叫）；`src/health_index/deploy/storage.py`（verify 一行）；`frontend/demo_app.py`（`_build`、`__main__`）；新 `tests/test_build_journal.py`；`docs/guides/deploy_guide.md`（資料夾、verify 提醒、啟動時處理）；devlog。
- **驗收測試**：T-BJ1～T-BJ8（§6.1）。
- **要跑的既有測試**：直接呼叫 `_build` 的 10 個檔（`test_assets_demo`、`test_fwer_rule`、`test_line_stop_gap`、`test_p0_closeout`、`test_storage_safety`、`test_ui_common_g1`、`test_ui_priority_shell_g3`、`test_ui_residue_g2`、`test_workbench_ui`、`test_workspace_datasets`；紅隊與修訂者 `git grep` 一致）＋17a 的 `tests/test_p1_fixups_17a.py`＋呼叫 `build_model_for_process` 或 `storage.verify` 的檔（動工時 `git grep` 列出）。預期不需要改既有測試的期望值（`_build` 輸出不變；`wizard-pending` 不變；verify 只在有 `_interrupted/` 時多一行）。
- **行為驗證**（第二位檢查者，隔離複本、8450–8499 中指定的 port、只停自己的 PID）：TEP 新增產線，按「建立模型」後在驗收途中 `taskkill /PID <自己的 PID> /F` → 重新啟動：主控台出現處理說明、首頁沒有空殼產線、「已移除的製程」列出它、再建模成功；為既有產線做同樣操作：什麼都沒留下、再建模成功。「寫完模型檔、寫登錄之前」那一瞬間在瀏覽器裡停不到，由 T-BJ4 的子程序故障注入負責。核對 `catalog.sqlite3` sha256 與 `data/models` 不存在。
- **依賴**：17a 已 commit。與 P3-1-b2 同改 `build_model_for_process`，後做的重對。
- **建議時機**：§9 Q1。

### P3-10-G-R2.2.4-b　換關保存、未完成的建模清單、接著做第①～③關、放棄

- **範圍**：
  - 新模組 `src/health_index/deploy/wizard_drafts.py`：`DraftStore(data_dir)`：`create(entry, *, by, at, tab)`、`read(id)`、`list(include_closed=False)`（讀不到的以錯誤列回，不拋）、`save(id, state, *, tab, seen_rev, by, at)`（§3.3；回 `saved`／`unchanged`／`conflict`／`closed`）、`close(id, *, reason, by, at, tab=None)`；`settings_from_ui(...)`、`settings_key(...)`、`target_matches(settings, input_id, value)`；`resume_payload(draft, *, registry_path, data_dir, now)`（不含 `built` 的部分）；`close_reason(draft, registry)`（本批只有「產線已移除」；`built` 的三條在批 c）。
  - Store：`wiz-draft`、`wiz-settled`、`drafts-refresh`。
  - 新 callback：`_autosave_draft`、`_wiz_name_resume`、`_wiz_draft_info`、`_goto_confirm`、`_drafts_list`、`_discard_draft`。
  - 改 callback：`_enter_wizard`（加 `draft-resume`）、`_wiz_source`、`_wiz_bind`（資料來源）、`_reset_wiz_created`、`_reset_wiz_stopgap`、`_on_dataset`、`_golden_modes`、`_golden_preview`、`_invalidate_legacy`（`wiz-proc` 分支的 `resume.step`、載入中與 `policy-refresh`；本批沒有接回版本）、`_build`（載入中拒建）。
  - 監控設定「未完成的建模」區；`_URL_NO_WIZARD` 文字；`PREFILL_PATTERN` 與 `_PREFILL_KEYS` 加 `draft-discard-actor`。
- **改動檔**：`frontend/demo_app.py`、`frontend/workbench.py`（清單畫面函式、`PREFILL_PATTERN`）、新 `src/health_index/deploy/wizard_drafts.py`、`docs/operator_manual.html`、`docs/guides/deploy_guide.md`；新 `tests/test_wizard_drafts.py`、`tests/test_wizard_resume_ui.py`；**改** `tests/test_line_page_l2.py` T-U5（`?page=wizard` 那一例的期望，§6.2）；§9 裁決的同步：`docs/handoff/decisions_log.md`、`docs/design/user_choices.md`（若裁決時還沒寫）。
- **驗收測試**：T-WD1～T-WD5、T-WR1～T-WR5、T-U5 改期望（§6.2）。
- **要跑的既有測試**：`test_line_page_l2.py`、`test_line_page_l4.py`、`test_navigation_ui.py`、`test_ui_common_g1.py`、`test_ui_priority_shell_g3.py`、`test_ui_residue_g2.py`、`test_workspace_datasets.py`、`test_p0_closeout.py`、`test_workbench_ui.py`、`test_line_stop_gap.py`（`_golden_preview(*args)`）、`test_storage_safety.py`（`_wiz_bind`）、`test_api_sources_ui.py`（`_wiz_source`）、`test_p1_fixups_17a.py`（`_build` 的 AST）。預期只有 T-U5 要改期望（新參數都放在最後、有預設值；`_wiz_bind` 輸出個數不變；`wiz-proc` 一般進入的內容不變）。
- **行為驗證**（第二位檢查者，隔離複本、指定 port、只停自己的 PID）：按「新增監控產線」（沒有 preset）、TEP 示範資料、長度優先、取消 2 個參數、每段 120 筆，停在第③關 → 關掉整個瀏覽器 → 新分頁開首頁 → 監控設定 →「未完成的建模」→「接著做」：記下「正在載入」持續幾秒；到第③關、資料來源與資料、參數、選段方式、每段筆數都在，停機門檻理由是空的，側欄一直亮「監控設定」。同樣流程用一份自家資料版本再走一次（量載入時間、確認第②關確認要重勾的提示與按鈕）。在「之前開過精靈、選著別份資料」的分頁也接著做一次。兩個分頁各改一次：後改的出現衝突說明、草稿沒有被蓋掉。從產線按「建立／更換模型」與按「新增監控產線」都看得到上方提示、不按就是全新的。放棄（不收回／收回）各一次。
- **依賴**：P1 的 P3-9-1、G5a、G5b 已 commit（同檔、用語）。不依賴批 a。

### P3-10-G-R2.2.4-c　接回已建好的版本（第④／⑤關）

- **範圍**：`_build` 成功後把結果記進草稿（`DraftStore.record_build`，同 §3.3 的衝突規則；加 `State("wiz-draft")` 放在最後）；衝突、已結束、讀不到 → 照常建模、卡片加說明；建模紀錄加 `draft`、`settings`、`key`；`reconcile` 把結果寫進草稿（§3.5 第 4 點）；`resume_payload` 的 `built` 核對；`close_reason` 的三條 `built` 規則；`_invalidate_legacy` 顯示接回的版本、接回版本的「同指紋不作廢」、作廢時加說明；把 `_build` 成功出口的卡片抽成 `_built_card(pid, record, *, acc, dataset, gap_note=None, anon_note=None, resumed=None)`：**自己**依 `record.provenance` 與 `_wsd.is_own(dataset)` 算 `wb.own_data_notice`（T-W14、Q-M1「每處都標效能未驗證」）、含 `_policy_diff_notes(acc, line=…)`、標題放在 `{"type": "wizard-build-head", "pid", "mid"}` 區塊內（`_wizard_build_head` 才能在啟用後重畫）；`resumed` 有值時最上方加接續說明。
- **改動檔**：`frontend/demo_app.py`、`src/health_index/deploy/wizard_drafts.py`、`src/health_index/deploy/build_journal.py`；`tests/test_wizard_drafts.py`、`tests/test_wizard_resume_ui.py`（加條目）。既有測試沒有對 `wizard-pending` 做整個 dict 比對（修訂者 `git grep` 核對：`test_p0_closeout.py:249`、`test_workbench_ui.py:402/422`、`test_assets_demo.py:213` 都只取欄位），而且 `_build` 回傳的 `wizard-pending` 本版不加欄位，預期不必改期望。
- **驗收測試**：T-WD6、T-WD7、T-WR6～T-WR9（§6.3）。
- **要跑的既有測試**：批 a 的清單＋批 b 的清單。
- **行為驗證**：TEP 建到第⑤關 → ①關掉整個瀏覽器再從清單接著做；②`taskkill /PID <自己的 PID> /F` 停掉服務、重新啟動、重新整理再接著做——兩種都回到第⑤關、第④關卡片是同一個 v1、第①～③關的值都在、側欄一直亮「監控設定」；③在精靈裡啟用 v1 後，從產線按「更換模型」：上方不再列出那一份；④另一個分頁已衝突時按「建立模型」：版本照存、卡片寫「沒有存到未完成的建模」；⑤用自家資料走①，接回的卡片有「效能未驗證」；⑥核對 `catalog.sqlite3` sha256 與 `data/models` 不存在。
- **依賴**：批 a、批 b。

---

## 6. 測試計畫（只測新增或改變的行為）

**重複檢查**（`batch_protocol.md` §1，使用者 2026-10-14）：`git grep -n -i -E "wizard_drafts|build_journal|before_save|_interrupted|_building|接著做|draft-resume|wiz-draft|wiz-settled" HEAD -- tests src frontend` 在 HEAD 只有無關的 `before_save` 字樣（`test_data_workspace_ui.py:28`、`test_data_workspace_ui_p011.py:150` 是資料管理「保存前」的測試名稱）；`draft` 只出現在 API 連線草稿與一行英文註解；`settings-resume` 是同一分頁的按鈕路由（`test_line_page_l2.py` T-U3，本設計不改它）。**不再寫**、改由既有測試守住的：精靈畫面歸監控設定（`test_navigation_ui.py:50`）；不借用別條線的模型（同檔 `test_resuming_training_cannot_use_the_last_viewed_other_process_model`）；非接續時各 callback 的回傳（`test_ui_residue_g2.py` T-V13 L320–333、L361–362；`test_ui_common_g1.py:361–366`；`test_p0_closeout.py:68–75`；`test_workspace_datasets.py:500–510、817–822`；`test_line_stop_gap.py:1005–1030`；`test_api_sources_ui.py:76–98`；`test_workbench_ui.py:310、668–676`）；`_enter_wizard` 等的輸出個數（`test_line_page_l2.py` T-U7b）；`atomic_json_write`、`file_lock` 本身的行為。

### 6.1 批 a（`tests/test_build_journal.py`；合成資料、tmp 資料夾、子程序用 `python -I`）

| 編號 | 情境與斷言 | WHY | 變異（拿掉要紅） |
|---|---|---|---|
| T-BJ1 | `open` 之後 `_building/bj-….json` 存在、欄位齊全、UTF-8、沒有絕對路徑（掃描 `:\`、開頭 `/`）；`close()` 之後檔案不在、鎖放開（另一執行緒拿得到） | 換電腦、搬資料夾後中斷處理仍要找得到東西（P0-2）；忘了放鎖會讓之後的中斷處理永遠跳過 | `artifact.path` 寫成絕對路徑；`close()` 不放鎖 |
| T-BJ2 | `build_model_for_process(before_save=f)`：`f` 只被呼叫一次，參數是最後的檔名與版本號，呼叫當下檔案還不存在；`before_save=None` 時結果與原本相同；`f` 拋錯 → 沒有模型檔、登錄沒有新紀錄 | 紀錄要在檔案出現之前記下檔名，事後才分得出「是不是這次留下的」；寫不了紀錄就不能寫檔 | 改成寫檔之後才呼叫 |
| T-BJ3 | R1：子程序在 `record_build` 之後、刪紀錄之前 `os._exit(1)` → `reconcile` 後登錄與檔案都不變、紀錄標 `resolved` 且 `notice` 是 R1 | 版本其實存好了，不能被當成孤兒搬走或叫人重建（會多一個重複版本） | 拿掉 R1，一律當作沒存好 |
| T-BJ4 | **R2.2.4-c 驗收句**：子程序在 `save()` 寫完模型檔之後、`record_build` 之前 `os._exit(1)` → `reconcile` 後：登錄沒有這個版本、`<產線>__vN.joblib` 不在最上層、`_interrupted/` 裡有一個**位元組相同**（sha256）的檔、`storage.verify` 不再提醒「未被登錄引用的模型檔」而且多一行 `_interrupted/` 提醒、同一條線再建模成功（不是 `artifact_exists`） | 「寫完工件、寫入中繼資料之前注入失敗：重啟後沒有孤兒紀錄」；不收拾就是「模型檔已存在」死路 | 拿掉搬檔；搬檔改成刪檔（sha256 會紅） |
| T-BJ5 | R3：子程序在新產線建好、模型還沒存時結束 → 產線被收回（稽核寫「系統…」）；已寫入這條線停機門檻（J3b 有版本號）→ 設定一併清除；J3a 記了 `"writing"`、J3b 沒記到 → 從 `policy.read` 找到本線設定並清除；那條線已有一個模型（含已刪除）→ 不收回 | 不留空殼產線，也不留「沒有產線在用的設定」（G3 同一規則）；有版本的線不能被當空殼 | 拿掉 R3；拿掉「writing」的查找；拿掉「沒有任何模型」條件 |
| T-BJ6 | 另一個程序握著紀錄的鎖 → `reconcile` 不改紀錄、不搬檔、不收回；鎖放開後才處理 | 不小心同時開兩份服務時，不能把別人正在跑的建模當成中斷 | 忽略鎖 |
| T-BJ7 | `storage` 判定資料不見或損壞（`registry_write` 被擋）→ `reconcile` 不寫、不搬、不收回 | P0-3／N2：資料不見時不能寫 | 拿掉 `require_writable` |
| T-BJ8 | `_build` 接上紀錄：用替身包住 `demo.create_process` 斷言呼叫當下紀錄已存在且鎖被握著；成功後 `_building/` 沒有紀錄；G3 四個失敗出口各一例 → 沒有紀錄、G3 的結果與改前相同；J1 寫不了（替身讓 `open` 拋 `OSError`）→ 回 5 個值、訊息含「無法寫入建模紀錄」、登錄沒有新產線；每個出口之後另一執行緒拿得到鎖 | 中斷處理全靠這份紀錄；忘了刪或忘了放鎖會讓之後誤判；寫不了紀錄卻照建，就回到 HEAD 的死路 | J1 移到 `create_process` 之後；失敗出口不刪紀錄 |

- T-BJ3～T-BJ6 用子程序模擬「程序被殺」（`os._exit` 不跑任何 `finally`），合成資料一次建模約 4.2 秒（§7），這幾條預估合計約 20～30 秒（NOT VERIFIED）。

### 6.2 批 b（`tests/test_wizard_drafts.py`、`tests/test_wizard_resume_ui.py`；`import frontend.demo_app` 前照 `tests/test_ui_residue_g2.py` 開頭隔離資料夾）

| 編號 | 情境與斷言 | WHY | 變異（拿掉要紅） |
|---|---|---|---|
| T-WD1 | 建立→保存→讀回：`settings`、`step`、`created` 相同；沒有絕對路徑、UTF-8；**不含**任何姓名欄的值、「我確認」勾選、依據、**停機門檻理由** | 草稿要能跨電腦接著做；姓名只記在分頁（UI-Q1）、理由與勾選不帶入（UI-G1 T-N3），不能被下一個人接到 | 把 `wiz-sg-actor` 存進 `settings`；把 `wiz-sg-reason` 存進 `settings` |
| T-WD2 | 分頁 A、B 都在 rev r 載入；A 存 → B 存回 `conflict`（含最後修改人與時間，檔案仍是 A 的內容）；同一分頁用舊的 `seen_rev` 連續存都成功；`last_tab == "system"` 的寫入之後分頁存 → `conflict`；內容相同 → `unchanged`、`rev` 不變 | 兩人同時改同一份會互相覆蓋（first_principle）；同分頁建模後不能被自己擋住；系統處理過中斷之後舊分頁不能蓋掉 | 拿掉跨分頁檢查；拿掉「同分頁放行」 |
| T-WD3 | `settings_key`：參數順序不同、區間是 float／int、名稱前後空白 → 相同；資料、參數集合、選段規格（含 dict 規格的 `product`）、每段筆數、名稱、停機門檻值任一不同 → 不同 | 「設定沒變」是判斷「接回的版本還算不算數」的唯一依據；漏一項就會把用別的設定建的版本當成這組設定的結果 | 指紋拿掉每段筆數；拿掉 dict 規格的 `product` |
| T-WD4 | `resume_payload`（不含 `built`）：資料版本不見 → 第①關、說明；參數一部分不在 → 拿掉並列出；剩不到 2 個 → 全選；產線已移除（為既有產線）→ 不能接著做；產線改用資料管理使用版本 → 不能接著做；這份建的產線已移除 → `created` 只剩嘗試次數；正常 → `key` 等於調整後設定的指紋、帶 `rev` | 不能把對不上的設定端出來（Rule 12）；分頁要拿到載入時的 `rev` 才能判斷衝突 | 拿掉參數交集；不帶 `rev` |
| T-WD5 | 自動結束（本批部分）：為既有產線、產線移除 → `closed`（理由）、檔案仍在、`list()` 不列；讀不懂的 `schema_version` 2 → 列成讀不到、不改檔 | 清單不留做不下去的東西，但紀錄要留；降版不能悄悄改壞較新的檔 | 結束改成刪檔；讀到 2 照樣當 1 用 |
| T-WR1 | `_autosave_draft`：沒有 `wiz-proc` 不存；`wiz-proc` 觸發 → `wiz-draft` 換成新的一次（`draft_id` 為 None 或接續那份）且不寫檔；第①關少於 2 個參數按「下一關」→ 不建草稿；按「下一關」到第 2 關 → 建立、`created_by`＝目前使用者（空白＝「未具名」）；載入中不存；`registry_write` 被擋 → 狀態列寫原因；衝突 → 狀態列寫最後修改人並之後不再存；離開精靈 → 存、沒改東西 → 不寫；**改參數、打名稱不會觸發保存**（只有三種觸發者） | 只在第①關看看就走的不留草稿；載入到一半的值不能被存成草稿；連按兩次「新增」不能寫進同一份 | 拿掉「載入中不存」；拿掉「wiz-proc 觸發＝新的一次」 |
| T-WR2 | 接續的新分支（用 `btn-new` 型的 `wiz-proc`，沒有 `preset`）：**新產線 ×（還沒建線／已建線）×（示範資料／自家資料）四例**：`_wiz_source` 由 `wiz-proc` 觸發時，選項依 `settings.source`、值＝`settings.dataset`，在同一次回傳；載入中由 `wiz-source` 觸發也回 `settings.dataset`；`_wiz_bind` 的 `wiz-source`＝`settings.source`；`_wiz_name_resume`＝`settings.name`；`_reset_wiz_created`＝`resume.created`；`_reset_wiz_stopgap`＝（門檻值，目前使用者，`""`）——**理由是空的**；`_on_dataset`、`_golden_modes` 在載入中回草稿的值；`_golden_preview` 在載入中、輸入還沒對上時不送規格；**載入完成後**同一份資料再被寫入 → `_on_dataset` 回預設；`_wiz_name_resume` 的 Input 只有 `wiz-proc` | 最常見的情境是從「新增監控產線」開始；漏一個就會把資料清空、整串回預設（紅隊 T1）；理由帶回就是冒名（紅隊 T2）；還原分支一直有效會把之後的正常操作改回草稿值（紅隊 T5） | 拿掉 `_wiz_source` 的接續分支；把理由帶回；讓還原分支不看載入狀態 |
| T-WR3 | `_invalidate_legacy` 載入中（本批沒有接回版本）：把「資料、參數、選段規格、每段筆數、名稱」以目標值**依所有排列順序**餵進去 → 關卡從頭到尾是 `resume.step`、全部對上時 `wiz-settled`＝`settled`；載入中某一項送來**不是目標的值**（例如每段筆數 120→200）→ 照 HEAD 作廢、`wiz-settled`＝`changed`；載入中 `policy-refresh` → 作廢；載入中呼叫 `_build` → 不建模、`wizard-bundle`／`wizard-pending` 是 `no_update` | Dash 連鎖先後不固定，中途就作廢會回不到原關卡；載入中人改了設定必須照舊作廢（紅隊 T4）；載入一半就建模會用錯的設定建 | 拿掉載入中的逐項比對（一律放過）；拿掉 `_build` 的載入中拒建 |
| T-WR4 | 入口與提示：`build-cta` 進來 → `wiz-proc` 與改前相同、上方列出這條線的未完成建模（含日期與人）與按鈕；`btn-new` 進來 → 列出新增產線的（最多 3 份）；已結束的不列；按提示或清單的 `draft-resume` → `wiz-proc` 帶 `draft_id` 與 `resume`；重新掛載的按鈕（值 0）不算點擊；按下時核對不通過 → 不換頁、提示重畫寫原因；`_goto_confirm` 只寫 `wstep`＝2；「回第②關勾選」只在自家資料、沒有接回版本時出現（示範資料接續時沒有這句） | 不能自動把舊的或別人的草稿帶進來（§9 Q3）；新增產線的草稿也要找得到（紅隊 F7）；示範資料沒有確認框，不能叫人去找（紅隊 F5） | 提示列出已結束的；`_enter_wizard` 把重新掛載當點擊 |
| T-WR5 | 清單：列出進行中草稿的關卡、狀態、建立人與最後修改人、日期時間；這個分頁正在做的那一列沒有「接著做」；讀不到的檔列出原因、不中斷整張清單；不能接著做的停用並寫原因；放棄（不收回）：一般兩步、記頁首姓名或「未具名」；放棄（會收回）：紅框、沒填姓名時按鈕停用、收回後產線在已移除清單；兩種放棄後待啟用版本與模型檔都還在 | 放棄不能刪掉別人要審的版本；只有真的會收回東西時才需要危險動作的名義（紅隊 F12） | 放棄時順便刪待啟用版本；收回有版本的線 |
| **改** T-U5（`tests/test_line_page_l2.py`） | `("?page=wizard", "settings", None, …)` 那一例的期望文字改成含「未完成的建模」（標題仍含「建模精靈」）；docstring 加 WHY：說明要指向真的走得通的路，不能再寫「請從這裡重新開始」 | 行為改變就改既有那條，不另寫平行的一條（batch_protocol §1；紅隊 T14） | 文字改回舊的 |

### 6.3 批 c（同兩個檔，加條目）

| 編號 | 情境與斷言 | WHY | 變異（拿掉要紅） |
|---|---|---|---|
| T-WD6 | `resume_payload` 的 `built`：版本仍是待啟用、設定沒有被調整 → 接回；設定有調整 → 不接回、說明；版本已刪除 → 不接回 | 不能把已刪除的版本或設定對不上的版本端出來 | 拿掉版本狀態檢查 |
| T-WD7 | `close_reason` 的 `built` 三條：版本已是現役 → `closed`（「完成」）；版本已刪除或已不是待啟用 → `closed`；這條線有比它新的版本 → `closed`；沒有 `built` 的草稿在這條線出了新版本時**不**結束 | 已經做完、被取代的草稿不能再被帶回來，一按啟用就會換掉別人的現役版本（紅隊 F1、T17） | 拿掉「有更新的版本」那一條 |
| T-WR6 | `_build` 與草稿：有草稿、同分頁 → `record_build` 寫入 `built`（`key` 等於建模當下設定的指紋）、`step=4`、`settings`、`created`，之後同一分頁換關保存仍回 `saved`；這份已被別的分頁改過（衝突）→ 照常建模、版本存成待啟用、草稿**不變**、卡片有「沒有存到未完成的建模」；草稿已結束 → 同上；沒有草稿（既有測試的呼叫方式）→ 不碰任何草稿檔 | 衝突的分頁建好的版本不能寫進草稿、也不能害另一個分頁被擋（紅隊 T6、F10）；工作不能白做 | 衝突時照樣寫草稿；拿掉「同分頁放行」 |
| T-WR7 | `reconcile` 與草稿：R1 → 草稿 `built` 接上那個版本、`step=4`、`last_tab="system"`、`notice` 是 R1，之後舊分頁保存回 `conflict` 且狀態文字含「系統」；R3 → 草稿 `created` 只剩嘗試次數、`notice` 是 R3 | 服務重開後接著做要看得到真實結果；舊分頁不能把系統處理的結果蓋掉 | 系統寫入不改 `last_tab` |
| T-WR8 | **R2.2.4-a 端到端（單元層）**：**用 `btn-new` 建立的草稿**（沒有 preset）、合成資料建到第⑤關 → 模擬全新分頁（所有 Store 為空）→ 從清單接著做 → 依多種順序呼叫連鎖 callback → 最後：關卡 5、`wizard-bundle` 指向同一個模型、第①～③關的值與建模時相同、`screen` 一直是 `wizard`／`settings`；再跑一次 `reconcile`（模擬服務重開）後重做 → 同樣結果；同樣流程用自家資料一次 → 接回的卡片含「效能未驗證」 | 驗收句 -a 的兩種情況；接回的卡片不能少掉「效能未驗證」（T-W14、Q-M1；紅隊 T20）；瀏覽器實測另由行為驗證負責 | 拿掉接回 `built`；`resume.step` 改成 1；`_built_card` 不算 `own_data_notice` |
| T-WR9 | 接回版本的作廢規則：載入完成後同值重送 → 不作廢；改了每段筆數 → 作廢、卡片多一句「上次建好的 v{N} 仍在…」；`policy-refresh` → 作廢（卡片與啟用區不會講不同的話）；**一般建模（不是接回的）**同值重送 → 照 HEAD 作廢 | 接回的版本不能被載入尾聲的重複寫入拿掉；但判斷規則改了一定要重新看（紅隊 T10）；一般建模的行為不能被順手改掉（Rule 3） | 「同指紋不作廢」套到一般建模；`policy-refresh` 不作廢 |

**既有測試要改的期望值**：只有 T-U5（批 b）。其餘照紅隊 T11 逐條核對、本版以設計避開：

| 紅隊列出會紅的既有測試 | 本版為什麼不會紅 |
|---|---|
| `tests/test_line_page_l4.py:246` T-U15（`out[6] == {"mode": "build", …}`）、`tests/test_workspace_datasets.py:508`（`wp == {"mode": "new", "preset": …}`） | `wiz-proc` 一般進入不加 `session`（改由 `wiz-proc` 當保存的 Input 分辨新的一次） |
| `tests/test_p0_closeout.py:68`、`tests/test_ui_priority_shell_g3.py:413`（解開 `_wiz_bind` 的 6 個回傳值） | `_wiz_bind` 輸出個數不變；`wiz-name` 由新的 `_wiz_name_resume` 寫 |
| `tests/test_ui_residue_g2.py:328`、`tests/test_workspace_datasets.py:507`（位置參數呼叫 `_enter_wizard`） | 新 Input 放在最後、參數預設 None |
| 直接呼叫 `_build` 的 10 個檔＋17a 的 AST 測試 | 輸出個數不變；新出口都回 5 個值；新的 State 放在最後、有預設值；`wizard-pending` 不加欄位 |

---

## 7. 成本（Rule 6）

**線上路徑（首頁燈號、自動監控、評分）：0。** 本設計只在精靈、監控設定頁與服務啟動時多做事。

**實測**（2026-10-14，本開發機；`git archive HEAD` 複本；隔離 `HEALTH_INDEX_*`；探針確認載入複本）

| 量什麼 | 結果 | 用在哪裡 |
|---|---|---|
| 草稿寫一次（拿鎖＋讀＋原子寫入，1,658 bytes，200 次；初稿） | 中位數 **4.44 ms**、p95 8.35 ms、最大 11.94 ms | 每次保存（只在換關、離開精靈；一次建模約 5～10 次） |
| `storage.inspect`＋`blocks("registry_write")`（小型隔離資料夾，30 次；初稿） | 中位數 0.3 ms、最大 14.2 ms | 每次保存前；有大型事件檔時未量（NOT VERIFIED，§10 第 4 點） |
| `demo.dataset_overview("tep_tp")`＋`dataset_preview`（初稿） | 0.042＋0.052 秒 | 接著做時重新載入資料 |
| **接著做的連鎖**：`resolve_golden_runs("tep_tp", mode, window=120)`＋取消 2 個參數時 `_fit_plan_hint` 的 `fit_plan_preview`（修訂者重量，`r224_rev\probe\chain.py`） | 穩定優先 6.69＋6.63＝**13.3 秒**；長度優先 6.76＋6.62＝**13.4 秒**（紅隊另一次實測 13.6／14.45 秒）；全選參數時 `_golden_preview` 直接用剛算好的段，只要約 7 秒 | 「正在載入」的時間；**接著做不省這段計算**（初稿說存 `auto_runs` 可省 7 秒，錯：`auto-runs` 平常是空的） |
| 合成資料從建產線到存成待啟用版本（初稿） | 4.21 秒、模型檔 103.7 KB | 子程序測試的成本 |
| TEP（tep_tp、穩定優先）同上（初稿） | **12.08 秒**、模型檔 306.3 KB | 「建模途中被關掉」的時間窗；`_interrupted/` 每個檔的大小 |
| `AssetStore.list_models`（登錄 2 筆；初稿） | 約 7 ms | 自動結束檢查、中斷處理 R1 |
| `import frontend.demo_app`（初稿） | 0.82 秒 | 測試檔載入 |
| 檔案鎖在程序被強制結束後是否放開（初稿） | 握著時 `LockBusy`；`Popen.kill()` 後立刻拿得到 | §3.5 |
| `runner.atomic_json_write` 在 Windows 的換行（修訂者 `probe\recheck.py`） | **CRLF** | §3.2 不要求 LF |
| 輸入框 debounce、`callback_map` 的寫入者與 `wiz-proc` 的 11 個 Input（修訂者） | 見 §1.2 | §3.3、§3.4 的依據 |

**估計（NOT VERIFIED；實作時量測寫 devlog）**

- 草稿大小：60 個參數時約 2～5 KB；1,000 份（含已結束）約 5 MB。建模紀錄：每份 < 1 KB，正常情況建模完就刪。
- 服務啟動時的中斷處理：每份留著的紀錄讀一次（毫秒級）；正常情況 `_building/` 是空的。
- 清單與精靈上方提示：每份進行中的草稿一次自動結束檢查（讀登錄）；畫清單時每份一次 `resume_payload`（含一次 `dataset_overview` 等級的讀取，TEP 約 0.04 秒）；草稿多時（例如 > 20 份）要改成只對畫面上那幾份核對——規格階段實測決定。
- 新測試：批 a 約 20～40 秒（子程序建模為主）、批 b／c 約 10～20 秒。
- 開發：批 a 小（2 個新函式＋`_build` 約十幾行＋測試）；批 b 最大（約 10 個 callback 改動、6 個新 callback、清單畫面；估計約與 UI-L2、L3 同級，那兩批各約 1,000～1,300 行含測試）；批 c 中等。

---

## 8. 風險與禁止事項

### 8.1 風險

1. **Dash 連鎖的先後**（最大風險）：接著做時十幾個 callback 被觸發、順序不固定。緩解：每個會寫那 6 個輸入的 callback 在載入中直接給目標值；`_invalidate_legacy` 在載入中逐項比對、全部對上才算完成；載入中出現不是目標的值就照舊作廢（保守）；載入中不能建模、不保存；T-WR3 用所有排列順序測；批 b、c 的行為驗證分別在「全新分頁」與「之前開過精靈的分頁」各走一次。
2. **永遠載入不完**：資料載入失敗等情況下，畫面一直寫「正在載入」並說明怎麼辦；人一改設定就恢復正常（§3.4）。殘留風險：使用者不看提示直接啟用接回的版本——那是同一個版本、同一份驗收，和到「模型與版本」啟用相同，不算錯誤。
3. **還沒按下一關的改動會遺失**：換關保存的取捨（§3.10）；畫面固定小字寫明。
4. **誤搬合法的模型檔**：只有「紀錄記的檔名＋登錄沒有引用＋修改時間不早於開始建模＋沒有程式握著紀錄的鎖」都成立才搬，而且只搬不刪。
5. **接到別人的草稿**：只有人按「接著做」才接；提示與接續說明寫是誰、什麼時候；確認、理由、姓名都不帶回。真正的擁有者與唯讀屬 R2.2.4-d（限期）。
6. **同一條線留好幾份草稿**：不按提示就會另開一份（§9 Q3 的代價）；清單有日期與人，可以放棄；做完、被取代的會自動結束。
7. **與 P1、P2、P3-1、其他缺口批同檔**（`demo_app.py`、`build_model_for_process`、`acceptance_card`）：一律以「檔案:函式」定位，動工前對當時 HEAD 重寫規格（`README.md` §0.4）。
8. **本版新做法沒有經過第二輪紅隊**（狀態行）：特別是 §3.4 的載入判斷與 §3.5 的獨立紀錄。

### 8.2 禁止事項

- 不改偵測器數學（`src/health_index/detectors/`、`health.py`）、`benchmark.py`、登錄與模型檔格式、`runner.atomic_json_write`。
- **不刪任何模型檔**：中斷留下的只搬到 `_interrupted/`；放棄草稿不刪版本。
- 不把姓名欄、「我確認…」勾選、依據、停機門檻理由、量測極限確認存進草稿或還原回畫面。
- 草稿與建模紀錄不放絕對路徑。
- 資料不見或損壞（`registry_write` 被擋）時不寫草稿、不搬檔、不收回產線。
- 不新增寫導覽 Store（`screen`、`fleet-line`、`evt-product`、`hist-proc`）的 callback；不改 `_enter_wizard`／`_build_entry`／`_open_step`／`_wiz_bind`／`_build` 的輸出個數；不改網址格式；一般進入時 `wiz-proc` 的內容不變。
- 一般建模（不是接回的版本）的作廢規則與 HEAD 相同。
- 不碰批次品質模型精靈（`batch_wizard.py`、`batch_onboarding.py`、`batch_analysis.py`），除非 §9 Q2 選 (b)。
- 不動使用者資料：`data/workspace/`（`catalog.sqlite3` sha256 `af899543cf1631d27ab7b55e4e46519ed3f3ed79819f6440d494c64e0f808f6e`）、`data/models`（必須不存在）、`%TEMP%\health_index_demo_models`、`C:\Users\Asus\.health_index`。任何會 import `frontend.demo_app` 或建立工作區的腳本先設 `HEALTH_INDEX_DATA_DIR`／`HEALTH_INDEX_MODELS_DIR` 並 assert；不建立指向 repo `data/` 的連結；伺服器用指定 port、只停自己的 PID。

---

## 9. 需要您決定的事（白話，依重要性）

**不需要動偵測器數學**，所以沒有「要不要改判斷方式」的題目。

**Q1 什麼時候做？**

先說三批各解決什麼：批 1 解決「建模途中服務被關，下次建模被擋、要找工程師」這個死路，以及留下空殼產線；批 2、3 才是「關掉瀏覽器或重開服務後接著做」。

- (a)（建議）**批 1 提前到 P1 裡做**（排在 17a 補測試與小修之後，因為兩批改同一個函式）；**批 2、3 在 P1 全部做完、型別關卡轉綠（P3-9-2）之後、P2 開始之前**連做。
  - 理由：批 1 小、沒有新畫面，卻是唯一會讓現場「走不下去、要找工程師」的地方，越早修越好；批 2、3 是原型 35 項核心之一，審查者的精簡版也要求「重啟可續做」，您決定 11 月測試當試點、沿用 35＋3 項標準（P3-10 Q6），試點時就會被看到。
  - 代價：P1 多 1 批、P2 往後延約 2 批。
  - 大約何時（NOT VERIFIED，只是推估）：依 10/06～10/14 的速度（有額度的日子每天約 3～6 批，10/12、10/13 沒有進度），批 1 大約在 P1 再做 8 批之後；批 2、3 在 P1 剩下約 12 批加 P3-9-2 之後，再約 1～2 個有額度的工作天。能不能在 11 月試點開始前完成，要看試點日期與每週額度，無法保證。
- (b) 三批都排在 P1、P3-9-2 之後、P2 之前。代價：死路的修正晚約 8 批才到。
- (c) 照 P3-10 原本的安排，P2 做完之後、正式上線驗收之前再做。代價：11 月試點時，關掉瀏覽器或服務重開仍要從頭建模；建模途中服務被關，仍可能卡在「模型檔已存在」要找工程師，或留下空殼產線。

**Q2 「關掉後可以接著做」這個要求，算不算也包括「批次品質模型」的 9 步精靈？**

- 背景：審查者的精簡版說這一項的精靈「也是 batch-AVM 精靈本身」（§1.1，就是批次品質模型的 9 步精靈）；專案說明也寫 9 步批次精靈是當前最優先。但 P3-10 判這一項的現況時只看「建立連續監控基準」的 5 關精靈。兩種讀法沒有定，上線驗收時檢查者可能拿批次精靈來驗。
- (a)（建議）**這次只做 5 關精靈**；同時在上線驗收標準（P3-10-a）寫明「這一項綁 5 關精靈」，把批次精靈的接著做**登記成「上線後限期補」**的一項，期限＝批次精靈的 P2 工作（B2～B5）做完後的下一個功能批。
  - 理由：P2 的批次工作會大改批次精靈，現在做大概要重做；它的中間結果（切批、轉換）放在記憶體，要存下來是另一套工作。
  - 代價：試點時批次精靈關掉後仍要從頭做；上線報告的限期清單多一條，正式上線時要您簽。
- (b) 一起做：等 P2 批次工作做完再加 1～2 批。代價：多 1～2 批；試點前做不完。
- (c) 不登記，直接解讀成只有 5 關精靈。代價：檢查者讀法不同時，正式上線驗收才發現不過；不建議。

**Q3 從某條產線按「建立／更換模型」（或按「新增監控產線」）時，如果有一份沒做完的建模，要怎麼辦？**

- (a)（建議）**問一次**：精靈照常從第①關開始，上方寫「這條線有一份王小明 10/14 15:20 做到第③關的建模〔接著做〕」，要接才按。
  - 理由：不會把很舊的、已經做完的、被別人新版本取代的、或別人做到一半的草稿直接帶進來（一按啟用就可能換掉別人的現役版本）；之後做「草稿擁有者、他人唯讀」時不必反過來改；只多按一下。
  - 代價：不按就會另開一份，同一條線可能留好幾份（清單有日期與人，可以放棄；做完、被取代的會自動結束）。
- (b) 7 天內、同一個人做的自動接著做；其他的照 (a) 提示。代價：要定天數；「同一個人」靠頁首自己填的名字（AD 之前不可靠）；仍可能自動接到已經不想要的那一份，要再到清單放棄。
- (c) 只能從「監控設定 → 未完成的建模」接著做，產線那裡不提示。代價：多一個步驟；在產線那裡不知道有未完成的，容易重做。

**已照您先前的裁決定好、不另外問的事**（要改請指名）：

- 接著做時，第②關「我確認…」兩個勾選與依據、停機門檻的理由都要重新填，核對人與修改人自動帶目前使用者。依據：UI-Q1 與 UI-G1（「理由、勾選一律不帶入」已用測試鎖住）。
- 關掉瀏覽器之後，從「監控設定 → 未完成的建模」或精靈上方的提示接著做；重新整理不會自動跳回精靈。依據：UI-L2 的網址規則不改。
- 建模途中服務被關掉時，系統自動收拾（已存好的接回、存到一半的檔搬開不刪、空產線收回）。依據：P3-10 Q1 (a) 已把「中途失敗不留孤兒紀錄」定為上線必要，不收拾就過不了。

---

## 10. 不確定處（NOT VERIFIED 與查證方法）

| # | 事項 | 現況 | 怎麼查證 |
|---|---|---|---|
| 1 | §3.4 的還原與載入判斷在 Dash 4.4.1 真實瀏覽器裡能否每次都回到原關卡 | 只有讀程式、`callback_map` 與 G3 devlog 的實測紀錄；沒有實作、沒有瀏覽器實測 | 批 b 動工時先做探針（隔離複本、指定 port）：全新分頁與「之前開過精靈的分頁」各接著做 10 次，情境含「長度優先＋取消 2 個參數」、自家資料（`_wsd.auto_golden`）、全新分頁的預設資料連鎖同時在跑；記錄到達關卡與「正在載入」時間；T-WR3 鎖住邏輯 |
| 2 | 同一分頁連按兩次「下一關」，兩個保存請求順序顛倒 | 同分頁一律放行，最壞是草稿記到前一關；下一次換關就更新 | 行為驗證時在網路面板看請求順序 |
| 3 | P3-10 檢查者把「第 5 步」讀成本系統第⑤關或原文「驗收證據」；「從清單按一下接著做」算不算「回到第 5 步」 | 本設計回到存檔時的那一關（含第⑤關），兩種讀法都滿足；後者由 P3-10-c 檢查者判 | P3-10-a 定稿子項時寫明（與 §9 Q2 的綁定一起寫） |
| 4 | 每次保存前 `storage.inspect` 的成本 | 只量了小型隔離資料夾（≤ 14 ms）；紅隊指出它會讀完整的登錄與事件檔，`IncidentStore.snapshot` 用會阻塞的鎖（最多等 15 秒）。改成只在換關保存後次數少很多，但自動監控正在寫事件時仍可能卡一下 | 批 b 用含大型事件檔的隔離工作區量，並在自動監控寫入時量一次；太慢就改用不阻塞的檢查或每分鐘最多查一次，寫進規格 |
| 5 | 自家資料版本在接著做時的載入時間 | 只量 TEP | 批 b 行為驗證時量，並更新「正在載入」的時間說明 |
| 6 | 網路磁碟上的檔案鎖 | `filelock.py` 已註明不可靠、手冊寫不支援 | 不在本設計處理 |
| 7 | 服務重開但分頁沒關時，舊分頁照常可用；關掉瀏覽器但服務照跑時，已按下的建模會在伺服器做完 | 讀程式推論 | 批 c 行為驗證順便觀察 |
| 8 | P3-1「建模後自動檢查」、GAP-R2.1.1「建模成功寫 product_watch」在 R1 時沒有被執行 | 兩個設計都還沒實作 | 後做的那一批負責補上（§4.3） |
| 9 | ~~既有測試是否對 `wizard-pending` 整個 dict 比較~~ | **已查證**：沒有（修訂者 `git grep`：都只取欄位），而且本版 `_build` 不改 `wizard-pending` | — |
| 10 | 行號 | 以 `067e863` 為準；P3-9-1、G5a／b、17a、UI-G4 之後會位移 | 規格一律以「檔案:函式」定位 |
| 11 | 清單草稿很多時的畫面成本 | 未量 | 規格階段以 20、100 份實測 |
| 12 | 「到模型與版本」按鈕有沒有現成、不新增寫導覽 Store 的路由 | 未查 | 批 c 規格階段查；沒有就只寫文字 |
| 13 | HEAD 的 `auto-runs` 沒記資料名稱（§1.2 最後一列） | 讀程式推論，沒有在瀏覽器實測 | 交主代理另排；本設計只讓載入中不用它 |
| 14 | 資料管理「建立候選」中斷時會不會留下沒被索引的封存檔 | 未查 | P3-10-c 盤點時核實（§2.2） |
| 15 | 本版新做法本身 | 修訂者自己改的，**沒有經過第二輪紅隊** | 主代理再派 ≥2 視角只審 §3.3、§3.4 的載入判斷、§3.5 的獨立紀錄、§9 Q3 的提示做法 |

---

## 11. 文獻

- 本設計沒有引用任何方法文獻：草稿、建模紀錄、檔案鎖、先寫暫存檔再改名，都是一般軟體工程做法，不涉及偵測方法。
- 查 `docs/literature_crossref.md`（HEAD 版）關於「中斷續做、日誌、原子寫入、草稿」的條目：**NOT FOUND**。依 CLAUDE.md Rule 12，不引用、不補寫出處。

---

## 12. 紅隊意見處理表

視角：**技**＝技術正確與相容（audit-the-audit，判「改了再用」）；**現**＝現場落地與簡單性（判「改了再用」）。「查證」欄是本修訂者自己核對的結果（讀 HEAD 程式、`git grep`、隔離複本探針）。衝突擇一處理（Rule 7）的寫在「處理」欄。

| # | 視角／等級 | 意見（摘要） | 查證 | 處理 | 改在哪 |
|---|---|---|---|---|---|
| T1 | 技／must | 從「新增監控產線」開始的草稿接著做時，`_wiz_source` 會把資料清空（G2 V8 分支），整串回預設、建好的版本接不回；還原表缺 `_wiz_source`，與 T-WR2 矛盾 | 成立：`_wiz_source` 被 `wiz-proc` 觸發、`mode != "build"`、沒有 `preset` 時回 None；`_wiz_bind` 已建線分支回 `no_update` | 採納：`_wiz_source` 加接續分支（選項依 `settings.source`、值＝`settings.dataset`、同一次送出），載入中由 `wiz-source` 觸發也回目標值；`_wiz_bind` 兩個新產線分支都給 `settings.source`；T-WR2 拆四例、T-WR8 改用 `btn-new` 草稿 | §3.4 還原表；§6.2 T-WR2；§6.3 T-WR8 |
| T2 | 技／must | 停機門檻理由被帶回，等於冒名；違反 UI-G1 T-N3 與本設計自己的原則 | 成立：`_reset_wiz_stopgap` docstring、`test_ui_common_g1.py:156` WHY | 採納：理由不存、不還原；門檻值帶回；T-WD1 變異加「存理由」、T-WR2 斷言理由是空的 | §3.2 `settings`；§3.4；§6.2 |
| T3 | 技／should | 「存 `auto_runs` 省 7 秒」錯（平常是空的）；實測連鎖 13.6～14.45 秒；20 秒逾時沒有計時器、逾時後草稿忘記建好的版本 | 成立：`auto-runs` 只有 `_auto_golden` 寫（修訂者 `callback_map`）；修訂者重量 13.3／13.4 秒 | 採納並改做法：不存 `auto_runs`；**拿掉逾時**，改成「設定全部對上才算載入完成」＋載入中不能建模、不保存；修正 §0、§7 的說法 | §0；§3.2；§3.4；§3.10；§7 |
| T4 | 技／should | 等待期間人改了設定不會作廢，可以直接啟用舊設定建的版本 | 成立（初稿規則「全部不動」） | 採納做法二：載入中逐項比對，出現不是目標的值＝當成人改的，照舊作廢；不採做法一（整頁鎖），理由：載入不完時整頁鎖死就是死路 | §3.4；§3.10；§6.2 T-WR3 |
| T5 | 技／should | 還原分支整個 session 都有效，之後的正常操作會被改回草稿值；`wiz-created` 觸發 `_wiz_bind` 會改回名稱 | 成立 | 採納：還原分支只在「`wiz-proc` 觸發」或「載入中」生效；`wiz-name` 改由只以 `wiz-proc` 為 Input 的新 callback 寫 | §3.4；§6.2 T-WR2 |
| T6 | 技／should | 建模日誌寫草稿時算不算「別的分頁改過」沒寫清楚，兩種寫法各有問題；`resume` 沒有 `rev` | 成立 | 採納並改做法：建模紀錄獨立成小檔（不碰草稿 `rev`）；建模結果記進草稿用 `record_build`，同分頁放行、`rev`+1、`last_tab`＝本分頁；系統寫入 `last_tab="system"`；`resume` 帶 `rev`。衝突分頁按「建立模型」：**採現場視角（F10）**照常建模、不寫草稿，不採本條「在 J1 前擋下」，理由：工作不白做，而且 -c 已不靠草稿 | §3.2；§3.3；§3.5；§6.3 T-WR6、T-WR7 |
| T7 | 技／should | 用 `time.monotonic_ns()` 判斷舊請求並寫進檔案，重開機後失效，變無聲遺失 | 成立（monotonic 的起點只在同一程序內有意義） | 採納（以移除解決）：改成只在換關保存（F4），不需要舊請求判斷；同分頁並發請求的殘留寫進 §10 第 2 點 | §3.3；§10 |
| T8 | 技／should | -c 只在分頁剛好有草稿時成立；§3.3 第 4 點與 §3.5 互相矛盾 | 成立 | 採納修法 (b)：建模紀錄放 `<MODELS_DIR>/_building/` 獨立小檔，不依賴草稿；草稿只在第一次按「下一關」建立，`_build` 不建草稿 | §3.2；§3.5；§5 批 a |
| T9 | 技／should | 停機門檻已寫入、日誌還沒記版本號時中斷，收回產線會留下沒人用的設定 | 成立：`discard_new_process` 需要 `line_policy_version` 才清設定 | 採納兩者合用：J3a 先記「正要寫」；中斷時只有「正要寫」就從 `policy.read` 找本線設定；T-BJ5 加這個情境 | §3.2；§3.5；§6.1 T-BJ5 |
| T10 | 技／should | 「同值不作廢」讓判斷規則存檔後卡片不更新、啟用區卻重算，兩處講不同的話 | 成立：`_build_scorecard` 依當下設定、`_wizard_activation` 有 `policy-refresh` Input | 採納做法二的變形：一般建模維持 HEAD（任何寫入都作廢）；只有接回的版本放寬「同指紋不作廢」；`_invalidate_legacy` 直接以 `policy-refresh` 為 Input，一律作廢。不採做法一（卡片也掛 `policy-refresh` 重畫），理由：多一個寫 `build-result` 的 callback，改動較大 | §3.4；§6.3 T-WR9 |
| T11 | 技／should | 至少 4 條既有測試會紅；要跑的測試清單漏檔 | 成立（逐條核對位置與寫法） | 採納：本版以設計避開 4 條（不加 `session`、`_wiz_bind` 輸出不變、新參數放最後）；表列對照；要跑的清單補齊（含 17a 的 AST 測試） | §5；§6 末表 |
| T12 | 技／should | 每個入口自己記得帶 `session` 太脆弱 | 成立 | 採納較簡單的做法：`wiz-proc` 當保存的 Input，任何 `wiz-proc` 寫入＝新的一次；不加 `session` | §3.3 規則 1 |
| T13 | 技／should | 指定的存檔函式在 Windows 寫 CRLF，與要求的 LF 相反 | 成立：修訂者探針實測 CRLF | 採納 (a)：資料檔不要求 LF，T-WD1 只驗 UTF-8 與沒有絕對路徑；不改共用函式（Rule 3） | §3.2；§6 |
| T14 | 技／should | T-WR7、T-WR2 後半、T-WR4 的輸出個數與既有測試重複 | 成立 | 採納：T-WR7 改成修改既有 T-U5；T-WR2 只測新分支；T-WR4 拿掉輸出個數；重複檢查段列出對應的既有測試 | §6 |
| T15 | 技／should | 每打一字就存、每次都查一次系統資料，成本只在小資料夾量過 | 成立：`wiz-name`、`wiz-sg-reason`、`window` 沒有 debounce（修訂者實測；`wiz-sg-value` 有） | 採納 (a)：只在換關、離開精靈時保存；成本量測保留在 §10 第 4 點（含大型事件檔） | §3.3；§10 |
| T16 | 技／should | 沒揭露審查者「這也是 batch-AVM 精靈本身」；把批次精靈歸 GAP-E 不精確 | 成立：已核對 `review_extract.json`。補充：GAP-E 的補救句確實寫「在 R2.2.4 的驗收加一條批次專屬情境」，但內容是端到端路徑，不是續做 | 採納：§1.1 引用原句；§2.2 改寫；§9 Q2 重寫成「綁哪個精靈」並建議登記限期（不掛 GAP-E）；P3-10-a 寫明綁定 | §1.1；§2.2；§4.3；§9 Q2 |
| T17 | 技／should | 建好未啟用的草稿永不結束；自動接著做會把舊的帶進來，並讓第二位工程師改別人的草稿，與 -d 相反 | 成立 | 採納：自動結束加「已不是待啟用」「這條線有更新的版本」；Q3 建議改成「問一次」（不自動接），寫明與 -d 的關係 | §3.6；§9 Q3；§6.3 T-WD7 |
| T18 | 技／should | 與 GAP-R2.1.1 的銜接（`auto_runs` 那句）沒有根據；指紋不含限定產品 | 成立：GAP-R2.1.1 §3.2.4 用新的 dict 選段規格帶 `product` | 採納：刪掉 `auto_runs` 那句；`settings.golden_spec` 存原值、指紋自然含 `product`；寫三個協調點（含「R2.1.1 若不放進規格就另加」） | §3.2；§4.3；§6.2 T-WD3 |
| T19 | 技／nit | `_enter_wizard` 新 Input 的位置會讓位置呼叫的測試壞；dict 觸發者會被當 `build-cta` | 成立；補充：若當時沒有任何 `build-cta` 被點過，會先回 `no_update`（無聲不動），點過才會 `KeyError`——兩者都不對 | 採納：放最後、預設 None；依 `type` 分派；重新掛載不算點擊 | §3.4 入口表 |
| T20 | 技／nit | 接回的卡片可能少「效能未驗證」、設定差異與 pattern id | 成立：`_build` 成功出口的 `own_notice`、`_policy_diff_notes`、`wizard-build-head` | 採納：`_built_card` 自己算這三樣；T-WR8 加自家資料一例 | §5 批 c；§6.3 T-WR8 |
| T21 | 技／nit | 原文「多步存檔具原子性」沒限定精靈；資料管理路徑沒說明 | 成立 | 採納：§2.2 寫明 -c 只涵蓋精靈；資料管理路徑 NOT VERIFIED，由 P3-10-c 核實 | §2.2；§10 第 14 點 |
| T22 | 技／nit | 沒有「牽動的既有選擇」一節，改動檔沒列 `user_choices.md` | 成立 | 採納：新增 §3.11；批 b 改動檔列 `decisions_log.md`、`user_choices.md` | §3.11；§5 批 b |
| T23 | 技／nit | `_interrupted/` 的檔會無聲累積 | 成立：`_model_file_lines` 只看最上層 | 採納：`storage.verify` 加一行提醒（只加輸出） | §3.5；§5 批 a；§6.1 T-BJ4 |
| T24 | 技／nit | 鎖檔名稱與 `file_lock` 的命名不一致；`before_save` 失敗時怎麼辦沒寫 | 成立：`file_lock(path)` 鎖 `path + ".lock"` | 採納：鎖檔一律寫成「路徑＋.lock」；`before_save`（寫不了紀錄）失敗＝中止建模、走 G3 出口；J1 寫不了也中止；T-BJ2、T-BJ8 各一例 | §3.2；§3.5；§6.1 |
| F1 | 現／must | 草稿幾乎不會結束；自動接著做會帶回做完的、很舊的、被取代的草稿，一按啟用就換掉別人的現役版本 | 成立（初稿核對表還允許接回現役版本） | 採納大部分：自動結束加三條（含已是現役、已不是待啟用、有更新的版本）；**不自動接著做**（Q3 建議「問一次」），所以不需要「N 天內才自動接」；日期一律顯示；Q3 寫出三種情況的代價。**不採**「在精靈裡啟用的當下就結束草稿」：改成之後任何人看到它之前都先檢查，效果相同、不必改啟用的 callback（Rule 3） | §3.4 核對表；§3.6；§3.7；§9 Q3；§6.3 T-WD7 |
| F2 | 現／should | §0 把建模途中被關說得太嚴重 | 成立：驗收要數秒、寫檔到寫登錄只有毫秒 | 採納：§0 拆成「比較常見（空殼產線，可移除）」與「很少見（死路）」；Q1 的代價照改 | §0；§9 Q1 |
| F3 | 現／should | 6 題裡 4 題不是真的要決定；Q6 (b) 和既有裁決衝突 | 部分成立 | 採納：Q4、Q5、Q6 併成「已照既有裁決定好」一段並寫依據；**Q2 保留**，理由：審查者原句（T16）讓 R2.2.4 綁哪個精靈真的沒定，而且不做就要登記限期、上線時要使用者簽，必須由使用者決定 | §9 |
| F4 | 現／should | 自動保存掛 13 個輸入太重，只在換關、建模、離開時存就夠 | 成立 | 採納：只在「下一關」「上一關」、離開精靈時保存；建模的結果由 `_build` 記；畫面寫明「還沒按下一關的改動不會留下」。補充發現：不能用 `wstep` 當觸發（`_invalidate_legacy` 每次都寫它），要用兩顆按鈕 | §3.3；§3.7 |
| F5 | 現／should | 「要重新勾」的提示對示範資料是錯的；自家資料要往回兩關 | 成立：確認框只在自家資料出現 | 採納：只在自家資料、沒有接回版本時顯示，附「回第②關勾選」（只寫 `wstep`） | §3.4；§3.7；§6.2 T-WR4 |
| F6 | 現／should | 「繼續上次的基準設定」與「接著做」兩顆按鈕意思像、做法不同 | 成立 | 部分採納：保留舊按鈕（Rule 3：不動它與 T-U3），清單上「這個分頁正在做」那一列**不放**「接著做」，改寫「按上方『繼續上次的基準設定』回到精靈」；清單說明寫清楚「接著做」會重新載入、要重填哪些。不採「拿掉舊按鈕併進清單」：沒有草稿的分頁（還沒按下一關、升級當下開著的）會失去回去的路 | §3.7 |
| F7 | 現／should | 新增產線的草稿只能從清單接，按「新增」會重做一次、可能多一條同名產線 | 成立 | 採納：按「新增監控產線」時上方列出沒做完的新增產線（最多 3 份）；G2 V8 不改 | §3.4；§3.7；§6.2 T-WR4 |
| F8 | 現／should | 最容易卡住的 -c 排在最後、還依賴最大的 -b | 成立 | 採納：重排成批 a（建模紀錄＋啟動時收拾，不依賴草稿）、批 b、批 c；Q1 加「批 1 提前」並寫推估時程（NOT VERIFIED） | §5；§9 Q1 |
| F9 | 現／should | 逾時文字會讓人重建出內容相同的新版本 | 成立 | 採納（隨 T3 拿掉逾時）：載入中被改而作廢時，卡片加「上次建好的 v{N} 仍在『模型與版本』…不必重建」；按鈕視有無現成路由（§10 第 12 點） | §3.7 |
| F10 | 現／should | 衝突的分頁照樣能建模，兩邊都停住、清單對不起來 | 成立 | 採納：照常建模、版本存成待啟用、不寫草稿、卡片說明（與 T6 的「擋下」衝突，擇此，理由見 T6） | §3.3；§3.7；§6.3 T-WR6 |
| F11 | 現／should | 新分頁頁首常是空的，提示會變「現在的使用者是（空白）」、清單蓋掉原本的人名 | 成立：UI-Q1 只記在分頁 | 採納：頁首沒填時提示「會記成未具名」；清單同時列建立人與最後修改人；不沿用上一個人的名字 | §3.7；§6.2 T-WR5 |
| F12 | 現／should | 放棄草稿一律紅框＋必填姓名，比建模還麻煩，讓清單更沒人清 | 成立：HEAD 建模允許「未具名」 | 採納：只有會收回產線時才用紅框；其他用一般兩步、記頁首姓名或「未具名」 | §3.6；§3.7；§6.2 T-WR5 |
| F13 | 現／nit | 中斷處理只要在服務啟動時跑 | 成立 | 採納：只在啟動時跑；鎖保留（部署指南 L45 雖寫不要同時開兩份，但沒有強制；成本只有幾行），§3.5 寫理由 | §3.5 |
| F14 | 現／nit | 用語：verify、保存狀態太長、直接顯示檔名、多段寫成頭尾 | 成立 | 採納 (a)～(d)；HEAD 既有的 `_artifact_exists` 訊息不在本設計改，交 G5a | §3.7 |
| F15 | 現／nit | T-WR2 後半與既有測試重複 | 成立（同 T14） | 採納 | §6 |

---

## 13. 我漏的／我審錯的（對帳）

**初稿審錯的（紅隊指出、修訂者查證成立）**

1. 還原表漏了 `_wiz_source`，而最常見的「新增監控產線」路徑正好會被它清空資料——等於 -a 在主要情境不通過；T-WR2 寫了它、表卻沒有，前後矛盾（T1）。
2. 把停機門檻的理由帶回，違反自己寫的「不冒名」和 UI-G1 已用測試鎖住的規則（T2）。
3. 說「存 `auto_runs` 可省 7 秒、幾秒內接回」：`auto-runs` 平常是空的；實測連鎖要 13 秒以上；20 秒逾時沒有計時器，逾時還會讓草稿忘記建好的版本（T3）。
4. 等待期間放過所有寫入，人改了設定也不作廢（T4）；還原分支整段都有效（T5）。
5. 「同值不作廢」套到所有建模，造成第④關卡片與啟用區講不同的話（T10）；也不必要地改了一般建模的行為（Rule 3）。
6. 把 `time.monotonic_ns()` 寫進檔案跨重開機比較（T7）。
7. 建模日誌寫在草稿裡，讓 -c 依賴草稿；§3.3 與 §3.5 對「什麼時候建草稿」互相矛盾；日誌寫入算不算「別的分頁改過」沒寫（T6、T8）。
8. 停機門檻寫入後、日誌記下版本前的空檔會留下沒人用的設定（T9）。
9. 寫「批 b 不用改既有測試」——照初稿做至少 4 條會紅；要跑的清單漏檔（T11、T12）。
10. 要求 LF，但指定的存檔函式在 Windows 寫 CRLF（T13）。
11. 三處新測試與既有測試重複，違反使用者 10/14 指示（T14、F15）。
12. 每打一字就保存，成本只在小資料夾量過（T15、F4）。
13. 沒揭露審查者「這也是 batch-AVM 精靈本身」，把批次精靈歸到 GAP-E（T16）。
14. 自動結束條件太窄；建議「從產線進來自動接著做」，會帶回做完、很舊、被取代、別人的草稿，也和 -d 方向相反（T17、F1）。
15. 與 GAP-R2.1.1 的銜接寫了沒有根據的 `auto_runs` 說法，指紋也沒考慮限定產品（T18）。
16. `_enter_wizard` 加 Input 的兩個陷阱（T19）；`_built_card` 的規格漏了「效能未驗證」等三樣（T20）。
17. 原子性只看精靈、沒說明資料管理路徑（T21）；沒有「牽動的既有選擇」（T22）；`_interrupted/` 會無聲累積（T23）；鎖檔名寫錯、`before_save` 失敗行為沒寫（T24）。
18. §0 把建模途中被關說得太嚴重（F2）；6 題裡有 4 題其實已有答案（F3）。
19. 「要重新勾」對示範資料是錯的（F5）；兩顆意思像的按鈕（F6）；新增產線的草稿只能從清單找（F7）；最要緊的 -c 排最後（F8）；逾時文字會誘導重建（F9）；衝突分頁建模的行為沒寫（F10）；頁首空白時的姓名（F11）；放棄太麻煩（F12）；中斷處理呼叫點太多（F13）；用語（F14）。

**修訂時自己新發現的（兩位紅隊都沒提）**

1. **不能用 `wstep` 當保存的觸發**：`_invalidate_legacy` 每次被觸發都寫 `wstep`（`callback_map` 實測），掛 `wstep` 等於還是每打一字存一次；改用「下一關」「上一關」兩顆按鈕＋離開精靈，關卡用 `wb.legacy_next` 推算（§3.3）。
2. **載入中按「建立模型」會用一半舊、一半新的設定建模**：初稿與兩位紅隊都沒提；本版在 `_build` 加「載入中拒建」（§3.4；T-WR3）。
3. **HEAD 既有小問題**：`auto-runs` 沒記資料名稱，換資料後第②關的綠框與預告可能用上一份資料的段（讀程式推論，NOT VERIFIED；只影響顯示，不影響建模）。不在本項範圍，建議主代理另排（17a 或 UI-W）；本設計只讓載入中不用它（§1.2、§10 第 13 點）。
4. 初稿 §10 第 9 點（`wizard-pending` 有沒有被整個比對）已查證：沒有（§10）。
5. `wiz-sg-value` 其實有 `debounce=True`，初稿「輸入框每打一字都會觸發」對它不成立（對 `wiz-name`、`wiz-sg-reason`、`window` 成立）。
6. 動態按鈕（提示裡的〔接著做〕、〔回第②關勾選〕）要用 pattern id：`app` 沒有開 `suppress_callback_exceptions`（§3.4）。
7. 部署指南 L45 已寫「不要同時啟動兩份」，是保留建模紀錄鎖的背景（§3.5）。

**對紅隊意見的對帳（audit-the-audit）**

- 紅隊的事實主張逐條查證都成立（§12「查證」欄）；連鎖時間由修訂者在自己的隔離複本重量，與紅隊數字同級（13.3／13.4 秒 vs 13.6／14.45 秒）。
- T19 的「會 KeyError」只在當時有 `build-cta` 被點過才發生，否則是無聲不動——結論（要改）不變，已在 §12 補註。
- T16 說「GAP-E 是端到端、不是續做」成立，但 GAP-E 的補救句確實掛在 R2.2.4 的驗收上；兩邊都對一半，§2.2、§9 Q2 照實寫兩種讀法。
- 兩位紅隊衝突的地方：衝突分頁按「建立模型」要「擋下」（T6）還是「照建、不寫草稿」（F10）——擇後者；等待期間要「整頁鎖」還是「逐項比對」（T4 兩個做法）——擇後者；Q2 要「併掉」（F3）還是「揭露後讓使用者決定」（T16）——擇後者。理由都寫在 §12。
