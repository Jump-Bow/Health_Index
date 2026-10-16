"""Build a portable documentation catalog; no network, server, or dependencies.

Run from any directory: python tools/build_docs_index.py [--check]
Generated files are docs/index.html and the eight docs/**/README.md indexes.
"""
from __future__ import annotations

import argparse
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / 'docs'
GROUPS = {
    'guides': ('操作與導讀', '先讀操作手順與部署使用指南；啟動手冊已改為轉址頁（舊 :8050 畫面已退場），演算法導讀只涵蓋 raw-X。'),
    'design': ('需求與設計', '需求、功能、批次模型、UI、版本管理與決策。設計文件不等於功能已全部完成。'),
    'plans': ('計畫與路線', '保留各階段的規劃與完成註記；不能直接當作今天尚未完成的待辦。'),
    'research': ('方法與文獻', '指標、資料集、分段與方法調查；引用真偽以文獻主檔為準，候選方法不等於已採用。'),
    'audits': ('審查與驗證', '不同時期的審查、對帳與重現證據；問題數及測試結果只代表紀錄當時。'),
    'devlog': ('開發日誌', '按日期追蹤修改、驗證與限制，較新的紀錄排在前面。'),
    'changes': ('修改說明', '給原開發者：從原版（2026-09-26）到目前的修改總整理，簡易版與詳細版互相連結；數字與狀態以撰寫當時為準。'),
}
# Scope notes describe the documents, not a new certification of implementation.
NOTES = {
    'operator_manual.html': ('操作入口', '2026-09-23', '一線值班、資料匯入、候選建模與比較、批次及事件操作手順。', 0),
    'deploy_guide.md': ('操作入口', '2026-09-23', '啟動 8051；連續基準、外部候選、簡易批次與保存位置。', 1),
    'frontend_design_guide.md': ('設計與歷史並列', '2026-09-23', '五工作區與資料檢查／候選操作分流；下方保留前次設計紀錄。', 2),
    'batch_avm_design.md': ('設計與落地註記', '見文件狀態', '批次 X*、Golden 兩關卡、小樣本可信度與 G1／G2／G3；操作以手順為準。', 3),
    'data_model_lifecycle.md': ('連續 X 離線流程已接通', '2026-09-24', '匯入、候選、跨檔工程驗證、明確啟用／回退與首頁連動；真實製程效能及現場整合仍待驗證。保留第一性原理及 MECE 審查。', 3),
    'model_registry_design.md': ('既有設計／新版另有提案', '2026-09-22 範圍補充', '保留建模即切版的歷史設計；外部資料、候選與啟用分離見生命週期提案。', 12),
    'literature_crossref.md': ('文獻主檔', '各條目分別查證', '唯一文獻查證入口；維持原位置，不把本次整理當成重新查證。', 4),
    'startup_manual.md': ('轉址頁／舊畫面已退場', '2026-10', '舊 :8050 畫面已於 2026-10 退場（D7）；本頁只留轉址、示範 API 說明與暫無承接的圖，啟動請讀部署指南。', 20),
    'algorithms_plain_guide.md': ('限定 raw-X 範圍', '2026-07 範圍註記', '給化工工程師的五層演算法導讀；不涵蓋完整 batch-AVM 路徑。', 10),
    'architecture_mindmap.html': ('歷史架構快照', '2026-07 v3', '互動架構心智圖；反映當時設計，非目前功能完成清單。', 20),
    'backlog.md': ('歷史待辦', '2026-07 狀態註記', 'B1–B4 已完成或被取代；保留原決策與完成判準。', 30),
    'generalization_roadmap.md': ('階段路線紀錄', '2026-07 狀態註記', '泛化桶 1–6 大致收官；剩餘項需對照較新實作與日誌。', 25),
    'modernization_map.md': ('部分結論已被修正', '2026-06 調查', '方法升級地圖；原文標明衝突以 redteam_reconciliation 為準。', 30),
    'modernization_audit.md': ('歷史審查／已被對帳修正', '2026-06-01', '保留原審核；結論優先順序見後續三方對帳。', 30),
    'system_issues_review.md': ('歷史問題清冊', '2026-06-22', '多角色原始問題清冊；後續驗證見 redteam_verified_issues，不能當目前未修數量。', 30),
    'decision_threshold_calibration.md': ('設計決策 ADR', '見文件更新註記', '門檻校準調查與決策翻轉紀錄；含後續 P1 註記。', 15),
}
FOLLOWUPS = {
    'startup_manual.md': 'guides/deploy_guide.md',
    'algorithms_plain_guide.md': 'design/batch_avm_design.md',
    'modernization_map.md': 'audits/redteam_reconciliation.md',
    'modernization_audit.md': 'audits/redteam_reconciliation.md',
    'system_issues_review.md': 'audits/redteam_verified_issues.md',
    'backlog.md': 'design/batch_avm_design.md',
    'model_registry_design.md': 'design/data_model_lifecycle.md',
}


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.hidden += 1
        elif tag in ('p', 'div', 'li', 'tr', 'h1', 'h2', 'h3', 'br'):
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def devlog_titles():
    """讀手寫的 docs/devlog/README.md：每列 ``| [標題](YYYY-MM-DD.md) |`` → {檔名: 標題}。

    每日標題以這份手寫目錄為準（一天常有好幾批，標題是當天各批的彙總）；工具只補上還沒有列的新日期，不蓋掉手寫標題
    （P3-9-1，設計 P3-9 §3.6）。
    """
    readme = DOCS / 'devlog' / 'README.md'
    if not readme.is_file():
        return {}
    rows = re.finditer(r'^\| \[(.+)\]\((\d{4}-\d{2}-\d{2}\.md)\) \|', readme.read_text(encoding='utf-8-sig'), re.M)
    return {row[2]: row[1] for row in rows}


def collect():
    records = []
    generated = {DOCS / 'README.md', DOCS / 'index.html'} | {DOCS / group / 'README.md' for group in GROUPS}
    handwritten = devlog_titles()
    for path in sorted(DOCS.rglob('*')):
        if path.suffix not in ('.md', '.html', '.py') or path in generated:
            continue
        if path.relative_to(DOCS).parts[0] == 'handoff':
            continue  # 交接資料夾（給接手開發者，自有手寫 README）；不是產品文件，不進搜尋頁與分類索引
        relative = path.relative_to(DOCS).as_posix()
        group = ('guides' if path.name == 'operator_manual.html' else
                 'research' if path.name == 'literature_crossref.md' else relative.split('/')[0])
        if group not in GROUPS:
            raise ValueError(f'Unclassified document: {relative}')
        source = path.read_text(encoding='utf-8-sig')
        if path.suffix == '.html':
            title = re.search(r'<title>(.*?)</title>', source, re.S)
            title = html.unescape(title[1]) if title else path.stem
            parser = VisibleText()
            parser.feed(source)
            body = re.sub(r'\n\s*\n+', '\n\n', ''.join(parser.parts)).strip()
            if path.name == 'architecture_mindmap.html':
                # The diagram stores its prose in JS literals. Extract text only;
                # never execute the document to obtain searchable node details.
                literals = re.finditer(r'\b(?:name|detail)\s*:\s*("(?:\\.|[^"\\])*"|\x27(?:\\.|[^\x27\\])*\x27|`(?:\\.|[^`\\])*`)', source, re.S)
                nodes = []
                for literal in literals:
                    node = VisibleText()
                    node.feed(literal[1][1:-1].replace('\\n', '\n'))
                    nodes.append(''.join(node.parts).strip())
                if not nodes:
                    raise ValueError('Mindmap node text is missing; update the static extractor.')
                body += '\n\n架構節點原文（靜態提取，未執行互動程式）\n\n' + '\n\n'.join(nodes)
        else:
            heading = re.search(r'^# (.+)$', source, re.M)
            title = heading[1].strip() if heading else path.stem
            if group == 'devlog' and path.name in handwritten:
                title = handwritten[path.name]  # 手寫目錄有這天就用手寫標題；沒有（新的一天）才用檔內第一個標題
            body = source
        default_state = {'guides': '用途限定，見內文', 'design': '設計規格，見狀態註記',
                         'plans': '階段計畫紀錄', 'research': '研究參考，見採用註記',
                         'audits': '歷史審查紀錄', 'devlog': '日期紀錄', 'changes': '修改總整理'}[group]
        date = re.search(r'\d{4}-\d{2}-\d{2}', path.name)
        status, scope, note, priority = NOTES.get(path.name, (
            default_state, date[0] if date else '見文件內文',
            GROUPS[group][1], 40 if group in ('audits', 'devlog') else 20))
        if path.suffix == '.py':
            status, note = '驗證輔助程式', '重現特定限制的 probes；不是正式產品驗收，也不會從文件總覽自動執行。'
        if path.name in FOLLOWUPS and not (DOCS / FOLLOWUPS[path.name]).is_file():
            raise ValueError(f'Missing follow-up document: {FOLLOWUPS[path.name]}')
        records.append(dict(path=relative, title=title, group=group, status=status, scope=scope,
                            note=note, priority=priority, body=body, format=path.suffix[1:],
                            followup=FOLLOWUPS.get(path.name)))
    order = {key: i for i, key in enumerate(GROUPS)}
    records.sort(key=lambda r: (r['priority'], order[r['group']],
                               -int(re.sub(r'\D', '', r['scope'])) if re.fullmatch(r'\d{4}-\d{2}-\d{2}', r['scope']) else 0,
                               r['path']))
    return records


def indexes(records):
    result = {}
    for group, (title, description) in GROUPS.items():
        lines = [f'# {title}', '', '[回文件總覽](../README.md) · [全文搜尋與閱讀](../index.html)', '', description, '',
                 '| 文件 | 狀態／適用範圍 |', '|---|---|']
        for row in (r for r in records if r['group'] == group):
            target = '../' + row['path'] if not row['path'].startswith(group + '/') else row['path'][len(group)+1:]
            lines.append(f"| [{row['title'].replace('|', '／')}]({target}) | {row['status']} · {row['scope']} |")
        footer = ('> 列表由 `tools/build_docs_index.py` 補齊；每日標題以本檔手寫為準。' if group == 'devlog' else
                  '> 此目錄由 `tools/build_docs_index.py` 產生；原始文件內容及結論保持獨立。')
        lines += ['', footer, '']
        result[DOCS / group / 'README.md'] = '\n'.join(lines)
    root = ['# 文件總覽', '', '**不知道檔名時，先開 [全文搜尋與原文預覽](index.html)。** 可離線使用，不需要啟動 Python 或網站。', '',
            '## 依你要做的事開始', '',
            '| 想完成的事 | 先讀這一份 |', '|---|---|',
            '| 日常看盤、處理告警、了解各入口 | [操作手順](operator_manual.html) |',
            '| 啟動目前 8051 介面、建模與保存 | [部署使用指南 §2](guides/deploy_guide.md#2-ui-啟動頁面入口與操作) |',
            '| 了解目前畫面的功能分工 | [前端設計指南最上方新版章節](design/frontend_design_guide.md) |',
            '| 了解批次建模的資料與方法 | [batch-AVM 設計](design/batch_avm_design.md)（設計與落地註記並列） |',
            '| 想用另一批資料、重訓或更換模型 | [資料與模型生命週期](design/data_model_lifecycle.md)（匯入、候選、工程驗證及離線啟用／回退已提供；現場效能待驗收） |',
            '| 查核引用來源 | [文獻主檔](literature_crossref.md) |',
            '| 原開發者想知道從原版到現在改了什麼、架構怎麼變、後面計畫 | [修改說明（簡易版）](changes/summary.html)，各項可跳到[詳細版](changes/details.html) |',
            '| 接手 P0／P1／P2 修改計畫（剩下的批次、每批做法、使用者裁決、各項定稿設計） | [交接說明](handoff/README.md) |',
            '', '## 分類目錄', '',
            '| 資料夾 | 內容 | 原始文件數 |', '|---|---|---:|']
    for group, (title, description) in GROUPS.items():
        root.append(f"| [{title} · {group}/]({group}/README.md) | {description} | {sum(r['group']==group for r in records)} |")
    root += ['', '操作手順與文獻主檔留在 docs 根目錄，分別列入「操作與導讀」「方法與文獻」索引，沒有複製第二份。', '',
             '## 怎麼判斷文件是否適用', '',
             '- 目前的 UI 操作以操作手順、部署使用指南的最新章節為起點。',
             '- 設計與計畫不等於已完成功能；研究候選不等於已採用方法。',
             '- 舊版全棧啟動手冊不等於目前 8051 產品入口；演算法導讀主要涵蓋 raw-X。',
             '- 歷史審查的問題數、開發日誌的測試數，僅代表紀錄當時。本次整理沒有重新認證科學結論。',
             '- 架構心智圖是 2026-07 快照；backlog 已註明完成或被取代；搜尋結果會揭露這些限制。', '',
             '## 新增與維護文件', '',
             '1. 依用途放入對應資料夾；日誌沿用 `devlog/YYYY-MM-DD.md`。',
             '2. 使用相對 Markdown 連結；不要複製同一份操作或規格到多個位置。',
             '3. 在專案根目錄執行 `.\\.venv\\Scripts\\python.exe tools/build_docs_index.py`，更新搜尋頁與分類索引。',
             '4. 執行 `.\\.venv\\Scripts\\python.exe tools/build_docs_index.py --check` 檢查索引是否與來源一致。', '',
             '主程式不依賴搜尋頁。`operator_manual.html` 與 `literature_crossref.md` 是保留的穩定入口。', '',
             '## 專案根目錄的入口', '',
             '[專案 README](../README.md) · [AGENTS 專案規範](../AGENTS.md) · [CLAUDE 專案規範](../CLAUDE.md)', '',
             '這三份文件維持在根目錄，供啟動與開發工具辨識。根目錄原本的稽核 HTML 已集中至 [審查資料夾](audits/health_index_audit.html)。', '']
    result[DOCS / 'README.md'] = '\n'.join(root)
    template = (ROOT / 'tools' / 'docs_index_template.html').read_text(encoding='utf-8')
    # Escaping < prevents document text from closing this inert JSON script block.
    data = json.dumps(records, ensure_ascii=False).replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
    result[DOCS / 'index.html'] = template.replace('@@RECORDS@@', data)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Fail if generated indexes are stale; do not write.')
    args = parser.parse_args()
    records = collect()
    generated = indexes(records)
    stale = []
    for path, value in generated.items():
        if args.check:
            # 與下方實際寫入同一把尺（逐位元組，含換行）：CRLF 的產出檔要報過期，不能因讀檔時換行被統一而判成最新
            if not path.exists() or path.read_bytes() != value.encode('utf-8'):
                stale.append(path.relative_to(ROOT).as_posix())
        elif not path.exists() or path.read_bytes() != value.encode('utf-8'):
            # 內容沒變就不寫（不動修改時間）；要寫時固定 LF（.gitattributes 規定 LF，Windows 預設會寫成 CRLF）
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(value, encoding='utf-8', newline='\n')
    if stale:
        raise SystemExit('Stale indexes: ' + ', '.join(stale))
    print(f'{len(records)} documents; {len(generated)} indexes ' + ('verified' if args.check else 'generated'))


if __name__ == '__main__':
    main()
