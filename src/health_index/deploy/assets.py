"""增量7 模型 registry：製程(monitored asset) / 模型(fitted bundle 版本) / 資料集(replay 來源)解耦。

設計與不變式見 ``docs/design/model_registry_design.md``（已經 3 個獨立子代理紅隊複審）。核心：
- 製程可累積多模型版本（重建基準），其一為現役（``current_model_id``）。
- **模型「現役」為衍生**：model 現役 iff ``id == 其 process.current_model_id``；不存 active/superseded 欄位。
- version 用單調計數器 ``next_version``（永不回收）→ 刪最高版再建不碰撞。
- 軟刪除只翻 ``deleted`` 旗標、**絕不刪 .joblib**（歷史頁要重放）。
- 軟刪製程強制關閉其 active incidents（解孤兒事件）。
- 持久化 temp + ``os.replace``（原子）。
- 2026-10 第三步 3c（使用者裁決 D2：建模與啟用分開）：``record_build(activate=False)`` 存成**待啟用版本**
  （``pending_activation=True``），通過啟用關卡才由 ``activate_model`` 設為現役。新增兩條不變式：
  current 永不指向待啟用版本；現役＝同製程「最高版、已啟用、未刪除」（``activate_model`` 拒絕比現役舊的版本）。
  舊資料沒有 ``pending_activation`` 鍵＝已啟用過（舊模型都是建好就設為現役）。
- 2026-10 P1-M4b（使用者裁決 Q-M1 (b)）：沒有標準答案的資料只豁免「偵測力未驗證」；這樣啟用的模型記
  ``activation_mode="performance_unverified"``（沒有這個欄位＝一般啟用），稽核 ``activate_unverified``。
- A7：``rollback_current`` 只刪現役、目標＝``rollback_target``；不讓舊版本『再啟用』。

確定性、無 LLM（Rule 5）。命名刻意避開 ``ModelRegistry``（lifecycle.py）/ ``registry``（adapters.registry）。
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable
from datetime import datetime

from ..adapters import registry as _ds_registry
from . import activation as _activation

_SCHEMA_VERSION = 1
_ANON = "未具名"


def _iso(at: str | None) -> str:
    """ISO-8601 帶 offset（與 events.py 對齊）；at 為 None 時取當下真實時間。"""
    return at if at is not None else datetime.now().astimezone().isoformat(timespec="seconds")


def _slug(name: str, fallback: str) -> str:
    """display_name → ascii-safe slug；落空（如純中文）退回 fallback（dataset 名）。不入中文於路徑（紅隊 RT-1#9）。"""
    s = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")
    return s if len(s) >= 2 else fallback


class RegistryUnreadable(ValueError):
    """registry 檔存在但讀不出來（損壞）。2026-10 P0-3：不再當成空名冊，避免新增時把舊紀錄蓋掉。"""


def registry_problem(d) -> str | None:
    """registry 內容的結構檢查；回傳問題描述，None＝可用。缺少的 list 欄位視為空（與 setdefault 一致）。"""
    if not isinstance(d, dict):
        return "內容不是物件"
    for k in ("processes", "models", "audit"):
        if k in d and not isinstance(d[k], list):
            return f"{k} 不是清單"
    if any(not isinstance(p, dict) or not isinstance(p.get("id"), str) for p in d.get("processes", [])):
        return "製程紀錄缺少代號"
    if any(not isinstance(m, dict) or not isinstance(m.get("id"), str) for m in d.get("models", [])):
        return "模型紀錄缺少代號"
    return None


class ActivationBlocked(ValueError):
    """待啟用版本不符合啟用條件（依啟用當下的設定判斷）。``blockers``＝真的擋住的原因（``activation.hard_blockers``）。

    P1-M4b 收尾 (5)：另有可豁免的原因（``waived``，沒有標準答案資料的「偵測力未驗證」）時，訊息加上與啟用區同一句
    ``activation.WAIVE_ONLY_NOTE``——勾「我了解」只能豁免那一條，上面的原因仍要先解決。"""

    def __init__(self, blockers: list[dict], waived: list[dict] | None = None):
        self.blockers = blockers
        self.waived = list(waived or [])
        text = "不能啟用為現役（依目前設定判斷），原因：" + "；".join(b["reason"].rstrip("。") for b in blockers) + "。"
        if self.waived:
            text += _activation.WAIVE_ONLY_NOTE
        super().__init__(text)


class UnverifiedNotAcknowledged(ValueError):
    """啟用為現役（效能未驗證）（P1-M4b，使用者裁決 Q-M1 (b)）少了「我了解…」的確認或理由；登錄不變。"""


def _status_of(incident_store, incident_id: str) -> str | None:
    """事件目前狀態（刪除產線時判斷「是不是剛被別人關掉」用）；找不到回 None。"""
    rec = next((it for it in incident_store.list() if it.get("id") == incident_id), None)
    return None if rec is None else rec.get("status")


class RollbackStale(ValueError):
    """畫面上寫的現役或退回目標和此刻登錄算出來的不同（畫面開著時有人啟用、刪除了版本）；登錄不變。"""


def rollback_target(models: list[dict], current_id: str | None) -> dict | None:
    """「退回上一個啟用過的版本」的目標（A7）：同一條線、不是現役、未刪除、已啟用（沒有 pending_activation 或為 False）
    的最高版——也就是刪掉現役之後 ``_recompute_current`` 會選的那一版。現役不存在、已刪除，或目標版本號不小於現役
    （有人手改過登錄，不變式不成立）→ None（不提供退回）。models＝同一條線的模型紀錄（含已刪除的也可以）。"""
    cur = next((m for m in models if m.get("id") == current_id), None)
    if cur is None or cur.get("deleted"):
        return None
    live = [m for m in models if m.get("id") != current_id and not m.get("deleted") and not m.get("pending_activation")]
    if not live:
        return None
    best = max(live, key=lambda m: int(m["version"]))
    return best if int(best["version"]) < int(cur["version"]) else None


def _label(m: dict | None) -> str:
    return "（沒有）" if m is None else f"v{m['version']}"


class AssetStore:
    """JSON 檔製程/模型/稽核 registry；原子寫入、可重啟、可稽核（log存取）。"""

    def __init__(self, path: str):
        self.path = path

    # ---------- 持久化（原子）----------
    def _load(self) -> dict:
        """找不到檔＝第一次啟動（空名冊）；檔案存在但損壞 → 拋 RegistryUnreadable，所有寫入都先 _load，故不會覆寫。"""
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except FileNotFoundError:
            return {"schema_version": _SCHEMA_VERSION, "processes": [], "models": [], "audit": []}
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise RegistryUnreadable(f"製程登錄檔無法讀取（可能損壞），未做任何更動：{self.path}（{exc}）") from exc
        problem = registry_problem(d)
        if problem:
            raise RegistryUnreadable(f"製程登錄檔無法讀取（可能損壞），未做任何更動：{self.path}（{problem}）")
        d.setdefault("schema_version", _SCHEMA_VERSION)
        for k in ("processes", "models", "audit"):
            d.setdefault(k, [])
        return d

    def _save(self, d: dict) -> None:
        """寫 temp + os.replace（同卷原子）→ 寫一半不會損毀整個 registry（紅隊 RT-1#5）。"""
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = f"{self.path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    @staticmethod
    def _proc(d: dict, pid: str) -> dict:
        for p in d["processes"]:
            if p["id"] == pid:
                return p
        raise KeyError(f"找不到製程 '{pid}'")

    @staticmethod
    def _audit(d: dict, *, actor, action, process_id, model_id=None, detail="", at=None,
               extra: dict | None = None) -> None:
        rec = {"at": _iso(at), "actor": str(actor or _ANON), "action": action,
               "process_id": process_id, "model_id": model_id, "detail": detail}
        if extra:
            rec.update(extra)  # A7：退回寫 from_model_id／to_model_id／reason（時間軸讀；舊稽核沒有這些鍵）
        d["audit"].append(rec)

    def _recompute_current(self, d: dict, pid: str) -> None:
        """current_model_id 指向同製程**最高版、已啟用、未刪** model，無則 None（不變式：永不指向已刪或待啟用）。"""
        p = self._proc(d, pid)
        live = [m for m in d["models"] if m["process_id"] == pid and not m["deleted"] and not m.get("pending_activation")]
        p["current_model_id"] = max(live, key=lambda m: m["version"])["id"] if live else None

    # ---------- 製程 ----------
    def create_process(self, *, display_name: str, dataset: str, by: str = _ANON,
                       at: str | None = None, area: str | None = None, reserved: Iterable[str] = ()) -> dict:
        """建立製程 placeholder（無現役模型）。dataset 必須已註冊（否則總覽會默默全紅；紅隊 RT-1#4）。

        reserved：登錄外仍被使用的代號（事件、工作區使用版本、資料夾內模型檔；2026-10 P0-4），去重時一併避開。
        """
        if not _ds_registry.exists(dataset):  # 2026-10 P1-7：已註冊或可解析的自家資料（ws-）名稱
            if str(dataset).startswith("ws-"):
                raise ValueError("找不到這份自家資料（資料管理的資料版本），不能用它建立產線；"
                                 "請確認資料管理資料夾（HEALTH_INDEX_DATA_DIR）後重新選擇。")
            raise ValueError(f"未知資料集 '{dataset}'；可用: {_ds_registry.available()}")
        d = self._load()
        existing = {p["id"] for p in d["processes"]} | set(reserved)
        base = _slug(display_name, dataset)
        pid, i = base, 2
        while pid in existing:  # 同名去重（紅隊 RT-1#9）
            pid, i = f"{base}-{i}", i + 1
        now = _iso(at)
        rec = {"id": pid, "display_name": str(display_name), "area": area, "dataset": dataset,
               "current_model_id": None, "next_version": 1, "deleted": False,
               "created_at": now, "created_by": str(by or _ANON)}
        d["processes"].append(rec)
        self._audit(d, actor=by, action="create_process", process_id=pid,
                    detail=f"placeholder dataset={dataset}", at=at)
        self._save(d)
        return rec

    def record_build(self, process_id: str, *, path: str, dataset: str, golden_range, fingerprint_hi: float,
                     has_y_health: bool = False, acceptance: dict | None = None,
                     by: str = _ANON, at: str | None = None, note: str = "", activate: bool = True,
                     provenance: dict | None = None, x_columns: list[str] | None = None,
                     window: int | None = None) -> dict:
        """登錄一個新模型版本（version 由單調計數器給）→ 設為現役。v1=build_model、v>1=swap_model（重建基準）。

        activate=False（2026-10 第三步 3c）：存成待啟用版本（``pending_activation=True``），不動現役、稽核 build_pending；
        之後由 ``activate_model`` 依啟用關卡設為現役。預設 True 維持舊行為（工具與既有呼叫端不變）。
        provenance（2026-10 P1-7，自家資料才有）：資料版本、機台、單位、取樣、時區、人工確認等來源紀錄；加法欄位，
        沒給就不寫（示範資料的紀錄與改動前相同）。
        x_columns、window（A7，使用者 10/14 16:26）：監控參數與每窗資料筆數寫進登錄，版本表直接讀（退回包裝也拿來和
        模型檔比對）；沒有這兩欄的舊紀錄，畫面讀模型檔。有給才寫（舊呼叫端與 tools/ 不變）。
        """
        d = self._load()
        p = self._proc(d, process_id)
        if p["deleted"]:
            raise ValueError(f"製程 '{process_id}' 已軟刪除，不可建模（請先還原）")
        version = int(p["next_version"])
        p["next_version"] = version + 1  # 單調，永不回收（紅隊 RT-1#2）
        mid = f"{process_id}__v{version}"
        had_prev = p["current_model_id"] is not None
        now = _iso(at)
        rec = {"id": mid, "process_id": process_id, "version": version, "path": path, "dataset": dataset,
               "golden_range": list(golden_range) if golden_range is not None else None,
               "fingerprint_hi": round(float(fingerprint_hi), 4), "has_y_health": bool(has_y_health),
               "acceptance": acceptance, "deleted": False, "created_at": now,
               "created_by": str(by or _ANON), "note": str(note)}
        if not activate:
            rec["pending_activation"] = True
        if provenance is not None:
            rec["provenance"] = provenance
        if x_columns is not None:
            rec["x_columns"] = [str(c) for c in x_columns]
        if window is not None:
            rec["window"] = int(window)
        d["models"].append(rec)
        p["updated_at"] = now
        if activate:
            p["current_model_id"] = mid
            self._audit(d, actor=by, action="swap_model" if had_prev else "build_model", process_id=process_id,
                        model_id=mid, detail=f"v{version} golden={rec['golden_range']}", at=at)
        else:
            self._audit(d, actor=by, action="build_pending", process_id=process_id, model_id=mid,
                        detail=f"v{version} golden={rec['golden_range']}，待啟用", at=at)
        self._save(d)
        return rec

    def activate_model(self, model_id: str, *, by: str, at: str | None = None, note: str = "",
                       criteria: dict, acknowledge_unverified: bool = False) -> dict:
        """把待啟用版本設為現役（2026-10 第三步 3c，使用者裁決 D2）。關卡放在 registry 層，任何呼叫端都繞不過。

        criteria＝啟用當下的判斷規則 ``{min_windows, alarm_count}``（必填、沒有預設值；registry 不知道 DATA_DIR，
        由呼叫端讀目前設定傳入，並寫進稽核可追溯）。依 ``activation.activation_blockers`` 判斷，有擋住的原因
        （``activation.hard_blockers``）就拋 ``ActivationBlocked``（只列擋住的原因），檔案不變。比目前現役舊的版本
        不能啟用（維持「現役＝最高版已啟用未刪除」，之後刪除不相干版本時，重算不會悄悄換現役）。

        P1-M4b（使用者裁決 Q-M1 (b)）：只剩可豁免的原因（沒有標準答案資料的「偵測力未驗證」）時，必須
        ``acknowledge_unverified=True``（畫面上的「我了解這個模型抓偏移的能力沒有驗證過」）且理由不得空白，
        否則拋 ``UnverifiedNotAcknowledged``、檔案不變；啟用後模型紀錄記 ``activation_mode="performance_unverified"``
        與 ``unverified``（被豁免的項目、確認文字），稽核動作 ``activate_unverified``。沒有可豁免的原因時
        ``acknowledge_unverified`` 不起作用（一般啟用，理由維持選填、不寫 activation_mode）。
        """
        if not str(by or "").strip():
            raise ValueError("請填寫啟用人姓名／工號")
        d = self._load()
        m = next((x for x in d["models"] if x["id"] == model_id), None)
        if m is None:
            raise KeyError(f"找不到模型 '{model_id}'")
        p = self._proc(d, m["process_id"])
        if p["deleted"]:
            raise ValueError(f"製程 '{p['id']}' 已刪除，不能啟用（請先還原）")
        if m["deleted"]:
            raise ValueError(f"v{m['version']} 已刪除，不能啟用")
        if not m.get("pending_activation"):
            raise ValueError("只有待啟用的版本可以啟用")
        cur = next((x for x in d["models"] if x["id"] == p["current_model_id"]), None)
        if cur is not None and int(cur["version"]) > int(m["version"]):
            raise ValueError(f"較新的 v{cur['version']} 已是現役，較舊的待啟用版本不能啟用；要退回請先刪除 v{cur['version']}")
        criteria = {"min_windows": int(criteria["min_windows"]), "alarm_count": int(criteria["alarm_count"])}
        blockers = _activation.activation_blockers(m.get("acceptance"), criteria)
        hard = _activation.hard_blockers(blockers)
        waived = _activation.waived_blockers(blockers)
        if hard:
            raise ActivationBlocked(hard, waived)
        if waived:  # P1-M4b：啟用為現役（效能未驗證）——確認與理由必填（使用者裁決 Q-M1 (b)）
            if not acknowledge_unverified:
                raise UnverifiedNotAcknowledged(
                    f"這個版本抓不抓得到偏移沒有驗證過，要{_activation.ACTIVATE_UNVERIFIED}請勾選"
                    f"「{_activation.UNVERIFIED_ACK_TEXT}」。")
            if not str(note or "").strip():
                raise UnverifiedNotAcknowledged(
                    f"{_activation.ACTIVATE_UNVERIFIED}要填寫理由（為什麼在偵測力沒驗證時啟用）。")
        now = _iso(at)
        m.update(pending_activation=False, activated_at=now, activated_by=str(by).strip(),
                 activation_note=str(note or ""), activation_criteria=criteria)
        if waived:
            m.update(activation_mode=_activation.UNVERIFIED_MODE,
                     unverified={"waived": [b["code"] for b in waived], "ack": _activation.UNVERIFIED_ACK_TEXT})
        p["current_model_id"] = m["id"]
        p["updated_at"] = now
        replaced = f"取代 v{cur['version']}" if cur is not None else "（原本沒有現役）"
        rule = f"最少 {criteria['min_windows']} 段、{_activation.basis_label(criteria['alarm_count'])}"
        detail = f"v{m['version']} {replaced}；依{rule}"
        if waived:
            what = "、".join(b["reason"].rstrip("。") for b in waived)
            detail += (f"；{_activation.PERFORMANCE_UNVERIFIED}（豁免：{what}）；確認：{_activation.UNVERIFIED_ACK_TEXT}")
        self._audit(d, actor=str(by).strip(), action="activate_unverified" if waived else "activate_model",
                    process_id=p["id"], model_id=m["id"], detail=detail + (f"；理由：{note}" if note else ""), at=at)
        self._save(d)
        return m

    def soft_delete_model(self, model_id: str, *, reason: str = "", by: str = _ANON, at: str | None = None) -> dict:
        """軟刪除模型（只翻旗標、不刪檔）。若為現役 → current 退回最高版未刪 model 或 None。"""
        d = self._load()
        m = next((x for x in d["models"] if x["id"] == model_id), None)
        if m is None:
            raise KeyError(f"找不到模型 '{model_id}'")
        m["deleted"] = True
        self._recompute_current(d, m["process_id"])
        self._audit(d, actor=by, action="delete_model", process_id=m["process_id"], model_id=model_id,
                    detail=f"reason={reason}", at=at)
        self._save(d)
        return m

    def rollback_current(self, process_id: str, *, expected_current_id: str, expected_target_id: str, by: str,
                         reason: str, at: str | None = None) -> dict:
        """退回上一個啟用過的版本（A7，使用者 2026-10-14 16:26）：把現役標成已刪除，現役由 _recompute_current 回到
        rollback_target。畫面送來的現役與退回目標都要和此刻登錄相同（否則 RollbackStale）；姓名、理由必填；任何一項
        不符 → 拋錯、檔案一個位元組都不變（先檢查，最後才 _save）。回傳 {"from": 被刪的紀錄, "to": 新現役紀錄}。

        不加檔案鎖：與 activate_model、soft_delete_model 相同（兩人同時改時後寫的贏；expected_* 只擋「畫面過時」）。"""
        if not str(by or "").strip():
            raise ValueError("請填寫姓名／工號（退回會改變監看用的模型，要留下是誰做的）。")
        if not str(reason or "").strip():
            raise ValueError("請填寫退回的理由（例如哪支儀表已修好）。")
        d = self._load()
        p = self._proc(d, process_id)
        if p["deleted"]:
            raise ValueError(f"「{p['display_name']}」已移除，不能退回。")
        models = [m for m in d["models"] if m["process_id"] == process_id]
        cur_id = p["current_model_id"]
        target = rollback_target(models, cur_id)
        if target is None and cur_id == expected_current_id:
            raise ValueError("沒有可以退回的版本（要有另一個較舊、啟用過、還沒刪除的版本），這次沒有退回。")
        m_cur = next((m for m in models if m["id"] == cur_id), None)
        if cur_id != expected_current_id or target is None or target["id"] != expected_target_id:
            raise RollbackStale(f"畫面上的版本已經不是目前的狀態（現役是 {_label(m_cur)}，可以退回的是 {_label(target)}），"
                                "這次沒有退回；請重新整理這一頁再確認。")
        if m_cur is None:  # target 不是 None ⇒ 現役紀錄存在（rollback_target 的前提）；fail loud
            raise RuntimeError("退回前找不到現役紀錄，沒有寫入。")
        m_cur["deleted"] = True
        self._recompute_current(d, process_id)
        if p["current_model_id"] != target["id"]:
            raise RuntimeError("退回後的現役和預期不同，沒有寫入。")
        why = str(reason).strip()
        p["updated_at"] = _iso(at)
        self._audit(d, actor=str(by).strip(), action="rollback_model", process_id=process_id, model_id=m_cur["id"],
                    detail=f"現役由 v{m_cur['version']} 退回 v{target['version']}（v{m_cur['version']} 已刪除）；理由：{why}",
                    at=at, extra={"from_model_id": m_cur["id"], "to_model_id": target["id"], "reason": why})
        self._save(d)
        return {"from": m_cur, "to": target}

    def soft_delete_process(self, process_id: str, *, reason: str = "", by: str = _ANON,
                            at: str | None = None, incident_store=None) -> dict:
        """軟刪除製程（完全隱藏，只在歷史可見）。給 incident_store 則強制關閉其 active incidents（解孤兒）。"""
        d = self._load()
        p = self._proc(d, process_id)
        p["deleted"] = True
        self._save(d)
        closed = 0
        if incident_store is not None:  # 孤兒事件：刪製程前強制關閉，否則虛報 open/MTTR/ROI（紅隊一致）
            # P1-M1 驗證：先列再逐件關，中間若有人剛好關了其中一件，close 會拒絕「已關案不能再關」，刪除就停在一半
            # （產線已標刪、稽核沒寫、後面的未結案沒關）。整段包在事件檔鎖內（可重入），並略過已被別人關掉的案。
            from contextlib import nullcontext
            from .filelock import file_lock
            path = getattr(incident_store, "path", None)
            with file_lock(path) if path else nullcontext():
                for it in incident_store.list(product=process_id):
                    if it["status"] in ("open", "ack"):
                        try:
                            incident_store.close(it["id"], note=f"製程已軟刪除（{reason}）", by=by,
                                                 at=at, reason="process_deleted")
                        except ValueError:
                            if _status_of(incident_store, it["id"]) != "closed":
                                raise
                            continue  # 已被別人關案：不覆寫關案人
                        closed += 1
        d = self._load()
        self._audit(d, actor=by, action="delete_process", process_id=process_id,
                    detail=f"reason={reason}；關閉孤兒事件 {closed}", at=at)
        self._save(d)
        return p

    def restore_process(self, process_id: str, *, by: str = _ANON, at: str | None = None) -> dict:
        """還原製程（入口僅在歷史/稽核頁，呼應『完全隱藏只在歷史可見』）。"""
        d = self._load()
        p = self._proc(d, process_id)
        p["deleted"] = False
        self._recompute_current(d, process_id)  # current 若指向已獨立刪除的 model → 退回
        self._audit(d, actor=by, action="restore_process", process_id=process_id, at=at)
        self._save(d)
        return p

    def restore_model(self, model_id: str, *, by: str = _ANON, at: str | None = None) -> dict:
        """還原模型版本（不自動設為現役；要設現役另呼 record/指派）。"""
        d = self._load()
        m = next((x for x in d["models"] if x["id"] == model_id), None)
        if m is None:
            raise KeyError(f"找不到模型 '{model_id}'")
        m["deleted"] = False
        self._audit(d, actor=by, action="restore_model", process_id=m["process_id"], model_id=model_id, at=at)
        self._save(d)
        return m

    # ---------- 查詢 ----------
    def list_processes(self, *, include_deleted: bool = False) -> list[dict]:
        d = self._load()
        return [p for p in d["processes"] if include_deleted or not p["deleted"]]

    def get_process(self, process_id: str) -> dict:
        return self._proc(self._load(), process_id)

    def current_model(self, process_id: str) -> dict | None:
        d = self._load()
        cid = self._proc(d, process_id)["current_model_id"]
        return next((m for m in d["models"] if m["id"] == cid), None) if cid else None

    def list_models(self, process_id: str, *, include_deleted: bool = False) -> list[dict]:
        d = self._load()
        ms = [m for m in d["models"] if m["process_id"] == process_id and (include_deleted or not m["deleted"])]
        return sorted(ms, key=lambda m: m["version"])

    def audit_log(self, process_id: str | None = None) -> list[dict]:
        """稽核 log（log存取）；給 process_id 則只列該製程相關。新→舊。"""
        d = self._load()
        items = [a for a in d["audit"] if process_id is None or a["process_id"] == process_id]
        return list(reversed(items))

    def history(self, process_id: str) -> dict:
        """模型歷史監控紀錄：製程 + 所有版本（含已刪、含 acceptance 快照）+ 稽核 log（紅隊 RT-3）。"""
        d = self._load()
        p = self._proc(d, process_id)
        return {
            "process": p,
            "models": self.list_models(process_id, include_deleted=True),
            "audit": [a for a in d["audit"] if a["process_id"] == process_id],
        }
