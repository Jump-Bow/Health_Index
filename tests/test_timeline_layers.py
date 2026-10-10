"""P1-6 批次 D（D7：舊 :8050 畫面退場）——舊畫面測試的資料層意圖承接與退場完整性 WHY 測試（Rule 9）。

WHY：舊畫面 ``frontend/app.py`` 與它的 22 條測試（``tests/test_frontend.py``）依使用者裁決 D7 刪除。那些測試裡有幾條鎖的
不是「圖長什麼樣」，而是**資料本身**的意圖，新畫面仍然依賴它們：

- 舊 #3、#4：子分數有三層（資料效度 L1、製程關係偏移 L2、整體漂移 L4），而且偏移段的 L2 低於正常基準段——子分數
  被接成全 0 或接錯層時，「每支儀表都正常、只有儀表之間關係走樣」的隱性偏移就從子分數上消失了（本 index 存在的理由）。
- 舊 #9：SPE 的正常上限有接對——偏移窗大量越限、**正常窗幾乎不越限**。新版既有測試只鎖了前半句；上限被接成 0 時
  偏移窗照樣「越限多」，只有正常窗那半句會抓到。

所以這些意圖改對 ``score_timeline``／``window_detail`` 斷言（T-R27），不能只把它們列成「隨舊畫面退場」。另外退場要完整：
舊檔真的刪了，文件也不能再叫人啟動舊畫面（T-R25）。

設計：scratchpad p1/reentry/design_final3.md §7、§9 批次 D（T-R25、T-R27）；addendum_main.md（優先）第 7 點：
T-R27 的 L2 鑑別在 synthetic 種子 5 上先實測確認再寫死（實測：golden 窗 L2 平均約 0.91、偏移窗約 0.05；golden 窗
SPE 越限比例最多約 0.02、偏移窗 0.83 以上）。
"""
import re
from pathlib import Path

import numpy as np
import pytest

from health_index.adapters import registry
from health_index.deploy import demo
from truth import truth_label  # 真值分組只留在測試（P1-6 A2）

_ROOT = Path(__file__).resolve().parents[1]
_KW = {"seed": 5, "drift_strength": 1.2}  # 與既有 test_demo::test_score_timeline_carries_mspc_metrics 相同


@pytest.fixture(scope="module")
def synth(tmp_path_factory):
    md = tmp_path_factory.mktemp("layers")
    m = demo.build_and_save_model("synthetic", models_dir=str(md), created_at="t", **_KW)
    tl = demo.score_timeline(m["bundle_path"], "synthetic", window=60, stop_gap_minutes=30, **_KW)
    ds, gt = registry.build("synthetic", **_KW)  # 同一組 kwargs 取真值
    groups: dict = {}
    for p in tl["points"]:
        groups.setdefault(truth_label(gt, ds.frame, p["start"], p["end"]), []).append(p)
    return m["bundle_path"], tl, groups


def test_tr27a_subscores_have_three_layers_and_l2_separates_drift(synth):
    """T-R27(a) WHY（承接舊 #3、#4）：時間線每窗都要帶三層子分數，而且偏移窗的「製程關係偏移」（L2）低於正常基準窗。
    子分數被接成全 0、少一層、或 L1／L2 對調（資料效度在隱性偏移下幾乎不動），這條都會紅。"""
    _bp, tl, groups = synth
    assert tl["points"]
    assert all(set(p["subscores"]) == {"L1", "L2", "L4"} for p in tl["points"])
    golden, drift = groups.get("golden", []), groups.get("drift", [])
    assert golden and drift  # 前置：兩組窗都有，否則下面的比較沒有意義
    l2_golden = np.mean([p["subscores"]["L2"] for p in golden])
    l2_drift = np.mean([p["subscores"]["L2"] for p in drift])
    assert l2_drift < l2_golden, (l2_drift, l2_golden)


def test_tr27b_spe_limit_wired_normal_windows_rarely_exceed(synth):
    """T-R27(b) WHY（承接舊 #9「上限接錯會被抓」）：正常基準窗的 SPE 幾乎不越限、偏移窗大量越限。上限被接成 0 時正常窗
    也會全部越限而紅；只斷言偏移窗越限多（既有 test_window_detail_surfaces_gsi_rbc_pvalues）抓不到這種錯。"""
    bp, _tl, groups = synth
    golden, drift = groups.get("golden", []), groups.get("drift", [])
    assert golden and drift  # 前置
    g, d = golden[0], drift[-1]
    wg = demo.window_detail(bp, "synthetic", g["start"], g["end"], compute_fwer=False, **_KW)
    wd = demo.window_detail(bp, "synthetic", d["start"], d["end"], compute_fwer=False, **_KW)
    assert wg["mspc"]["SPE_limit"] > 0 and wg["mspc"]["SPE_limit"] == wd["mspc"]["SPE_limit"]  # 同一個模型、同一條上限
    assert wg["mspc"]["SPE_exceed_frac"] < 0.3
    assert wg["mspc"]["SPE_exceed_frac"] < wd["mspc"]["SPE_exceed_frac"]


# ---------------------------------------------------------------- T-R25 退場完整

_OLD_ENTRY = re.compile(r"frontend[/\\]app\.py|(?<!\d)8050(?!\d)")  # 數字邊界：18050 之類不算
_RETIRED_WORDS = ("退場", "已移除")


def _doc_files() -> list[Path]:
    files = sorted((_ROOT / "docs" / "guides").glob("*.md")) + [_ROOT / "README.md"]
    files += sorted((_ROOT / "tools").rglob("*.py"))
    return [f for f in files if f.is_file()]


def test_tr25_old_screen_removed_and_docs_do_not_start_it():
    """T-R25 WHY：舊畫面退場要完整（使用者裁決 D7）——檔案真的刪了，操作與導讀文件、README、文件產生工具也不能再把
    ``frontend/app.py``／``:8050`` 寫成啟動方式；只允許在「已退場／已移除」的說明句裡提到它。"""
    assert not (_ROOT / "frontend" / "app.py").exists()
    assert not (_ROOT / "tests" / "test_frontend.py").exists()
    files = _doc_files()
    assert any(f.name == "startup_manual.md" for f in files) and any(f.name == "build_docs_index.py" for f in files)
    bad = []
    mentioned = 0
    for f in files:
        for n, line in enumerate(f.read_text(encoding="utf-8-sig").splitlines(), 1):
            if _OLD_ENTRY.search(line):
                mentioned += 1
                if not any(w in line for w in _RETIRED_WORDS):
                    bad.append(f"{f.relative_to(_ROOT)}:{n}: {line.strip()}")
    assert bad == [], "\n".join(bad)
    assert mentioned >= 1  # 前置：轉址頁確實有寫「舊 :8050 畫面已退場」，不是整個沒提（使用者找得到去向）
