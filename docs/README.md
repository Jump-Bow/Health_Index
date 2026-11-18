# 文件總覽

**不知道檔名時，先開 [全文搜尋與原文預覽](index.html)。** 可離線使用，不需要啟動 Python 或網站。

## 依你要做的事開始

| 想完成的事 | 先讀這一份 |
|---|---|
| 日常看盤、處理告警、了解各入口 | [操作手順](operator_manual.html) |
| 啟動目前 8051 介面、建模與保存 | [部署使用指南 §2](guides/deploy_guide.md#2-ui-啟動頁面入口與操作) |
| 了解目前畫面的功能分工 | [前端設計指南最上方新版章節](design/frontend_design_guide.md) |
| 了解批次建模的資料與方法 | [batch-AVM 設計](design/batch_avm_design.md)（設計與落地註記並列） |
| 想用另一批資料、重訓或更換模型 | [資料與模型生命週期](design/data_model_lifecycle.md)（匯入、候選、工程驗證及離線啟用／回退已提供；現場效能待驗收） |
| 查核引用來源 | [文獻主檔](literature_crossref.md) |
| 原開發者想知道從原版到現在改了什麼、架構怎麼變、後面計畫 | [修改說明（簡易版）](changes/summary.html)，各項可跳到[詳細版](changes/details.html) |
| 接手 P0／P1／P2 修改計畫（剩下的批次、每批做法、使用者裁決、各項定稿設計） | [交接說明](handoff/README.md) |

## 分類目錄

| 資料夾 | 內容 | 原始文件數 |
|---|---|---:|
| [操作與導讀 · guides/](guides/README.md) | 先讀操作手順與部署使用指南；啟動手冊已改為轉址頁（舊 :8050 畫面已退場），演算法導讀只涵蓋 raw-X。 | 8 |
| [需求與設計 · design/](design/README.md) | 需求、功能、批次模型、UI、版本管理與決策。設計文件不等於功能已全部完成。 | 9 |
| [計畫與路線 · plans/](plans/README.md) | 保留各階段的規劃與完成註記；不能直接當作今天尚未完成的待辦。 | 4 |
| [方法與文獻 · research/](research/README.md) | 指標、資料集、分段與方法調查；引用真偽以文獻主檔為準，候選方法不等於已採用。 | 9 |
| [審查與驗證 · audits/](audits/README.md) | 不同時期的審查、對帳與重現證據；問題數及測試結果只代表紀錄當時。 | 11 |
| [開發日誌 · devlog/](devlog/README.md) | 按日期追蹤修改、驗證與限制，較新的紀錄排在前面。 | 41 |
| [修改說明 · changes/](changes/README.md) | 給原開發者：從原版（2026-09-26）到目前的修改總整理，簡易版與詳細版互相連結；數字與狀態以撰寫當時為準。 | 2 |

操作手順與文獻主檔留在 docs 根目錄，分別列入「操作與導讀」「方法與文獻」索引，沒有複製第二份。

## 怎麼判斷文件是否適用

- 目前的 UI 操作以操作手順、部署使用指南的最新章節為起點。
- 設計與計畫不等於已完成功能；研究候選不等於已採用方法。
- 舊版全棧啟動手冊不等於目前 8051 產品入口；演算法導讀主要涵蓋 raw-X。
- 歷史審查的問題數、開發日誌的測試數，僅代表紀錄當時。本次整理沒有重新認證科學結論。
- 架構心智圖是 2026-07 快照；backlog 已註明完成或被取代；搜尋結果會揭露這些限制。

## 新增與維護文件

1. 依用途放入對應資料夾；日誌沿用 `devlog/YYYY-MM-DD.md`。
2. 使用相對 Markdown 連結；不要複製同一份操作或規格到多個位置。
3. 在專案根目錄執行 `.\.venv\Scripts\python.exe tools/build_docs_index.py`，更新搜尋頁與分類索引。
4. 執行 `.\.venv\Scripts\python.exe tools/build_docs_index.py --check` 檢查索引是否與來源一致。

主程式不依賴搜尋頁。`operator_manual.html` 與 `literature_crossref.md` 是保留的穩定入口。

## 專案根目錄的入口

[專案 README](../README.md) · [AGENTS 專案規範](../AGENTS.md) · [CLAUDE 專案規範](../CLAUDE.md)

這三份文件維持在根目錄，供啟動與開發工具辨識。根目錄原本的稽核 HTML 已集中至 [審查資料夾](audits/health_index_audit.html)。
