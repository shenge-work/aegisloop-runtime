"""Fixed roster + 20 queries: the ranked top is a stable snapshot."""

import json
from pathlib import Path

from aegisloop.skills.loader import SkillSelector
from aegisloop.skills.manifest import SkillManifest

FIXTURE = Path("benchmark/cases/skill-selection.json")
DATA = json.loads(FIXTURE.read_text())
MANIFESTS = [SkillManifest.model_validate(row) for row in DATA["roster"]]


async def test_roster_queries_snapshot() -> None:
    selector = SkillSelector(limit=3)

    for case in DATA["queries"]:
        selections = await selector.select(case["query"], MANIFESTS)
        top = selections[0].manifest.id if selections else None
        assert top == case["top"], f"query={case['query']!r} top={top!r}"
