#!/usr/bin/env bash
# 產生練習資料（和手順的圖同一份）：gen_lab.py 預設種子 → 兩份 L1 匯出檔 → pims_to_wide.py 轉成寬表（填停機參數）。
# 輸出：WORK/sim/lab_sim/（4 份 xlsx、units、answers.json）、WORK/rt/pi/L1_2025-02/、WORK/rt/pi/L1_2025-06/（匯出檔＋converted/wide_*.csv）
# 只讀 repo；不寫 repo、不寫 data/。
source "$(cd "$(dirname "$0")" && pwd)/env.sh" || exit 2
set -e
"$PY" "$REPO/docs/handoff/tools/trial_sim/gen_lab.py" "$WORK_W\\sim\\lab_sim"
for pair in "L1_2025-02:1" "L1_2025-06:2"; do
  d="${pair%%:*}"; n="${pair##*:}"
  mkdir -p "$WORK/rt/pi/$d"
  cp "$WORK/sim/lab_sim/L1_PI_export_$n.xlsx" "$WORK/rt/pi/$d/"
  rm -f "$WORK/rt/pi/$d/converted/wide_"*.csv
  "$PY" "$REPO/docs/handoff/field_trial/2026-10-18_real_data/tools/pims_to_wide.py" "$WORK_W\\rt\\pi\\$d\\L1_PI_export_$n.xlsx" \
     --out "$WORK_W\\rt\\pi\\$d\\converted" --step 600 --agg mean --mode-tag L1-FIC-1101.PV --mode-below 10 --transition-hours 48
done
# 參考 sha256（docs/handoff/tools/trial_sim/README.md「品質建模走查資料」；2026-11-10 在開發機重跑也相同）
cat > "$WORK/logs/expected_sha.txt" <<'SHA'
01f979e3d4ef9e2a68ea8056d81a254ba3d76b92aaba142681008edd07657f69  sim/lab_sim/L1_PI_export_1.xlsx
cbb916d461dab78ed3a635bffe711ebbcb91c60adbe25a8f52fbfb5936ccf02d  sim/lab_sim/L1_PI_export_2.xlsx
d1554e9c202baba5a51f693e2486d23ed96c650c31c931c959c4d984239bac70  sim/lab_sim/units_L1.csv
af420ffed72868717b139b35a9bbe494fedc1555cb66fd5a58b1e527b7926826  rt/pi/L1_2025-02/converted/wide_20250203_20250612.csv
8eecdb38dbcec37ad2156ddc5d41c2f7ecb3d0817118c765f41a36158452f281  rt/pi/L1_2025-06/converted/wide_20250613_20251020.csv
SHA
cd "$WORK" && sha256sum -c "$WORK/logs/expected_sha.txt"
