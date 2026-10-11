# 目前停在哪裡（checkpoint）

> 每完成一批、或本週用量達 95% 時改寫本檔。接手者先讀本檔，再以 `git log` 核對。

- **更新時間**：2026-10-11（台灣時間）
- **更新者**：Claude
- **當時本週用量**：94%（Claude Max「Weekly · all models」；下次重置 2026-10-13 20:00 台灣時間）
- **分支**：`fix/p0-2026-10`（未上傳）
- **最新程式 commit**：9fb2a81（P1-UI-L1）；本檔之後的 commit 只有文件與規格
- **Claude 已停止實作新批次**（使用者 2026-10-11 指示：用量達 95% 時改寫各批「實作規格」，讓 Codex 照規劃執行、不產生不同架構；94% 時已不再開新批）。

## 工作樹狀態（若本檔沒有再更新就中斷，照這裡判斷）

- 程式沒有未 commit 的改動（P1-UI-L1 已 commit：9fb2a81，主代理重跑 1701 passed、mypy 淨新增 0）。
- **實作規格撰寫中**：`docs/handoff/specs/`。狀態表在 `specs/README.md`；表上標「已審」的才是定稿，其餘檔案若存在是草稿（照 `specs/README.md` 規則：草稿要先補審查才能照做）。

## 已完成到哪裡

- P0 全部、P1 自動監控 8 批（M1–M7、4b）、P1-0 每線停機門檻、P1-6 A1、P1-UI-F0（2991f1c）、P1-6 A3（39d5cc8）、P1-6 D（319fb07）、P1-UI-G3（cb5b211）、P1-6 C1（aa03050）、P1-6 A2（ad840fe）、P1-UI-G2（22edeb2）、P1-UI-G1（2849882）、P1-UI-L1（9fb2a81）。
- P2：設計完成（`designs/p2/design_final.md` 第二版定稿），**尚未實作**；13 題等使用者決定。

## Codex 從哪裡開始

1. 照 `README.md` §0 核對 git 與使用者資料。
2. 下一批是 `README.md` §2.2 第一個 ⬜：UI-L2（網址與分頁）。**有 `specs/` 規格就照規格做**；沒有規格的批次照 `next_batches.md`＋設計章節，動工前先補規格。
3. 順序：UI-L2 → UI-L3 → UI-L4 → UI-G4 → P1-6 B → P1-6 C2 → UI-G5a → UI-G5b → 17a 補測試與小修 → UI-W → 清理 → T7（T7 先設計）→ P2（先問 `pending_decisions.md` A 的 13 題，再寫規格）。

## 等使用者的事

- P2 的 13 題（`pending_decisions.md` A）：P2 動工前要先問。
- IT 的 API 規格、11 月 Windows AD、真實資料（`pending_decisions.md` B）。
