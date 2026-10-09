"""啟用關卡（activation.py）的文字與「資料限制」判定 WHY 測試（2026-10 第三步 3c；設計 step3 §3.4、§8.5）。

啟用區把擋下原因逐條列給使用者，並在「全部原因都是資料限制」時加一句結語。原因或補救寫錯，使用者會照著做
做不到的事（例如段外資料不足卻叫他把基準段選長），或把操作錯誤當成資料限制而放棄。這些測試只用 dict，
不跑模型。
"""

import copy

from health_index.deploy import activation

_CRIT = {"min_windows": 0, "alarm_count": 2}


def _group(**kw):
    g = dict(source="truth_normal", rows=300, windows=5, not_applicable=0, unavailable=0, scored=5, eligible=4,
             single=0, persistent=0, events=0)
    g.update(kw)
    return g


def _acc(**kw):
    acc = {"available": True, "schema": 2, "window": 60, "persistence_k": 2,
           "groups": {"inside": _group(source="holdout_in_selection"), "outside": _group()},
           "primary_group": "outside", "drift": dict(windows=5, scored=5, single=5), "drift_recall": 1.0,
           "recall_ok": True, "y_fpr_ok": None}
    acc.update(kw)
    return acc


def _codes(acc, crit=_CRIT):
    return {b["code"]: b for b in activation.activation_blockers(acc, crit)}


def test_outside_primary_unmeasured_does_not_ask_for_longer_baseline():
    """3a 驗證者 WHY：主要群組是段外、但段外沒有任何可判定持續告警的時段時（例如段外每段都被換線切成單獨一段），
    原因是段外資料本身，和基準段長度無關；補救若寫「請選更長的正常基準段」，使用者照做也不會變。這是資料限制。"""
    acc = _acc()
    acc["groups"]["outside"].update(windows=3, scored=3, eligible=0)
    b = _codes(acc)["fpr_unmeasured"]
    assert "請選更長" not in b["remedy"] and "基準段外" in b["reason"]
    assert b["data_limited"] is True


def test_holdout_exclusion_remedy_does_not_overclaim():
    """3a 驗證者 WHY：後半混到已知偏移時，把段選長有時就能讓後半落在乾淨區（例如 synthetic (0,100) 偏移在 90–100
    列，選到 (0,200) 就量得到）；寫「只把段選長無法解決」是說過頭。改成「不一定能解決」，主要補救仍是改選不含
    偏移的期間（偏移列會進到訓練用的前半）。混到偏移是選段問題，不算資料限制。"""
    acc = _acc(primary_group="inside", selection_contamination=dict(holdout_rows=50, holdout_drift_excluded=10,
                                                                    holdout_other_excluded=0))
    acc["groups"]["inside"].update(rows=40, windows=0, scored=0, eligible=0)
    acc["groups"]["outside"] = {"source": "unavailable"}
    b = _codes(acc)["fpr_unmeasured"]
    assert "只把段選長不一定能解決" in b["remedy"] and "無法解決" not in b["remedy"]
    assert b["data_limited"] is False
    assert "不一定能解決" in activation.holdout_exclusion(acc)["remedy"]


def test_data_limited_follows_design_and_drives_closing_sentence():
    """WHY（設計 §3.4、§8.5）：只有在全部原因都是資料限制（沒有段外資料時量不到、段外樣本少而超標、沒有已知偏移）時，
    才加「這是驗收規則對這份資料的誠實結果，不是操作錯誤」。把操作上做得到的原因（偏移抓不到、樣本多而超標）
    也算成資料限制，會讓使用者放棄本來能修正的問題；反過來漏掉，使用者會以為自己操作錯而一再重建。"""
    small = _acc(drift_recall=None, recall_ok=None)
    small["groups"]["outside"].update(windows=42, scored=42, eligible=39, single=31, persistent=24, events=5)
    got = _codes(small)
    assert set(got) == {"fpr_high_outside", "drift_unmeasured"}
    # 期望值改變（P1-M4b 收尾 (7)）：這份紀錄有標準答案（段外是已確認正常資料、有偏移統計），「偵測力未驗證」代表
    # 所選基準段把已知偏移包進去或偏移落在不評分的時段——改選基準段就能量到，是選段問題，不再算資料限制（原本斷言
    # data_limited 為 True，結語會寫「不是操作錯誤」，讓使用者放棄做得到的修正）。沒有標準答案時仍是資料限制
    # （tests/test_unverified_activation.py::test_closeout_7）。
    assert got["fpr_high_outside"]["data_limited"] is True and got["drift_unmeasured"]["data_limited"] is False
    assert "換選段不一定會增加" in got["fpr_high_outside"]["remedy"]
    view = activation.describe(small, _CRIT)
    assert view["allowed"] is False and view["data_limited_note"] is None
    only_small = copy.deepcopy(small)
    only_small.update(drift_recall=1.0, recall_ok=True)  # 只剩段外樣本少而超標（資料限制）→ 加結語
    view = activation.describe(only_small, _CRIT)
    assert view["allowed"] is False and view["data_limited_note"] == activation.DATA_LIMITED_NOTE
    assert "不是操作錯誤" in activation.DATA_LIMITED_NOTE

    many = copy.deepcopy(small)
    many["groups"]["outside"].update(windows=100, scored=100, eligible=95, single=40, persistent=30)
    assert _codes(many)["fpr_high_outside"]["data_limited"] is False  # 樣本多仍超標：操作上要改選段
    assert activation.describe(many, _CRIT)["data_limited_note"] is None

    low = _acc(recall_ok=False, drift_recall=0.0)
    assert _codes(low)["drift_low"]["data_limited"] is False
    assert activation.describe(low, _CRIT)["data_limited_note"] is None

    no_truth = _acc(primary_group="inside")
    no_truth["groups"]["outside"] = {"source": "unavailable"}
    no_truth["groups"]["inside"].update(rows=55, windows=0, scored=0, eligible=0)
    assert _codes(no_truth)["fpr_unmeasured"]["data_limited"] is True


def test_unreadable_windows_are_not_in_the_denominator():
    """WHY（第四步裁決 Q2）：儀表無效值造成的「無法判讀」時段另計、不進誤報率分母；啟用關卡的最少時段數也只數
    有效時段。若把無法判讀的時段算進分母，就會用「沒量到」稀釋誤報率、湊滿最少時段數。"""
    acc = _acc()
    acc["groups"]["outside"].update(windows=10, unavailable=3, scored=7, eligible=6, persistent=0)
    assert activation.fpr_view(acc["groups"]["outside"], 2)["denom"] == 6
    assert "fpr_unverified" in _codes(acc, {"min_windows": 7, "alarm_count": 2})
    assert "fpr_unverified" not in _codes(acc, {"min_windows": 6, "alarm_count": 2})


def test_contaminated_selection_is_not_called_a_data_limit():
    """WHY（實作時發現；tep 選 [1400,1700) 實測）：所選基準段混到已知偏移（或其他產品）時，段外大量誤報多半是
    「拿偏移當正常訓練」造成的，是選段問題。若因為段外樣本少就標成資料限制，畫面會寫「不是操作錯誤」，
    使用者就不會去改選段。混到時：不算資料限制，補救要點出混到幾列、改選不含已知偏移、同一產品的期間。"""
    acc = _acc(selection_contamination=dict(drift_rows=200, other_product_rows=0, holdout_rows=150,
                                            holdout_drift_excluded=150, holdout_other_excluded=0))
    acc["groups"]["outside"].update(windows=15, scored=15, eligible=15, single=14, persistent=13, events=2)
    b = _codes(acc)["fpr_high_outside"]
    assert b["data_limited"] is False and "已知偏移 200 列" in b["remedy"] and "不含已知偏移" in b["remedy"]
    assert activation.describe(acc, _CRIT)["data_limited_note"] is None
    other = _acc(selection_contamination=dict(drift_rows=0, other_product_rows=300))
    other["groups"]["outside"].update(windows=48, scored=48, eligible=48, single=40, persistent=33)
    b = _codes(other)["fpr_high_outside"]
    assert b["data_limited"] is False and "其他產品 300 列" in b["remedy"] and "同一產品" in b["remedy"]
