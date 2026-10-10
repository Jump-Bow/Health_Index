"""前端（Plotly Dash）。

主入口是 ``frontend/demo_app.py``（:8051）：產線總覽、產線明細、異常證據、建模與資料管理，直接呼叫專案模組、不經 REST。
舊的 :8050 工程師畫面（原 ``frontend/app.py``，經 REST 取 /analyze 結果視覺化）已於 2026-10 依使用者裁決 D7 退場。
"""
