# 執行面測試範本（套件就緒後一次跑完）。資料與模型都放在 $T 底下的隔離資料夾，不寫專案的 data\。
# 使用前改下面的變數；點位名稱、日期請換成實際值（本範本不含真實資料）。
# v2（2026-10-18）：虛擬環境改成參數；主測試改用「自選基準段＋同一設備的參數」（真實資料上自動建議會挑開機後還沒穩定的那段，見報告 R-15）。
param(
    [string]$T = 'D:\HI_test',                                   # 測試資料夾（wheels、轉好的 CSV、結果都在這）
    [string]$Venv = 'D:\HI_test\venv_b',                         # 已裝好套件的虛擬環境（Python 3.12 要多放 setuptools 的 wheel）
    [string]$Project = '',                                       # Health_Index 專案根目錄（空白＝工具資料夾往上兩層的 Health_Index-main\Health_Index-main）
    [string]$ModelCsv = 'D:\HI_test\conv\wide_A_B.csv',          # 建模用的寬表（pims_to_wide.py 的輸出）
    [string]$CheckCsv = 'D:\HI_test\conv\wide_C_D.csv',          # 下一期的寬表（用原模型檢查）
    [string]$FlatTags = 'TAG-OF-A-FIXED-VALVE.MV',               # 第①關要取消勾選、整段固定值的參數（逗號分隔）
    [string]$Features = 'TAG1.PV,TAG2.PV,TAG3.PV',               # 主測試的監控參數：同一設備的 8～15 個量測值（逗號分隔）
    [string]$Golden = 'time:YYYY-MM-DD 00:00..YYYY-MM-DD 00:00', # 主測試的正常基準段：開機 3 週以後、現場確認正常、至少 10 天
    [switch]$Install                                             # 加 -Install 才核對 wheels 並安裝
)
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'
if ($Project) { $env:HI_PROJECT = $Project }
$py = "$Venv\Scripts\python.exe"
$tools = $PSScriptRoot

if ($Install) {
    & $py "$tools\verify_wheels.py" "$T\wheels" "$T\wheels_sha256.json"
    if ($LASTEXITCODE -ne 0) { Write-Host 'SHA-256 核對沒通過，停止。'; exit 1 }
    & $py -m pip install --disable-pip-version-check --no-index --find-links "$T\wheels" -r "$T\trial_requirements.txt"
}

# 1) 原檔直接匯入（照使用者給的檔，不修改）
& $py "$tools\run_asis.py" "$T\runs\asis" (Get-ChildItem "$T\original\*.xlsx").FullName
# 2) 照預設自動建議、勾全部參數（預期在第②關點名整段固定的參數）
& $py "$tools\run_e2e.py" --root "$T\runs\a_auto_all" --csv $ModelCsv --mode-col 模式 --golden auto
# 3) 取消整段固定的參數 → 自動建議 → 建模 → 驗收（啟用被擋就停，只比較）
& $py "$tools\run_e2e.py" --root "$T\runs\b_auto_ex" --csv $ModelCsv --mode-col 模式 --golden auto --exclude $FlatTags --quick
# 4) 主測試：同一設備的參數＋自選基準段 → 建模 → 啟用 → 產線頁 → 下鑽 → 自動監控 → 下一期用原模型檢查
& $py "$tools\run_e2e.py" --root "$T\runs\c_manual_unit" --csv $ModelCsv --mode-col 模式 --golden $Golden --features $Features --monitor --check-csv $CheckCsv
Write-Host "完成；結果在 $T\runs\*\e2e_result.json"
