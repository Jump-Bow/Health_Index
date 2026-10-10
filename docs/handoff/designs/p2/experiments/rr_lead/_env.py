"""總設計者第二輪複核：隔離環境並 assert；repo 唯讀；不 import frontend。"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
SCR = r"C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad"
REPO = r"D:\奇美\PIMS資料分析"
os.environ["HEALTH_INDEX_DATA_DIR"] = os.path.join(HERE, "data")
os.environ["HEALTH_INDEX_MODELS_DIR"] = os.path.join(HERE, "models")
for k in ("HEALTH_INDEX_DATA_DIR", "HEALTH_INDEX_MODELS_DIR"):
    v = os.environ[k]
    assert os.path.abspath(v).lower().startswith(SCR.lower()) and "pims" not in os.path.abspath(v).lower().split("scratchpad")[1], (k, v)
P2 = os.path.dirname(HERE)
for p in (os.path.join(P2, "A"), os.path.join(P2, "F"), HERE):
    if p not in sys.path:
        sys.path.insert(0, p)
