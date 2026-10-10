# 目前停在哪裡（checkpoint）

> 每完成一批、或本週用量達 95% 時改寫本檔。接手者先讀本檔，再以 `git log` 核對。

- **更新時間**：2026-10-10（台灣時間）
- **更新者**：Claude
- **當時本週用量**：87%（Claude Max「Weekly · all models」；下次重置 2026-10-13 20:00 台灣時間）
- **分支**：`fix/p0-2026-10`（未上傳）
- **最新程式 commit**：ad840fe（P1-6 A2）；本檔之後的 commit 只有文件
- **工作樹**：P1-6 C1 實作中（Claude 背景工作流程）。若本檔沒有再更新就中斷，工作樹裡未 commit 的改動是半成品：先看 `git diff`，判斷要接著做還是 `git checkout -- .` 後重做（不要直接 commit）

## 已完成到哪裡

- P0 全部、P1 自動監控 8 批（M1–M7、4b）、P1-0 每線停機門檻、P1-6 A1、P1-UI-F0（2991f1c）、P1-6 A2（ad840fe）、P1-UI-G2（22edeb2）、P1-UI-G1（2849882）。
- P2：設計完成（`designs/p2/design_final.md` 第二版定稿），**尚未實作**；13 題等使用者決定。

## 下一批

- **P1-6 C1 首頁「換線回來觀察中」**（🟨 進行中；`README.md` §2.2 第 5 列；設計 `designs/p1/reentry_design_final3.md` §10 C1、§5.2＋`reentry_addendum.md`）。
- 之後依 `README.md` §2.2 順序：UI-G3 → P1-6 D → P1-6 A3 → UI-L1 → …

## 等使用者的事

- P2 的 13 題（`pending_decisions.md` A）：P2 動工前要先問。
- IT 的 API 規格、11 月 Windows AD、真實資料（`pending_decisions.md` B）。
