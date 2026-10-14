from __future__ import annotations
from pydantic import BaseModel
class Req(BaseModel):
    seed: int = 0
print(Req(seed=3).seed)
