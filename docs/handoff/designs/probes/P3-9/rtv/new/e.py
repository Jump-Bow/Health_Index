from __future__ import annotations
from pydantic import BaseModel
class Req(BaseModel):
    seed: str = 0
print(Req(seed=3).seed)
