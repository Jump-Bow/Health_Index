from __future__ import annotations
import json
from typing import TYPE_CHECKING
def f():
    if TYPE_CHECKING:
        import json
    return json.dumps(1)
print(f())
