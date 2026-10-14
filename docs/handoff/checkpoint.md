# 目前停在哪裡（checkpoint）

> 每完成一批、或本週用量達 80% 時改寫本檔（2026-10-14 前是 95%）。接手者先讀本檔，再以 `git log` 核對。

- **更新時間**：2026-10-14（台灣時間）
- **更新者**：Claude
- **當時本週用量**：11%（2026-10-13 重置；下次重置 2026-10-20 20:00 台灣時間）
- **分支**：`fix/p0-2026-10`；**已上傳到私有專案 Jump-Bow/Health_Index**（2026-10-14 使用者指示；`main` 與 `fix/p0-2026-10` 同步推送，之後每批 commit 後補推；公開的 jerry88277/Health_Index 不推）
- **最新程式 commit**：3d0e7ea（13a UI-G4b）；本檔之後的 commit 只有文件
- 2026-10-11 用量達 94% 時停止實作、改寫實作規格；寫到第一波一半時本週用量用完（UI-L2、P1-6 B、UI-G4、17a 已審定稿，UI-L3、UI-L4、P1-6 C2 未寫）。2026-10-14 用量重置後 Claude 恢復實作，下次達 95% 時再替剩下的批次補規格。

## 工作樹狀態（若本檔沒有再更新就中斷，照這裡判斷）

- **P1-6 C2 實作中**（無規格，照 `next_batches.md`＋`designs/p1/reentry_design_final3.md` §5.2、§10 C2）。第三波設計 6 份已完成（4a664cb）；15 題待使用者決定（`pending_decisions.md` G），決定前那些批次不動工。若本檔沒有再更新就中斷，工作樹裡 frontend／src／tests 未 commit 的改動是半成品：先看 `git diff`，判斷要接著做還是 `git checkout -- <那些檔>` 後重做（不要直接 commit）。
- P3 第一波設計（P3-1、P3-7、P3-9、P3-10）已完成（`designs/p3/`）；使用者選擇紀錄已完成（`docs/design/user_choices.md`）。
- 全套測試基線：1851 passed（3d0e7ea）。
- 新測試原則（使用者 2026-10-14）：不寫與既有測試重複的測試；實作與驗證只跑受影響的測試，commit 前跑一次全套（`batch_protocol.md` §1、§3）。

## 已完成到哪裡

- P0 全部、P1 自動監控 8 批（M1–M7、4b）、P1-0 每線停機門檻、P1-6 A1、P1-UI-F0（2991f1c）、P1-6 A3（39d5cc8）、P1-6 D（319fb07）、P1-UI-G3（cb5b211）、P1-6 C1（aa03050）、P1-6 A2（ad840fe）、P1-UI-G2（22edeb2）、P1-UI-G1（2849882）、P1-UI-L1（9fb2a81）、P1-UI-L2（71f296e）、P1-UI-L3（171156b）、P1-UI-L4（7cf90bc）、P1-UI-G4（2bb828e）、P1-6 B（e6e693b）、13a UI-G4b（3d0e7ea）。
- P2：設計完成（`designs/p2/design_final.md` 第二版定稿），**尚未實作**；13 題已裁決（2026-10-14：全部照建議）。

## Codex 從哪裡開始

1. 照 `README.md` §0 核對 git 與使用者資料。
2. 下一批是 `README.md` §2.2 第一個 ⬜（P1-6 C2 進行中則接著做或重做）。**有 `specs/` 規格就照規格做**；沒有規格的批次照 `next_batches.md`＋設計章節，動工前先補規格。
3. 順序：P1-6 C2 → P3-9-1 → R0.4.1-a → UI-G5a → UI-G5b → 17a 補測試與小修 → P3-7-a → R2.2.4-a → R2.3.1 → UI-W → 清理 → T7（先設計）→ P3-9-2 → R0.4.1-b → R1.1.2.3-a、-b → R2.2.4-b、-c → P2（照 `README.md` §2.3）→ P3（照 §2.4）。

## 等使用者的事

- 第三波設計 15 題（`pending_decisions.md` G；其中 P3-1-f 的 Q-f0「真實產線用建模精靈還是套用」、R1.1.1.2-Q3「卡值或故障時整條線灰色」最好由使用者親自決定）。
- IT 的 API 規格、11 月 Windows AD、真實資料（`pending_decisions.md` B）。
- API 取數方式（定時拉取或其他）：等 IT 回覆規格時一併決定（`pending_decisions.md` B）。
