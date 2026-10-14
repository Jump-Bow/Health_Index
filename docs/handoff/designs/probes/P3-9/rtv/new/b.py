from __future__ import annotations
from typing import cast
R = {"k": 1}
def f():
    R = cast("dict", R)
    return R["k"]
print(f())
