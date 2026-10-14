"""文件索引工具（tools/build_docs_index.py）WHY 測試（P3-9-1，設計 docs/handoff/designs/p3/P3-9_code_hygiene.md §3.6、§6.1）。

WHY：開發日誌目錄（docs/devlog/README.md）的每日標題是手寫的彙總（一天常有好幾批）。工具以前每次都用「每日檔第一個
``# `` 標題」重產，把彙總蓋成第一批的標題（2026-10-08／09／11 實測），在 Windows 還寫成 CRLF、每次都重寫，所以每批收尾都要
人工還原、轉換行、丟掉只改時間戳的檔。這裡在暫存資料夾複製工具與一份最小文件樹，用子行程真的執行工具：
手寫標題要保留、新的一天要自動補列（漏了 ``--check`` 要大聲講）、產出是 LF、內容沒變就不重寫。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_GROUPS = ("guides", "design", "plans", "research", "audits", "devlog")
_OLD = 1_000_000_000  # 2001 年的固定修改時間；工具沒重寫時應維持這個值


def _setup(tmp_path: Path) -> Path:
    (tmp_path / "tools").mkdir()
    for name in ("build_docs_index.py", "docs_index_template.html"):
        shutil.copy2(_ROOT / "tools" / name, tmp_path / "tools" / name)
    docs = tmp_path / "docs"
    for group in _GROUPS:
        (docs / group).mkdir(parents=True)
    (docs / "devlog" / "2026-01-01.md").write_bytes("# 第一天 甲批\n\n內容\n".encode("utf-8"))
    (docs / "devlog" / "2026-01-02.md").write_bytes("# 第二天 甲批\n\n內容\n\n# 第二天 乙批\n\n內容\n".encode("utf-8"))
    (docs / "guides" / "guide.md").write_bytes("# 示範指南\n\n內容\n".encode("utf-8"))
    return tmp_path


def _run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(root / "tools" / "build_docs_index.py"), *args], cwd=root,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


def _rows(readme: Path) -> list[str]:
    return [line for line in readme.read_bytes().decode("utf-8").split("\n") if line.startswith("| [")]


def _hand_edit(root: Path) -> bytes:
    """第一次產生後，照 batch_protocol §7 手改：第二天的標題改成彙總當天兩批。回傳手改後的位元組。"""
    first = _run(root)
    assert first.returncode == 0, first.stderr
    readme = root / "docs" / "devlog" / "README.md"
    data = readme.read_bytes()
    assert "[第二天 甲批](2026-01-02.md)".encode("utf-8") in data  # 前置：新的一天先用檔內第一個標題補上
    data = data.replace("[第二天 甲批](2026-01-02.md)".encode("utf-8"),
                        "[第二天 — 甲批與乙批（手寫彙總）](2026-01-02.md)".encode("utf-8"))
    readme.write_bytes(data)
    return data


def test_t9_7_handwritten_devlog_titles_survive_regeneration(tmp_path):
    """T9-7 WHY：工具曾把彙總多批的手寫標題蓋成每日檔第一批的標題，每批收尾都要人工還原。重跑工具後手寫的列要逐位元不變，
    而且 ``--check`` 認得這就是最新狀態（結束碼 0），不能一直報過期逼人重跑。"""
    root = _setup(tmp_path)
    edited = _hand_edit(root)
    readme = root / "docs" / "devlog" / "README.md"
    again = _run(root)
    assert again.returncode == 0, again.stderr
    assert readme.read_bytes() == edited
    assert "[第二天 — 甲批與乙批（手寫彙總）](2026-01-02.md)" in "\n".join(_rows(readme))
    check = _run(root, "--check")
    assert check.returncode == 0, check.stderr + check.stdout
    # 搜尋頁也用手寫的彙總標題（使用者在搜尋頁看到的標題與目錄一致）
    assert "第二天 — 甲批與乙批（手寫彙總）" in (root / "docs" / "index.html").read_bytes().decode("utf-8")


def test_t9_8_new_day_is_added_on_top_and_check_reports_it(tmp_path):
    """T9-8 WHY：新的一天還沒手寫目錄列時仍要被索引——``--check`` 先大聲報 devlog 目錄過期（fail loud），執行後以檔內第一個
    標題補在最上面（日期新的在前），既有的手寫標題不受影響。"""
    root = _setup(tmp_path)
    _hand_edit(root)
    (root / "docs" / "devlog" / "2026-01-03.md").write_bytes("# 第三天 丙批\n\n內容\n".encode("utf-8"))
    check = _run(root, "--check")
    assert check.returncode != 0
    assert "docs/devlog/README.md" in check.stderr + check.stdout
    done = _run(root)
    assert done.returncode == 0, done.stderr
    rows = _rows(root / "docs" / "devlog" / "README.md")
    assert rows[0].startswith("| [第三天 丙批](2026-01-03.md) |"), rows
    assert rows[1].startswith("| [第二天 — 甲批與乙批（手寫彙總）](2026-01-02.md) |"), rows
    assert rows[2].startswith("| [第一天 甲批](2026-01-01.md) |"), rows
    assert _run(root, "--check").returncode == 0


def test_t9_9_outputs_are_lf_and_unchanged_files_are_not_rewritten(tmp_path):
    """T9-9 WHY：repo 規定 LF（.gitattributes），工具在 Windows 以前寫成 CRLF、而且每次都整份重寫，讓每個索引看起來都被改過，
    收尾時要人工轉換行、丟掉只改時間戳的檔。產出要是 LF；內容沒變就不寫（先把修改時間設成很舊的固定值，再跑一次仍是那個值——
    直接比兩次修改時間，在時間解析度粗或執行很快時測不出「每次都重寫」）。
    ``--check`` 要和實際寫入用同一把尺（逐位元組、含換行）：產出檔變成 CRLF（例如被 Windows 編輯器存過）時，``--check`` 不能
    說「最新」——batch_protocol §7 規定重跑工具後「再跑一次 ``--check`` 確認」，用文字比對（讀檔時換行被統一）會放過 CRLF 檔，
    而直接執行工具卻會重寫它，兩者說法不一致（P3-9-1 程式審查第 1 輪指出）。"""
    root = _setup(tmp_path)
    assert _run(root).returncode == 0
    docs = root / "docs"
    outputs = [docs / "README.md", docs / "index.html"] + [docs / g / "README.md" for g in _GROUPS]
    for path in outputs:
        assert b"\r\n" not in path.read_bytes(), path
        os.utime(path, (_OLD, _OLD))
    assert _run(root).returncode == 0
    assert [int(p.stat().st_mtime) for p in outputs] == [_OLD] * len(outputs)
    crlf = docs / "guides" / "README.md"
    crlf.write_bytes(crlf.read_bytes().replace(b"\n", b"\r\n"))
    check = _run(root, "--check")
    assert check.returncode != 0, check.stdout
    assert "docs/guides/README.md" in check.stderr + check.stdout
    assert _run(root).returncode == 0
    assert b"\r\n" not in crlf.read_bytes()
    assert _run(root, "--check").returncode == 0
