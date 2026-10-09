# 主代理補充（2026-10-08）：design_final3.md 獨立核對後的裁定，優先於 design_final3 不同之處
核對結果：C:\Users\Asus\.claude\projects\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\subagents\workflows\wf_c42a8e1d-6e2\journal.jsonl（check3 的 gaps；計算腳本在 verify_final3\）。

1. 單調化（§2.4-3，n ≥ M 才寫「乾淨回來了」）：**保留**（主代理裁定：比 Q-R7 更保守、避免資料長大時畫面在「乾淨」與「沒看到」之間來回跳）。但 verdict_text 要加一種句型：n < M 且當下估計 Y ≤ 5% 時，寫「目前估計約 Y%，但這個模型允許的單次超標數會在之後的時段跳階、估計會回升；保守起見至少要 M 個時段才寫『乾淨回來了』」，不得用通用的「所以不能說乾淨」（否則與 §8.1 註腳「5% 以下」矛盾）。T-R8a 的 8/10、n＝9 改斷言這一句。此項列入 devlog「主代理裁定、未經使用者逐字確認」。
2. reentry.watch 的歸屬：watch 函式本體放 **A1**（含 no_training_rows 時回 None 與 T-R4b(1)）；C1 只做 _score_current／assets_overview 的接線與 T-R23a。§10 依此改寫一致。
3. 名稱口徑：acceptance groups 的 single 是「單窗超標比例（含連續超標的時段）」，§2.1、§8.1、T-R18、evidence_of docstring 與畫面句子一律用此名稱或註明口徑；不另算「不含持續告警」的數字。
4. §0-3 改為「每段 10 窗、驗收 9/10 以上的整段建模（8 組 10/10、1 組 9/10）」。
5. Q-R2 只因停機的回來段：§5.2 首頁觀察提示加只因停機的句型（例「停機後回來觀察中：資料中斷 3 小時（本線停機門檻 240 分鐘），09:00 起…」），中文由 reentry.py 產生；T-R23a 加只因停機的一例。
6. T-R6 比照 T-R5b：registry.register("_tr6_notruth", builder, overwrite=True)，builder 用 dataclasses.replace 換掉遮罩，fixture 結束時 registry._BUILDERS.pop；模型照舊用 synthetic 種子 1 建立。
7. design_final3 §13 第 6–8 點（"drift" 鍵在各建模路徑是否都有、fpr_lower95 用於偵測率、沒有產品欄的路徑、T-R27 在 synthetic 種子 5 是否成立）：A1／D 的 implementer 必須先用實測確認（寫成測試或在完成報告附實測輸出）；不成立就停下回報，不得自行改規則。
