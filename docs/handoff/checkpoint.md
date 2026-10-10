# 目前停在哪裡（checkpoint）

> 每完成一批、或本週用量達 95% 時改寫本檔。接手者先讀本檔，再以 `git log` 核對。

- **更新時間**：2026-10-10（台灣時間）
- **更新者**：Claude
- **當時本週用量**：82%（Claude Max「Weekly · all models」；下次重置 2026-10-13 20:00 台灣時間）
- **分支**：`fix/p0-2026-10`（未上傳）
- **最新 commit**：見 `git log -1`（本檔隨「P1-UI-F0＋交接資料第二版」一起 commit）
- **工作樹**：乾淨（沒有未完成的改動，`docs/handoff/wip/` 不存在）

## 已完成到哪裡

- P0 全部、P1 自動監控 8 批（M1–M7、4b）、P1-0 每線停機門檻、P1-6 A1、P1-UI-F0。
- P2：設計完成（`designs/p2/design_final.md` 第二版定稿），**尚未實作**；13 題等使用者決定。

## 下一批

- **P1 UI-G1 全站共用元件**（`README.md` §2.2 第 2 列；設計 `designs/p1/uiflow_design_final.md` §1.1–§1.4、§9 G1；使用者裁決 Q1 已有答案）。
- 之後依 `README.md` §2.2 順序：UI-G2 → P1-6 A2 → P1-6 C1 → UI-G3 → …

## 等使用者的事

- P2 的 13 題（`pending_decisions.md` A）：P2 動工前要先問。
- IT 的 API 規格、11 月 Windows AD、真實資料（`pending_decisions.md` B）。
