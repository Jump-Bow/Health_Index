"""殘差 1 維時 RBC 是否每欄都等於 SPE（紅隊 tech S6 的數學主張）。只用暫存複本，不讀寫任何資料夾。"""
import os, sys
G = r"C:\Users\Asus\AppData\Local\Temp\claude\D-----PIMS----\fcdaf3fa-7881-43aa-a42e-49d5faedac0b\scratchpad\g4b"
sys.path[:0] = [os.path.join(G, "code", "src")]
import numpy as np
import health_index
assert os.path.normcase(health_index.__file__).startswith(os.path.normcase(os.path.join(G, "code")))
from health_index.detectors.mspc import MSPCModel
rng = np.random.default_rng(1)
lat = rng.normal(size=(600, 2))
X = lat @ np.array([[1.0, 0.0, 1.0], [0.0, 1.0, -1.0]]) + 0.05 * rng.normal(size=(600, 3)) + 50
m = MSPCModel().fit(X)
print("p, k", X.shape[1], m.P_k_.shape[1])
Xw = X[:20] + np.array([0.0, 0.0, 1.0])
r = m.rbc_spe(Xw)
print("max |RBC_j - SPE| over rows/cols", float(np.abs(r - m.spe(Xw)[:, None]).max()))
print("window-mean RBC", np.round(r.mean(axis=0), 6), "rounded4", [round(float(v), 4) for v in r.mean(axis=0)])
print("argsort reversed", np.argsort(r.mean(axis=0))[::-1])
