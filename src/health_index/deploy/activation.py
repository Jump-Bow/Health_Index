"""啟用關卡與誤報判準的唯一真相（2026-10 第三步 P0-5／D2；設計 step3 §3.3–§3.4）。

只吃驗收紀錄 dict（registry 的 ``acceptance``），不 import 任何偵測器或 sklearn：``acceptance.py``、``assets``、
``frontend`` 都從這裡取，不各算一套。驗收紀錄裡的 ``fpr_ok``／``passed``／verdict 是**建模當下**依當時設定由
``activation_blockers`` 推導的紀錄；畫面與關卡一律**即時**用啟用當下的設定（``criteria``）重新呼叫。

使用者裁決（2026-10-06）：
- 誤報計法預設「持續告警」（``alarm_count=2``），可改「單次」（1）；兩種計數都存在紀錄裡，切換不必重算。
- 驗收最少時段數預設 0（不設下限）；設了而不足者標「誤報未驗證」。
- 一律顯示 95% 上限（Clopper–Pearson 單側；假設各時段獨立，連續製程前後相依時偏樂觀）。
- 誤報關卡採 (c)：只有「95% 下限 > 5%」（有證據顯示超標）才算 ``fpr_high_*``；其餘放行、醒目顯示上限。
  3a 只用這個規則算 blockers 與驗收紀錄；3c 起由 ``assets.AssetStore.activate_model`` 依它擋啟用。
- 每個原因標 ``data_limited``（設計 §3.4）：沒有段外對照資料時量不到、段外資料本身切不出可判定的時段、段外樣本少
  （< 59 段）而超標、沒有已知偏移（沒有標準答案的資料；有標準答案時是選段問題，P1-M4b 收尾）。全部原因都是資料限制時，啟用區加 ``DATA_LIMITED_NOTE`` 這句結語。
- P1-M4b（Q-M1 (b)）：沒有標準答案的資料（``truth_none``）的「偵測力未驗證」標 ``waivable``——勾確認並填姓名、理由後
  可以啟用為現役（效能未驗證）（``assets.AssetStore.activate_model``），其餘原因一律照擋（``hard_blockers``）。

確定性、無 LLM（Rule 5）。不改任何偵測數學。
"""
from __future__ import annotations

from typing import Any

TARGET_FPR = 0.05  # 目標誤報率：程式常數，不開成設定（使用者沒有要求；Rule 2）
FPR_GATE_RULE = "lower"  # "lower"＝(c) 95% 下限 > 目標才算超標（使用者裁決 Q1）；"point"＝(a) 點估計 > 目標
CONFIDENT_WINDOWS = 59  # 0 次誤報要證明 ≤ 5% 至少要 59 段（U(0,59)=4.95%）；少於這個數就是「樣本少」
GROUP_LABEL = {"outside": "基準段外的已確認正常資料", "inside": "基準段後半"}
# 3e（設計 step3e §2.2）：(c) 關卡下，n 段全部誤報時能被擋下的最小 n。1/1 的 95% 下限剛好等於 5%（擋不下），
# 2/2 是 22.4%。舊精靈「整段建模 vs 前後各半」的切換門檻與驗收主要群組共用這個數（同一個判斷，不各算一套）。
MIN_BLOCKABLE_WINDOWS = 2
DATA_LIMITED_NOTE = "這是驗收規則對這份資料的誠實結果，不是操作錯誤；換選段不一定能通過。"
# P1-M4 收尾：沒有標準答案的資料（自家資料，fit_plan 的 no_truth）只因「偵測力未驗證」不能啟用時，換哪一段都一樣；
# 與第④關自家資料醒目框同一個說法（不寫「不一定能通過」，免得使用者一再重選段）。
NO_TRUTH_NOTE = "換選段也不會改變：這份資料沒有標準答案，哪一段都沒有已知偏移的時段可以驗證抓不抓得到偏移。"
# P1-M4b（監控設計批次 4b，使用者裁決 Q-M1 (b)）：沒有標準答案的資料（truth=none）只豁免「偵測力未驗證」這一條，
# 啟用要勾確認並填姓名、理由；這樣啟用的模型在首頁、產線頁、每件待辦都標「效能未驗證」（與資料管理套用的
# 「離線回播・效能未驗證」同一個詞）。
PERFORMANCE_UNVERIFIED = "效能未驗證"
UNVERIFIED_MODE = "performance_unverified"  # 登錄紀錄的 activation_mode；沒有這個欄位＝一般啟用
UNVERIFIED_ACK_TEXT = "我了解這個模型抓偏移的能力沒有驗證過"
# P1-M4b 收尾（主代理裁定）：畫面一律不用「試用」（會讓人以為有期限或範圍受限）；這是正式設為現役，只是標示不同。
# 各處的標示片段都從這裡取，不在畫面程式手寫（前一輪曾一處用「・」、一處用「 · 」）。
UNVERIFIED_TAG = f" · {PERFORMANCE_UNVERIFIED}"  # 接在版本號後面：「v1 · 效能未驗證」「現役 · 效能未驗證」
ACTIVATE_UNVERIFIED = f"啟用為現役（{PERFORMANCE_UNVERIFIED}）"  # 按鈕、啟用結果
CAN_ACTIVATE_UNVERIFIED = f"可啟用（{PERFORMANCE_UNVERIFIED}）"  # 待啟用提示、驗收摘要
WAIVE_ONLY_NOTE = f"勾選「{UNVERIFIED_ACK_TEXT}」只能豁免「偵測力未驗證」這一條，其他原因仍要先解決。"
EVIDENCE_FLAG = "performance_unverified"  # 待辦證據的旗標鍵：這筆證據來自效能未驗證的模型
EVIDENCE_UNVERIFIED = f"含{PERFORMANCE_UNVERIFIED}模型的證據"  # 開案時不是、之後併入效能未驗證模型證據的待辦
WAIVABLE_FOR_NO_TRUTH = ("drift_unmeasured",)  # 只有這一條可以豁免（其他關卡照擋）


def fpr_upper95(k: int, n: int) -> float | None:
    """單側 95% Clopper–Pearson 上限；n=0 回 None（無法估計，不是 0%）。

    假設各時段獨立；連續製程前後相依、持續告警時段彼此相關時，真實不確定性更大，此上限偏樂觀。
    """
    if n <= 0:
        return None
    if k >= n:
        return 1.0
    from scipy.stats import beta  # scipy 已是專案依賴；延遲載入讓本模組保持輕量
    return float(beta.ppf(0.95, k + 1, n - k))


def fpr_lower95(k: int, n: int) -> float | None:
    """單側 95% Clopper–Pearson 下限；n=0 回 None，k=0 回 0。"""
    if n <= 0:
        return None
    if k <= 0:
        return 0.0
    from scipy.stats import beta
    return float(beta.ppf(0.05, k, n - k + 1))


def criteria_from_values(values: dict) -> dict:
    """判斷規則的值（``policy.read`` 的 value 或 ``policy.snapshot`` 的 values）→ 啟用關卡用的 criteria。"""
    def raw(key, default):
        item = values.get(key, default)
        return item.get("value", default) if isinstance(item, dict) else item
    return {"min_windows": int(raw("acceptance_min_windows", 0)), "alarm_count": int(raw("acceptance_alarm_count", 2))}


def basis_label(alarm_count: int) -> str:
    return "單次超標" if int(alarm_count) == 1 else "持續告警"


def fpr_view(group: dict | None, alarm_count: int) -> dict:
    """依計法取一個群組的分子、分母、比率與上下限（畫面與關卡共用；比率不存，即時算）。"""
    if not group or group.get("source") == "unavailable" or group.get("scored") is None:
        return {"available": False, "alarms": None, "denom": 0, "rate": None, "upper95": None, "lower95": None,
                "basis": basis_label(alarm_count), "small": True}
    if int(alarm_count) == 1:
        alarms, denom = int(group["single"]), int(group["scored"])
    else:
        alarms, denom = int(group["persistent"]), int(group["eligible"])
    return {"available": True, "alarms": alarms, "denom": denom, "rate": alarms / denom if denom else None,
            "upper95": fpr_upper95(alarms, denom), "lower95": fpr_lower95(alarms, denom),
            "basis": basis_label(alarm_count), "small": denom < CONFIDENT_WINDOWS}


def fpr_exceeds(view: dict) -> bool:
    """依 ``FPR_GATE_RULE`` 判斷是否超標；0 時段（未量測）一律不算超標（另由 fpr_unmeasured 處理）。"""
    if not view.get("denom"):
        return False
    if FPR_GATE_RULE == "lower":  # 1/1 的下限是浮點的 0.05：明訂「等於不算超標」，不靠浮點運氣（3e）
        return float(view["lower95"]) - TARGET_FPR > 1e-9
    return float(view["rate"]) > TARGET_FPR


def choose_primary(mode: str, out_dec: int | None, in_dec: int | None, out_available: bool) -> str:
    """驗收的主要群組（3e，設計 step3e §2.2；``acceptance.plan_fit`` 的切換門檻用同一個 ``MIN_BLOCKABLE_WINDOWS``）。

    整段建模：一定是段外（沒有段內）。前後各半：段外自己就能顯示超標（可判定 ≥ MIN_BLOCKABLE_WINDOWS 段）就用段外
    （較不樂觀）；否則用可判定段數較多的一組，同數且 > 0 時用段外。out_dec／in_dec 是評分後的可判定時段數（模型的 k）。
    取代 3a 的「段外有任何時段就用段外」（Rule 7：段外只有 0–1 段時，那條規則讓段內量到的證據失效）。
    """
    if mode == "full":
        return "outside"
    if not out_available:
        return "inside"
    o, i = int(out_dec or 0), int(in_dec or 0)
    if o >= MIN_BLOCKABLE_WINDOWS:
        return "outside"
    return "outside" if o > 0 and o >= i else "inside"


def fit_mode(acc: dict) -> str:
    """驗收紀錄的建模方式：``"full"``（整段建模、段外驗收）或 ``"half"``（前後各半）。3e 以前的紀錄沒有
    ``fit_plan``，一律視為前後各半（當時只有這一種做法）。"""
    return ((acc or {}).get("fit_plan") or {}).get("mode") or "half"


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.0%}"


def _blocker(code: str, reason: str, remedy: str, data_limited: bool = False, waivable: bool = False) -> dict:
    return {"code": code, "reason": reason, "remedy": remedy, "data_limited": bool(data_limited),
            "waivable": bool(waivable)}


def truth_none(acc: Any) -> bool:
    """驗收紀錄是否來自**沒有標準答案**的資料（truth=none：adapter 的 ``drift_mask`` 為 None，例如自家資料、
    真實非化工資料集）。P1-M4b：只有這種資料的「偵測力未驗證」可以豁免（使用者裁決 Q-M1 (b)）。

    由 schema 2 驗收紀錄的兩個欄位推得（新舊紀錄都適用，不另存旗標）：沒有真值時 ``_acceptance_from_frame_v2``
    不切段外（``groups.outside.source == "unavailable"``）、也沒有偏移群組（``drift`` 為 None）。兩者都要成立——
    有標準答案的資料一定有偏移統計（偏移列為 0 也有，``scored`` 為 0），段外也是「已確認正常」資料；任何一個跡象
    顯示有標準答案就不算（不豁免）。舊格式（schema 1）一律 False。
    """
    if not isinstance(acc, dict) or acc.get("schema") != 2:
        return False
    outside = (acc.get("groups") or {}).get("outside") or {}
    return acc.get("drift") is None and acc.get("drift_recall") is None and outside.get("source") == "unavailable"


def is_unverified(model: Any) -> bool:
    """模型紀錄是「啟用為現役（效能未驗證）」（``activation_mode``；P1-M4b）。"""
    return isinstance(model, dict) and model.get("activation_mode") == UNVERIFIED_MODE


def hard_blockers(blockers: list[dict]) -> list[dict]:
    """真的擋住啟用的原因（不含可豁免的；P1-M4b）。"""
    return [b for b in blockers if not b.get("waivable")]


def waived_blockers(blockers: list[dict]) -> list[dict]:
    """勾確認後可以豁免的原因（目前只有沒有標準答案資料的「偵測力未驗證」；P1-M4b）。"""
    return [b for b in blockers if b.get("waivable")]


def holdout_exclusion(acc: dict) -> dict | None:
    """基準段後半有列因已知偏移／其他產品被排除出驗收時，回傳真正原因與補救；沒有排除（或舊紀錄）回 None。

    段內 0 時段常見的真正原因是「所選基準段混到已知偏移或其他產品」，不是段太短；此時「選更長的段」無法解決，
    選進來的這些列仍會被排除。啟用關卡與驗收卡共用這段文字，不各寫一套（3c 起存檔不再是關卡）。
    """
    sc = acc.get("selection_contamination") or {}
    hold = sc.get("holdout_rows")
    drift, other = int(sc.get("holdout_drift_excluded") or 0), int(sc.get("holdout_other_excluded") or 0)
    if hold is None or drift + other == 0:
        return None
    w = int(acc.get("window") or 0)
    rows = int(((acc.get("groups") or {}).get("inside") or {}).get("rows") or 0)
    if drift and other:
        kind = f"已知偏移或其他產品（已知偏移 {drift} 筆、其他產品 {other} 筆）"
    else:
        kind = "已知偏移" if drift else "其他產品"
    head = (f"基準段後半 {hold} 筆中有 {drift + other} 筆是{kind}，已從驗收排除，剩 {rows} 筆"
            + (f"，不足一段（每段 {w} 筆）" if rows < w else "，切不出可判定的時段"))
    remedy = "請對照操作紀錄，改選不含已知偏移、同一產品的正常期間"
    if int(hold) < w:
        remedy += f"，長度至少 {2 * w} 筆（每段 {w} 筆），後半才切得出 1 段"
    return {"head": head, "remedy": remedy + "；只把段選長不一定能解決（選進來的偏移或其他產品仍會被排除）。"}


def selection_contamination_text(acc: dict) -> str | None:
    """所選基準段混到已知偏移或其他產品時的補救（不分前後半）；沒混到或舊紀錄回 None。

    混到時段外的大量誤報多半是「拿偏移或其他產品當正常訓練」造成的，是選段問題，不算資料限制（3c 實作時於
    tep [1400,1700) 實測：段外 15 段中 13 段持續告警）。
    """
    sc = acc.get("selection_contamination") or {}
    drift, other = int(sc.get("drift_rows") or 0), int(sc.get("other_product_rows") or 0)
    if drift + other == 0:
        return None
    parts = ([f"已知偏移 {drift} 列"] if drift else []) + ([f"其他產品 {other} 列"] if other else [])
    return f"所選基準段含{'、'.join(parts)}；請對照操作紀錄，改選不含已知偏移、同一產品的正常期間。"


def _unmeasured_text(acc: dict, primary: str, view: dict) -> str:
    w = int(acc.get("window") or 0)
    groups = acc.get("groups") or {}
    if primary == "outside" and fit_mode(acc) == "full":  # 3e：整段建模沒有段內，段外是唯一的誤報證據
        out = groups.get("outside") or {}
        bad = int(out.get("unavailable") or 0)
        return (f"沒有可驗收的正常時段：整段建模時誤報只在基準段外量；基準段外的已確認正常資料共 {out.get('windows', 0)} 段，"
                f"其中沒有可判定{view['basis']}的時段" + (f"（{bad} 段無法評分）" if bad else "")
                + f"（每段 {w} 筆；跨換線、停機或其他產品的時段不評分）。")
    if primary == "outside":
        out = groups.get("outside") or {}
        return (f"沒有可驗收的正常時段：基準段外的已確認正常資料共 {out.get('windows', 0)} 段，"
                f"其中沒有可判定{view['basis']}的時段（每段 {w} 筆；跨換線、停機或其他產品的時段不評分）。")
    inside = groups.get("inside") or {}
    rows, windows = int(inside.get("rows") or 0), int(inside.get("windows") or 0)
    excluded = holdout_exclusion(acc)
    if excluded:
        head = excluded["head"]
    elif windows == 0 and rows < w:
        head = f"基準段後半只有 {rows} 筆，不足一段（每段 {w} 筆）"
    else:
        head = f"基準段後半只切得出 {windows} 段（每段 {w} 筆），沒有可判定{view['basis']}的時段"
    tail = ("，而且這份資料沒有基準段外的已確認正常資料。"
            if (groups.get("outside") or {}).get("source") == "unavailable" else "，基準段外也沒有可驗收的時段。")
    return "沒有可驗收的正常時段：" + head + tail


def _high_text(acc: dict, name: str, view: dict) -> str:
    group = (acc.get("groups") or {}).get(name) or {}
    text = (f"{GROUP_LABEL[name]} {view['denom']} 段中有 {view['alarms']} 段{view['basis']}（{_pct(view['rate'])}）")
    if view["basis"] == "持續告警" and group.get("events") is not None:
        text += f"，共 {group['events']} 次誤報事件"
    text += f"；95% 下限 {_pct(view['lower95'])} 已超過 5%（有證據顯示超標）"
    if view["small"]:
        text += f"。樣本少，真實誤報率可能在 {_pct(view['lower95'])}～{_pct(view['upper95'])} 之間"
    return text + "。"


def activation_blockers(acc: dict | None, criteria: dict) -> list[dict]:
    """依 D2 回傳不能啟用的原因（空＝可以啟用）。

    Args:
        acc: 驗收紀錄 dict（schema 2）；None 或舊格式 → ``legacy_acceptance``。
        criteria: 啟用當下的 ``{min_windows, alarm_count}``（``criteria_from_values``）。

    Returns:
        [{code, reason, remedy, data_limited}]，只從 groups／drift／y_fpr_ok 推導。
    """
    if not acc or acc.get("schema") != 2:
        return [_blocker("legacy_acceptance", "這個版本的驗收是舊格式，沒有量基準段外的正常資料。", "請重新建模。")]
    alarm_count = int(criteria.get("alarm_count", 2))
    min_windows = int(criteria.get("min_windows", 0))
    groups = acc.get("groups") or {}
    w = int(acc.get("window") or 0)
    primary = acc.get("primary_group") or "inside"
    out: list[dict] = []
    pview = fpr_view(groups.get(primary), alarm_count)
    if not pview["denom"]:
        excluded = holdout_exclusion(acc) if primary == "inside" else None
        out_group = groups.get("outside") or {}
        if primary == "outside" and fit_mode(acc) == "full":  # 3e：補救只寫做得到的事（設計 step3e §4.3）
            scored = int(out_group.get("scored") or 0)
            if scored and alarm_count != 1:
                remedy = (f"改用單次計法可以量到 {scored} 段（「判斷規則設定」，需填理由）；"
                          "或提供更多已確認正常的資料。")
            else:
                remedy = "請檢查這些時段的資料品質；這是資料本身的限制，換選段不一定有用。"
        elif primary == "outside":  # 段外資料本身切不出可判定的時段：與基準段長度無關（3a 驗證者）
            remedy = ("段外的已確認正常資料由這份資料決定，與基準段長度無關（跨換線、停機或其他產品的時段不評分）；"
                      "請提供更多已確認正常、同一產品且連續的資料。")
        elif excluded:
            remedy = excluded["remedy"]
        else:
            remedy = (f"請選更長的正常基準段：至少 {2 * w} 筆（每段 {w} 筆），後半才切得出 1 段；"
                      f"要量得出持續告警，至少 {4 * w} 筆。")
        # 混到偏移／其他產品是選段問題；其餘（段外不足、沒有段外對照資料）是資料限制（設計 §3.4）
        out.append(_blocker("fpr_unmeasured", _unmeasured_text(acc, primary, pview), remedy,
                            data_limited=not excluded and not selection_contamination_text(acc)))
    for name, code, remedy in (
            ("outside", "fpr_high_outside",
             "基準段可能沒涵蓋這些正常操作狀態；請對照操作紀錄，改選涵蓋更多正常操作狀態的期間。"),
            ("inside", "fpr_high_inside", "基準段前後半不一致：請改選前後狀態一致的正常期間（對照操作紀錄），"
                                           "或選長一點、確定正常的期間。")):  # TF-2 (b)
        view = fpr_view(groups.get(name), alarm_count)
        if fpr_exceeds(view):
            mixed = selection_contamination_text(acc)
            if mixed:  # 選段混到偏移／其他產品：先講這個（選段問題，不算資料限制）
                out.append(_blocker(code, _high_text(acc, name, view), mixed))
                continue
            small_outside = name == "outside" and view["small"]
            if small_outside:  # 段外樣本少（< 59 段）：改選段不一定能增加段外時段（設計 §3.4 資料限制）
                remedy += f"段外只有 {view['denom']} 段可驗收；段外時段數由資料決定，換選段不一定會增加。"
            out.append(_blocker(code, _high_text(acc, name, view), remedy, data_limited=small_outside))
    if min_windows > 0 and pview["denom"] and pview["denom"] < min_windows:
        # 0 時段已由 fpr_unmeasured 說明，不重複列同一件事
        out.append(_blocker(
            "fpr_unverified",
            f"依目前設定，至少要 {min_windows} 段可判定的時段；這次只有 {pview['denom']} 段（誤報未驗證）。",
            "提供更多已確認正常的資料，或由有權限的人在「判斷規則設定」調整最少時段數（需填理由，會留紀錄）。"))
    drift = acc.get("drift") or {}
    if acc.get("drift_recall") is None:
        # P1-M4b（Q-M1 (b)）：沒有標準答案的資料只有這一條可以豁免（勾確認＋姓名＋理由，標「效能未驗證」）；
        # 有標準答案時「偵測力未驗證」是選段沒涵蓋可評分的已知偏移，照擋。
        if truth_none(acc):
            out.append(_blocker("drift_unmeasured", "這份資料沒有已知偏移的時段，無法驗證抓不抓得到偏移（偵測力未驗證）。",
                                "這是這份資料本身的限制，不是操作錯誤。", data_limited=True,
                                waivable="drift_unmeasured" in WAIVABLE_FOR_NO_TRUTH))
        else:  # P1-M4b 收尾 (7)：有標準答案＝已知偏移被選進基準段或落在不評分的時段，改選段就能量到（選段問題）
            out.append(_blocker(
                "drift_unmeasured", "所選基準段之外沒有可評分的已知偏移時段（已知偏移可能被選進基準段，或落在跨換線、"
                                    "停機等不評分的時段），無法驗證抓不抓得到偏移（偵測力未驗證）。",
                "這份資料有標準答案：請對照已知偏移的位置改選基準段，讓已知偏移落在基準段之外、屬於同一產品的連續時段，"
                "才量得到偵測力。"))
    elif acc.get("recall_ok") is False:
        out.append(_blocker(
            "drift_low", f"已知偏移的 {drift.get('scored')} 段只抓到 {drift.get('single')} 段（以單次超標計）。"
                         "這個模型可能抓不到真正的偏移。",
            "若第①關取消勾選了部分參數，請改回全參數。" + _drift_low_remedy(acc)))
    if acc.get("y_fpr_ok") is False:
        where = ("基準段外的已確認正常資料" if acc.get("y_fpr_group") == "outside" else "基準段後半")
        out.append(_blocker("y_fpr_high", f"品質（Y）側在{where}誤報 {_pct(acc.get('y_holdout_fpr'))}，超過 5%。",
                            "品質預測在正常段也報異常，請確認基準段的品質量測正常。"))
    return out


def _drift_low_remedy(acc: dict) -> str:
    """偵測力不足的補救（3e，設計 step3e §4.3）：只寫事實與做得到的事。前後各半維持 3a 的說法；整段建模依加強檢查
    的判定分三種，不寫沒有證據的因果（例如「基準段涵蓋多種操作狀態」），也不引導改用前後各半或自動建議。"""
    if fit_mode(acc) != "full":
        return ("目前精靈用基準段前半訓練、後半驗收，訓練資料只有一半；"
                "若仍抓不到，代表這份基準段訓練出的模型偵測力不足。")
    rule = acc.get("fwer_rule") or {}
    n_fit = rule.get("n_fit") or (acc.get("fit_plan") or {}).get("fit_rows")
    whole = f"這次已用整段基準（{int(n_fit):,} 筆）訓練" if n_fit else "這次已用整段基準訓練"
    code = rule.get("reason_code")
    if code == "block_short":
        # 1,438＝3·門檻·W−2（fwer_rule.need_fit；本模組不 import 偵測器，直接用同一條算式）
        need = 3 * int(rule.get("threshold_m") or 8) * int(rule.get("window") or acc.get("window") or 0) - 2
        return (f"{whole}，但加強檢查沒有開（資料前後相依；建模用的正常基準段約 {need:,} 筆以上才會開），偏移只靠一般檢查。"
                "加長確認正常的基準段可以讓加強檢查開啟，但不保證抓得到偏移（模擬資料上，加強檢查開了的選段也有抓不到的）；"
                "請對照操作紀錄，只選確認正常的期間。")
    if code == "iid_slow":
        return (f"{whole}，但加強檢查因計算時間超過上限沒有開，偏移只靠一般檢查。有權限的人可以調高"
                "「加強檢查每段計算上限」（會讓時間線與首頁變慢）後重新建模。")
    return (f"{whole}" + ("、加強檢查也已開啟" if rule.get("enabled") else "")
            + "，仍抓不到這些偏移，代表這份基準段訓練出的模型偵測力不足。換選段的結果不一定較好"
              "（模擬資料上結果隨選段長度不單調），請對照操作紀錄。")


def fpr_ok(blockers: list[dict]) -> bool:
    """沒有 ``fpr_*`` 類原因＝誤報判準通過（驗收紀錄的 fpr_ok 由此推導，不另算）。"""
    return not any(b["code"].startswith("fpr_") for b in blockers)


def all_data_limited(blockers: list[dict]) -> bool:
    return bool(blockers) and all(b.get("data_limited") for b in blockers)


def describe(acc: Any, criteria: dict) -> dict:
    """{allowed, unverified, blockers, data_limited_note}：畫面一次取用；全部原因都是資料限制時附結語，否則 None。
    唯一的原因是沒有標準答案的資料（no_truth）偵測力未驗證時，結語用 ``NO_TRUTH_NOTE``（換選段也不會改變）。

    P1-M4b：``allowed``＝沒有**擋住**的原因（可豁免的不算）；``unverified``＝有可豁免的原因，也就是啟用要勾確認、
    填理由，啟用後標「效能未驗證」。``blockers`` 仍列全部原因（含可豁免的，各帶 ``waivable``）。"""
    blockers = activation_blockers(acc, criteria)
    note = None
    if all_data_limited(blockers):
        plan = (acc.get("fit_plan") or {}) if isinstance(acc, dict) else {}
        only_truth = [b["code"] for b in blockers] == ["drift_unmeasured"] and plan.get("reason_code") == "no_truth"
        note = NO_TRUTH_NOTE if only_truth else DATA_LIMITED_NOTE
    return {"allowed": not hard_blockers(blockers), "unverified": bool(waived_blockers(blockers)),
            "blockers": blockers, "data_limited_note": note}
