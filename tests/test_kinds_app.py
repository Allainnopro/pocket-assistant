"""The app's kind labels (kinds.ts) list exactly the engine's kinds, in the same order.

Run: pytest
"""

import re
from pathlib import Path

from assistant.models import OPPORTUNITY_KINDS

KINDS_TS = Path(__file__).parent.parent / "app" / "src" / "lib" / "kinds.ts"


def test_kinds_ts_matches_the_engine_list():
    body = KINDS_TS.read_text(encoding="utf-8").split("export const KINDS", 1)[1]
    assert re.findall(r"^\s+(\w+): \{ label", body, re.MULTILINE) == list(OPPORTUNITY_KINDS)
