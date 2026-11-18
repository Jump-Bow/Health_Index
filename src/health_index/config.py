"""單一超參數真相（Health_Index）。

所有偵測器/前處理的超參集中於此（紅隊 D1：單一 config 治理）。
- 預設值多為起手值，將於 M1 後在 TEP ground-truth 上掃描定值；標『勿動除非…』。
- 含 RNG 者一律經 ``random_state``，確保可重現（NFR-1/5）。
- 固定 seed＝可重現，**不等於**統計確定性（紅隊 H7）：permutation/CP 的 p-value 仍有
  蒙地卡羅變異，需以容忍帶斷言（見 tests），且優先採解析門檻。

不變式：所有欄位皆為純量超參，不在此放資料或模型物件。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    """五維度判斷鏈的全域超參（frozen，避免執行期被偷改）。"""

    # --- 全域可重現 ---
    random_state: int = 42  # 所有 RNG（permutation/CP/FastMCD）共用；勿動除非做 seed 敏感度分析

    # --- L1 資料品質 ---
    mcd_support_fraction: float = 0.75   # FastMCD 子集比例；勿動除非高污染率
    dqi_x_threshold_factor: float = 3.0  # DQI_x 門檻 = factor × MCD-support 內 90% trimmed mean
                                         # （刻意以 in-sample≈LOO 取代 AVM 原文 LOO，見 dqi_x.py docstring）

    # --- L1/L4 高維／規模穩健（桶3）---
    hd_min_n_over_p: float = 2.0     # n < 此×p → L1 啟動 PCA-score 預降維（MinCovDet 在 p≫n 靜默回奇異
                                     # 協方差、cond 爆、汙染 DQI_x 距離且不 raise，Rule 12 靜默失敗）
    hd_reduce_max_frac: float = 0.4  # 預降維維度 r ≤ floor(此×n)，確保降維後 n>2r、MCD 在 score 空間仍有效
    hd_rank_rtol: float = 1e-9       # 有效數值秩容差：特徵值 > 此×max 才算真實方向（L4 截斷近零 noise 維，
                                     # 免 per-component KS 在任意方向檢定並把 Bonferroni ×p 過度膨脹）

    # --- 前處理：分段/對齊 ---
    ssd_penalty: float = 10.0     # ruptures PELT penalty；須 TEP 掃描定值，勿硬信此預設
    transition_width: int = 10    # 換線/維修後 settling 段長度（排除於 golden-A baseline）
    cpd_min_size: int = 12        # ruptures 變點偵測最小段長（取代硬編 magic；紅隊建議）
    golden_auto_min_frac: float = 0.12  # 桶4b golden='auto' 候選段最小長度佔比（變點切段後濾過短段）
    golden_auto_ramp_max: float = 0.5   # 桶4b golden='auto' 段內 ramp 上限（標準化空間每特徵跨段漂移均值）：
                                        # 超過＝段內非平穩(暫態/漸變)，不可當乾淨基準（紅隊 A：scoring 不可靠，改最早平穩段）
    y_max_lag: int = 10           # X→Y 延遲估計搜尋上限（步）
    x_lag_order: int = 2          # DPCA 時間落後階數；過大惡化 n/p（紅隊 H5）

    # --- 特徵建構層（混合疊加；可解釋視圖，非偵測器）---
    seg_method: str = "trim"      # 段定義：trim（預設零調參）| ssd（PELT-on-raw）| wavelet（PELT-on-HF-energy）
    seg_trim_head: int = 10       # trim：丟頭樣本數（暫態 settling）
    seg_trim_tail: int = 10       # trim：丟尾樣本數
    seg_min_len: int = 20         # pseudo-run 最小長度（納入閘；短於此不成段）
    seg_min_obs_factor: float = 1.0  # 統計可靠閘：段內樣本須 ≥ factor·p 才算偏離 z（類比 min_samples_per_dim，與 seg_min_len 分離）
    seg_statistics: tuple = ("mean", "std", "min", "max", "range", "median")  # 6 統計；count→段級 metadata；mode 連續退化不提供
    seg_wavelet: str = "db4"      # wavelet 模式母小波（高頻細節能量→PELT 切點，抓振盪/高頻暫態）
    # ssd/wavelet 切點後皆復用 ssd_penalty/golden_auto_ramp_max/cpd_min_size 穩態準則（不另造門檻，紅隊 B5）

    # --- L2 MSPC ---
    pca_var_explained: float = 0.90  # 保留主成分的累積變異比例
    mspc_alpha: float = 0.01         # T²/SPE 控制限顯著水準
    min_samples_per_dim: int = 10    # 硬 gate：n ≥ factor·p(l+1)，不足退靜態 PCA（紅隊 H5）

    # --- L3 軟測量/可信度 ---
    cp_alpha: float = 0.10        # Conformal 風險預算（目標覆蓋率 1−α）
    cp_min_calibration: int = 200  # split-CP 上線最小 calibration 樣本；不足走 GSI/ICAD（紅隊 H1）
    pls_components: int = 5       # PLS 軟測量潛在成分數（上限，實際 cap 至 min(p, n_obs−1)）；軟測量潛因子
    soft_sensor_pls_min_features: int = 30   # X 維 > 此 → 選 PLS（共線/高維，GPR RBF 退化、O(n³) 貴）
    soft_sensor_pls_min_samples: int = 1000  # 觀測 > 此 → 選 PLS（GPR O(n³) 不可擴展）；否則 GPR（小資料非線性友善）
    # CV+/jackknife+：golden 單 campaign n<cp_min_calibration=200 時 split-CP 退回 GSI，改用 CV+
    # （每點 both fit both 校準）。理論最壞覆蓋底線依建模筆數 n 與折數 K（Theorem 4，`conformal_cv.coverage_floor`；
    # K 折比 1−2α 低，例：K=5、n=40 約 0.654；只有 K=n 的 jackknife+ 才是 ≥1−2α），非 split-CP 的 ≥1−α，
    # 誠實標（紅隊 A11；2026-11 AF1 更正）。
    cv_plus_folds: int = 5        # CV+ 折數 K（n_folds≥n → jackknife+ 逐一 LOO）
    cv_plus_min_obs: int = 20     # CV+ 上線最小觀測數（**獨立於 cp_min_calibration**；小 n 修法自有門檻）

    # --- Y 健康融合（桶2b）：映射健康 ⊕ 分布健康 → 單一 0–1 ---
    y_map_scale: float = 1.0     # 映射健康 exp 衰減尺度：殘差/可信帶 比超 1 的均值越大→映射越不健康
    y_map_min_obs: int = 5       # 映射健康最少 Y 觀測數（不足回 None，誠實標不可算非靜默 0）
    y_fusion_weights: tuple = (1.0, 1.0)  # (映射健康, 分布健康) 融合權重；分布健康僅多維品質有
    y_flag_threshold: float = 0.5  # 任一 Y 健康分量 < 此 → y_flagged（安全網，類比 X 側 hard-gate；
                                   # 抓分量塌陷如換產品 dist→0，即使融合均值被另一分量稀釋未過閾）
    y_trend_z_max: float = 3.0   # 增量8：預測品質 Ŷ 窗均值相對 golden Ŷ 的水準漂移（golden-σ 單位）超此→品質飄移旗標（3σ SPC）
    y_extrap_confidence_min: float = 0.6  # 紅隊 A13：窗 confidence（域相似度）< 此 → X 離建模域＝GPR 外推（Ŷ→prior mean、z 縮小不可信為健康）→ 標 yhat_drift_reliable=False

    # --- G1 純 Y-vs-歷史監控（獨立輕量模組，CLAUDE.md Rule 2 明載例外；獨立於 X 與 CL spec）---
    g1_min_golden: int = 20    # 歷史 Y 最少筆數（不足 fail loud，不假評）
    g1_cusum_k: float = 0.5    # CUSUM allowance（σ 單位；偵測 ~1σ 漂移標準取 δ/2）
    g1_cusum_h: float = 5.0    # CUSUM 決策區間（σ 單位）；ARL 正式治理隨驗收指標階段（使用者定調暫緩）
    g1_h_margin: float = 1.5   # h 經驗下限倍數：歷史 Y 自跑 CUSUM 之 max(C±)×此值（吸收 MADσ 抽樣誤差，
                               # 否則 σ 低估 ~10% 就會讓平穩 Y 隨機走破 h——RED 實測；比照 MSPC 經驗控制限）
    g1_ks_window: int = 5      # 分布層滑窗筆數（使用者定案 3–5 筆）
    g1_ks_alpha: float = 0.01  # 滑窗 KS 顯著水準（滑動多重比較未校正→取保守值；正式校準隨驗收指標）
    g1_ks_persistence: int = 2  # KS 層持續性：連續 k 窗顯著才報警（濾滑窗多重比較偶發，比照 drift_persistence_k）

    # --- L4 漂移 ---
    drift_window: int = 60          # 漂移偵測窗大小（與檢定力下限相關，AC-2）
    ks_alpha: float = 0.01          # KS first-pass 顯著水準（廉價 1D 哨兵）
    mmd_bandwidth: float = 1.0      # MMD RBF bandwidth；或改 MMDAgg kernel set
    sinkhorn_eps: float = 0.1       # Sinkhorn 熵正則 ε；小→保 OT 幾何但貴/樣本需求大（紅隊 F2）
    perm_B: int = 200               # permutation 重抽次數（影響 p-value 解析度 1/(B+1)）
    w_null_reps: int = 50           # Wasserstein 量級 null 的重抽次數（紅隊建議 ≥50）
    drift_block_z: float = 1.96     # L4 block-bootstrap 區塊長度估計的自相關顯著帶（PC1 ρ<z/√n→iid）；
                                    # iid 資料 → 區塊長度 1（統計等價向後相容，≈95% 走 iid 路徑）；
                                    # 強自相關（連續 TEP）→ >1 加寬 null
    drift_persistence_k: int = 2    # 連續 k 窗超標才告警，濾單點 outlier（預留，M9 接線；M6 未使用）

    # --- L5 批次軌跡 DTW（B4）---
    dtw_resample_len: int = 100   # 批次軌跡降採樣固定點數（控 O(n²) 成本，Rule 6；FastDTW 替身）
    dtw_band: float = 0.15        # Sakoe-Chiba band 比例（限 warping、再降成本）
    dtw_threshold_k: float = 2.0  # 偏移門檻 = 參考批 LOO 距離 mean + k·std（k=2 ≈ 5% 正常 FPR）

    # --- 融合/決策 ---
    fusion_severity_scale: float = 3.0  # P1：L1/L2 per-sample 標準化嚴重度 z → 健康 exp(-z/scale) 的衰減尺度；
                                        # z=3（偏離 golden 3σ）→ 健康≈0.37；取代原「超限比例」之飽和（弱飄移漏報）
    drift_scale: float = 5.0          # L4 Wasserstein z → 健康子分數的衰減尺度（exp(-z/scale)）；TEP 校準
    hi_alarm_threshold: float = 0.6   # Health Index 告警門檻（< 即告警）；須 TEP 校準
    fusion_weights: tuple = (1.0, 2.0, 1.0)  # (L1, L2, L4) 融合權重；L2 為隱性飄移主訊號加重；M9 校準
    fwer_method: str = "holm"   # 多重比較校正法標記；B3 的 _holm_reject **硬編 Holm**（未依此欄 dispatch），
                                # 其他方法（Hochberg/BH）待擴充——此欄目前僅文件性，勿誤以為可切換
    fwer_alpha: float = 0.05    # AC-6 族系錯誤率（FWER）目標水準；golden-A 誤報率須 ≤ 此值（B3）
    fwer_n_boot: int = 200      # L1/L2 窗級 p-value 的 golden bootstrap null 重抽次數（解析度 1/(B+1)）

    # --- 以化驗切批（2026-10 AF2，施工圖 W3a；設計 §2.3、§2.11；全部暫定，畫面標「暫定」）---
    lab_cadence_minutes: float = 1440.0   # 例行間隔的後備值（畫面預設改由 routine_overview 的建議帶入）
    lab_extent: str = "fixed"             # 批的範圍：'fixed'＝化驗前固定 N 小時；'between'＝兩次例行化驗之間（使用者 2026-10-31 晚間）
    lab_window_minutes: float = 1440.0    # 'fixed' 的每批長度。目前 default_rule 用例行間隔當批長（W3a §4.1），這個欄位由 AF3 決定怎麼用
    lab_delay_minutes: float = 0.0        # 製程到取樣的延遲（可能 4～8 小時，未確認；預設 0）
    lab_routine_tol_frac: float = 1 / 6   # 例行時刻 ± 例行間隔 × 這個比例內才可能是例行（24 h → ±4 h）
    lab_phase_trailing_periods: int = 30  # 估例行時刻用前幾個時段
    lab_phase_min_n: int = 5              # 少於這幾筆就改用最近的 lab_phase_recent_n 筆
    lab_phase_recent_n: int = 10
    lab_two_peak_ratio: float = 0.8       # 第二個常見時刻達最高的 8 成就提醒
    lab_per_param_min: float = 0.9        # 每個參數至少幾成有效
    lab_min_steady: float = 0.9           # 至少幾成在穩態
    batch_valid_frac: float = 0.2         # 依時間最後幾成當驗證
    batch_valid_min: int = 10             # 驗證批少於這個數就不判斷預測力（設計 §2.5、§2.7、§2.11；2026-11 AF4 加，暫定）
    # --- 精靈第⑦關挑特徵（2026-11 AF5a；設計 §2.6、§2.11；全部暫定，畫面標「暫定」）---
    batch_interleave_gap_warn: float = 0.2  # 交錯切的 R² 比依時間 5 塊高出這麼多就警告「模型可能只認得是哪一段期間」（K10）
    rank_stable_min_abs_rho: float = 0.2    # 「穩定」：前後兩半、扣各段平均後的 |等級相關| 都要 ≥ 這個值（審查 A S5）
    rank_null_shifts: int = 19              # 「完全無關時」：化驗值整串循環平移幾次（每次多移 n/(這個值+1) 批）
    # --- 精靈第⑦關挑特徵完整版（2026-11 AF5b；設計 §2.6；全部暫定，畫面標「暫定」）---
    select_dup_min_abs_r: float = 0.999     # 前處理：兩兩 |相關| ≥ 這個值標「疑似重複」，自動挑選只留欄序在前的
    select_pca_max: int = 15                # PCA 代表參數最多幾個（主成分保留到累積變異 pca_var_explained）
    select_step_enter_p: float = 0.05       # 逐步迴歸：p 值小於這個才進來
    select_step_remove_p: float = 0.10      # 逐步迴歸：p 值大於這個就拿掉
    select_step_max: int = 10               # 逐步迴歸最多 min(這個值, 建模批數 ÷ select_step_batches_per_feature) 個
    select_step_batches_per_feature: int = 10
    select_pls_max: int = 10                # F2：第⑦關「成分迴歸（看化驗值）」那兩組（PLS）的成分數在 1～這個數裡挑（再限到指標數、會變的指標數、
                                            # 內層最少的建模批數 − 1）；只用建模用的批、依時間 5 塊（暫定）。只從 DEFAULT 讀——存好的模型帶的 config 沒有這個欄位
    recommend_rmse_frac: float = 0.9        # 推薦 (a)：依時間的 RMSE ≤ 兩個基準中較好者的這個倍數（K4）
    recommend_overlap_min: float = 0.5      # 推薦 (b)：資料驅動的組前後半挑到的參數重疊度至少這麼多
    recommend_block_wins_min: int = 4       # 推薦 (b)：固定組依時間 5 塊裡至少這麼多塊贏過兩個基準中較好的那個
    recommend_pls_default_max_ratio: float = 10.0   # F2（§12 第 1 題 (d)）：列入推薦的組裡沒有一組三條都符合時預設用「成分迴歸」；它依時間的
                                                    # RMSE 超過照舊規則那一組（照舊不推薦時「全部」）的這個倍數就照舊（暫定；擋算壞的情況，§11 第 12 件）
    select_gap_days_warn: float = 7.0       # 第⑦關：只有一段建模區間、建模用的批中間空檔 ≥ 這麼多天就提醒分開框（AF5b 擇定）
    # --- 精靈第⑧關依時間驗證（2026-11 AF6；設計 §2.7、§2.11；施工圖 W3b；全部暫定，畫面標「暫定」）---
    # 「贏」（誤差至少小 10%）讀上面的 recommend_rmse_frac：驗證批的 RMSE ≤ 基準的這個倍數才算贏（W3b §1.3 第 27 點、§3.1：和 AF5b
    # 推薦 (a) 是同一個判斷值，只留一個欄位，不另加 batch_skill_margin；改它會同時改第⑦關的推薦與第⑧關的結論）
    batch_skill_min_r2: float = 0.5       # 兩個基準都贏而且驗證 R² ≥ 這個值才寫「有預測力」（否則「有一點預測力」；沿用 P2 設計的暫定值）
    batch_valid_few: int = 20             # 驗證批 ≥ batch_valid_min 但少於這個數：結論旁寫「批數少，只能當參考」
    batch_valid_flag_frac: float = 0.2    # 畫面警語：正常的驗證批被標「製程指標超出建模範圍」超過這個比例就寫警語、卡 3 用紅色
                                          # （P2-B1 觸發門檻另外寫死在實驗腳本，不讀這裡；W3b §1.3 第 11 點）
    batch_g2_min_judged: int = 5          # 「製程與品質的關係有沒有變」可判斷的批少於這個數 → 寫「資料不足」、不用綠燈
    # --- F1（2026-11；試點回報 R-26、R-30 第 2 點；施工圖 specs/F1.md；全部暫定，畫面標「暫定」）---
    batch_skill_r2_floor: float = 0.0     # 兩個基準都贏還要驗證批的 R² 大於這個值，才寫「有預測力／有一點預測力」、才顯示預測值；
                                          # 第⑦關推薦 (a) 的「各塊自己比的 R²」用同一個值。不影響「製程與品質的關係有沒有變」做不做
                                          # （F-67：贏全期平均就做）。結論會記下當時的這個值（r2_floor）：改它只影響之後的驗證與推薦，
                                          # 已存的結論照存的時候的值顯示（同 batch_skill_min_r2、recommend_rmse_frac）；F1 之前存的（沒有
                                          # 記）照現在的值換算一次（F1 §11 第 5 件）。不要設成負的：R² > 0 才保證預測與化驗值正相關（§11
                                          # 第 1 件）。要比 batch_skill_min_r2 小 0.02 以上：「有一點預測力（驗證 R² r，< 0.5）」的 r 印兩位
                                          # 小數，兩個值差不到 0.02 時可能印不出在兩者之間的數（F1 §3.5 第 7 點、§10 第 26 點）。設成正的時，
                                          # R² 在 0 和這個值之間的新結論，成績下面不寫「整體偏高或偏低」「起伏比它猜對的部分大」兩句，
                                          # 相關不到 batch_dir_min_corr 時照寫「猜到的很少」（§11 第 3 件；預測幾乎是常數、驗證批太少時
                                          # 三句都不寫）
    batch_const_pred_sd_ratio: float = 0.05  # 預測值標準差 ÷ 化驗值標準差小於這個值 → 常數那一則「和化驗值的起伏比起來，模型預測幾乎是
                                             # 常數…」（R-30 第 2 點）；判的時候記下這個值（pred.const_max），畫面印存的（F1 §11 第 11 件）
    batch_dir_min_corr: float = 0.4       # 成績下面的原因句：R² 沒有大於那一份結論記的門檻、也不大於 0、預測與化驗值的相關至少這麼多時，
                                          # 寫「高低方向有抓到一部分」（再依起伏比分「整體偏高或偏低」與「起伏比它猜對的部分大」）；
                                          # 新結論而且相關不到這麼多時（R² 正負都一樣）寫「批與批之間的高低猜到的很少」（R-26；0.4 的
                                          # 理由見 F1 §2.7 s2、x3）。驗證批太少（too_few）、預測幾乎是常數（改寫常數那一則）、沒有 pred
                                          # （F1 之前存的）時三句都不寫（F1 §3.5 第 3 點 reason_line）。畫面當下才判、印現在的值（不存）
    # --- 批次兩項距離檢查的留出界限與離建模資料太遠（2026-11 P2-B1；P2 設計 §6.3、使用者 U9 (a)、2026-11-04 兩次 (a)；
    #     施工圖 P2-B1 第 2.1 版；附錄 F-37）---
    batch_heldout_folds: int = 20            # 留出界限（SPE、T²）：建模用的批分 min(批數, 這個值) 份輪流留出；以化驗切批（cv_fold_mode
                                             # ＝"time_block"）用依時間的連續塊（validation.time_folds），其他第 i 批在第 i % K 份
    batch_heldout_min_golden: int = 5        # 建模批少於這個數 → 關係檢查（SPE）不適用、T² 照舊用建模批自己的界限
    batch_spe_outlier_median_ratio: float = 20.0  # 留出值比全部建模批的中位數大這麼多倍的批不拿來定界限（最多 floor(n/4) 批；U9 (a)）；
                                                  # T² 沿用：SPE 排除的批 T² 也不拿來定，T² 自己照同一條規則另判
    batch_limit_warn_gap: float = 3.0        # 界限 ÷（剩下的值由大到小排、界限之後隔一個的那個值）≥ 這個值 → 第⑦關橘字「界限主要由少數幾批
                                             # 撐起」（只提示；n < 100 時就是 ÷ 第 3 大。第 1 版的 batch_spe_limit_warn_ratio＝8〔÷ 中位數〕在低維時
                                             # 一直亮、第 2 版的 ÷ 次大 2.5 會被兩批離群批遮蔽，施工圖 §1.4 第 15 點）


DEFAULT = Config()
"""預設組態單例；正式跑須以 TEP 掃描值覆寫並版本化。"""
