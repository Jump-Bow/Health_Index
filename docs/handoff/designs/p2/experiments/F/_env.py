"""總設計者實驗：隔離環境（HEALTH_INDEX_* 指向本暫存目錄）並 assert；repo 唯讀；不 import frontend。"""
import os
import sys

F = os.path.dirname(os.path.abspath(__file__))
SCR = r"C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad"
REPO = r"D:\奇美\PIMS資料分析"
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(F, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(F, "models")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    v = os.environ.get(k)
    assert v and os.path.abspath(v).lower().startswith(SCR.lower()), (k, v)
for p in (os.path.join(REPO, "src"), REPO, os.path.join(os.path.dirname(F), "A")):
    if p not in sys.path:
        sys.path.insert(0, p)
sys.path.insert(0, F)
