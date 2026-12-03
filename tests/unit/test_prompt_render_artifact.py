"""Artifact mode stores the exact prompt bytes and the hash still matches."""

import hashlib

from aegisloop.domain.reducer import TaskState
from aegisloop.execution.runner import TaskRunner
from aegisloop.harness.context import ContextBuilder
from aegisloop.infrastructure.artifacts import LocalArtifactStore
from aegisloop.infrastructure.models.fake import FakeModelProvider


async def test_artifact_mode_roundtrips_the_prompt(tmp_path) -> None:
    store = LocalArtifactStore(tmp_path)
    runner = TaskRunner(None, FakeModelProvider(), artifacts=store, prompt_render_mode="artifact")
    state = TaskState(task_id="task-artifact", goal="render me")
    request = ContextBuilder().build(state=state, tools=[], transcript=[])
    body = await runner._render_prompt(request, state)

    uri = body["prompt_body"]["artifact_uri"]
    raw = await store.get(uri)
    assert hashlib.sha256(raw).hexdigest() == body["prompt_sha256"]
    assert body["prompt_chars"] > 0
