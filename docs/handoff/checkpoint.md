# 目前停在哪裡（checkpoint）

> 每完成一批、或本週用量達 95% 時改寫本檔。接手者先讀本檔，再以 `git log` 核對。

- **更新時間**：2026-10-14（台灣時間）
- **更新者**：Claude
- **當時本週用量**：10%（2026-10-13 重置；下次重置 2026-10-20 20:00 台灣時間）
- **分支**：`fix/p0-2026-10`（未上傳）
- **最新程式 commit**：171156b（P1-UI-L3）；本檔之後的 commit 只有文件
- 2026-10-11 用量達 94% 時停止實作、改寫實作規格；寫到第一波一半時本週用量用完（UI-L2、P1-6 B、UI-G4、17a 已審定稿，UI-L3、UI-L4、P1-6 C2 未寫）。2026-10-14 用量重置後 Claude 恢復實作，下次達 95% 時再替剩下的批次補規格。

## 工作樹狀態（若本檔沒有再更新就中斷，照這裡判斷）

- **UI-L4 實作中**（沒有規格，照 `next_batches.md`＋設計 `designs/p1/uiflow_design_final.md` §2.7、§8.8；Claude 背景工作流程）。若本檔沒有再更新就中斷，工作樹裡 frontend／src／tests 未 commit 的改動是半成品：先看 `git diff`，判斷要接著做還是 `git checkout -- <那些檔>` 後重做（不要直接 commit）。
- P3 第一波設計（P3-1、P3-7、P3-9、P3-10）已完成（`designs/p3/`）；使用者選擇紀錄已完成（`docs/design/user_choices.md`）。
- 全套測試基線：1775 passed（171156b）。
- 新測試原則（使用者 2026-10-14）：不寫與既有測試重複的測試；實作與驗證只跑受影響的測試，commit 前跑一次全套（`batch_protocol.md` §1、§3）。

## 已完成到哪裡

- P0 全部、P1 自動監控 8 批（M1–M7、4b）、P1-0 每線停機門檻、P1-6 A1、P1-UI-F0（2991f1c）、P1-6 A3（39d5cc8）、P1-6 D（319fb07）、P1-UI-G3（cb5b211）、P1-6 C1（aa03050）、P1-6 A2（ad840fe）、P1-UI-G2（22edeb2）、P1-UI-G1（2849882）、P1-UI-L1（9fb2a81）、P1-UI-L2（71f296e）、P1-UI-L3（171156b）。
- P2：設計完成（`designs/p2/design_final.md` 第二版定稿），**尚未實作**；13 題已裁決（2026-10-14：全部照建議）。

## Codex 從哪裡開始

1. 照 `README.md` §0 核對 git 與使用者資料。
2. 下一批是 `README.md` §2.2 第一個 ⬜（UI-L4 進行中則接著做或重做 UI-L4）。**有 `specs/` 規格就照規格做**；沒有規格的批次照 `next_batches.md`＋設計章節，動工前先補規格。
3. 順序：UI-L4 → UI-G4 → UI-G4b（先設計）→ P1-6 B → P1-6 C2 → UI-G5a → UI-G5b → 17a 補測試與小修 → UI-W → 清理 → T7（T7 先設計）→ P2（13 題已裁決照建議；照 `README.md` §2.3 順序，動工前補規格）。

## 等使用者的事

- P3 第一波設計的 16 題（`pending_decisions.md` D）：決定前 P3 不動工；不擋 P1。
- IT 的 API 規格、11 月 Windows AD、真實資料（`pending_decisions.md` B）。
