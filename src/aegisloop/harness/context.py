"""Context assembly: transcript, tool schemas, memory and a hard character budget.

The builder never decides authorization. It only receives the tools the caller is
allowed to see and formats them. Trimming is explicit and accounted for: when older
steps are dropped, the model is told how many, instead of silently losing history.
"""

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from aegisloop.domain.enums import EventType
from aegisloop.domain.models import TaskEvent
from aegisloop.domain.reducer import TaskState

DEFAULT_CONTEXT_MAX_CHARS = 24_000
_CHARS_PER_TOKEN = 4


@dataclass(frozen=True, slots=True)
class ToolBinding:
    """One tool the planner may name, pinned to a server version."""

    server: str
    tool: str
    description: str = ""
    input_schema: dict[str, Any] = field(default_factory=dict)
    version: str = ""
    risk: str = "low"
    required_scope: str = ""
    checksum: str = ""

    @property
    def name(self) -> str:
        return f"{self.server}.{self.tool}"

    def to_prompt(self, *, max_description: int = 160) -> dict[str, Any]:
        description = self.description
        if len(description) > max_description:
            description = description[: max_description - 1] + "…"
        return {
            "name": self.name,
            "description": description,
            "input_schema": self.input_schema,
            "risk": self.risk,
            "requires_approval": self.risk == "high",
        }


@dataclass(frozen=True, slots=True)
class TranscriptItem:
    kind: str  # "model" | "tool"
    text: str
    name: str = ""
    seq: int = 0


def transcript_from_events(events: list[TaskEvent]) -> list[TranscriptItem]:
    """Rebuild the conversation from committed events, not from worker memory."""

    items: list[TranscriptItem] = []
    for event in events:
        payload = event.payload
        inline = payload.get("inline") if isinstance(payload.get("inline"), dict) else None
        if event.event_type is EventType.MODEL_RESULT_COMMITTED:
            text = ""
            if inline is not None:
                text = str(inline.get("content") or inline.get("text") or "")
                if not text:
                    text = json.dumps(inline, ensure_ascii=False, sort_keys=True)
            elif payload.get("artifact_uri"):
                text = f"[artifact {payload['artifact_uri']}]"
            items.append(TranscriptItem(kind="model", text=text, seq=event.event_seq))
        elif event.event_type is EventType.TOOL_RESULT_COMMITTED:
            body = inline.get("result") if inline is not None else None
            text = json.dumps(body, ensure_ascii=False, sort_keys=True) if body is not None else ""
            if not text:
                text = f"[artifact {payload.get('artifact_uri')}]"
            items.append(
                TranscriptItem(
                    kind="tool",
                    text=text,
                    name=str(payload.get("tool") or ""),
                    seq=event.event_seq,
                )
            )
    return items


class ContextBuilder:
    def __init__(self, *, max_chars: int = DEFAULT_CONTEXT_MAX_CHARS, keep_recent: int = 4) -> None:
        self._max_chars = max_chars
        self._keep_recent = keep_recent

    def build(
        self,
        *,
        state: TaskState,
        tools: list[ToolBinding],
        transcript: list[TranscriptItem],
        memory: list[str] | None = None,
        skills: list[dict[str, Any]] | None = None,
        skill_note: str | None = None,
        skill_bodies: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        system = self._system(state, tools)
        memory_block = "[memory]\n" + "\n".join(memory) if memory else ""
        items, omitted = self._trim(
            transcript, reserved=len(system) + len(state.goal) + len(memory_block)
        )
        messages: list[dict[str, str]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": f"Goal:\n{state.goal}"},
        ]
        if omitted:
            messages.append(
                {
                    "role": "user",
                    "content": f"[{omitted} earlier steps omitted to fit the context budget]",
                }
            )
        if skills:
            lines = [
                f"- {skill.get('id', '')}@{skill.get('version', '')}: "
                f"{skill.get('description', '')}"
                for skill in skills
            ]
            messages.append({"role": "user", "content": "[skills]\n" + "\n".join(lines)})
            for skill in skills:
                body = (skill_bodies or {}).get(str(skill.get("id") or ""))
                if body:
                    messages.append(
                        {
                            "role": "user",
                            "content": f"[skill {skill.get('id')}@{skill.get('version')}]\n{body}",
                        }
                    )
        elif skill_note:
            messages.append({"role": "user", "content": f"[skills] {skill_note}"})
        if memory:
            messages.append({"role": "user", "content": memory_block})
        for item in items:
            if item.kind == "model":
                messages.append({"role": "assistant", "content": item.text})
            else:
                name = item.name or "tool"
                messages.append({"role": "user", "content": f"[result from {name}]\n{item.text}"})
        messages.append(
            {
                "role": "user",
                "content": f"Step {state.model_calls + 1}. Return exactly one JSON action.",
            }
        )
        canonical = json.dumps(messages, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return {
            "task_id": state.task_id,
            "goal": state.goal,
            "harness_version": state.harness_version,
            "step": state.model_calls + 1,
            "last_event_seq": state.last_event_seq,
            "messages": messages,
            "tools": [binding.to_prompt() for binding in tools],
            "omitted_steps": omitted,
            "render_hash": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            "prompt_chars": sum(len(message["content"]) for message in messages),
            "memory_count": len(memory or []),
            "memory_chars": len(memory_block),
            "tools_fingerprint": _tools_fingerprint(tools),
            "tool_count": len(tools),
        }

    def _system(self, state: TaskState, tools: list[ToolBinding]) -> str:
        budget = state.budget or {}
        lines = [
            "You are an agent inside a governed runtime.",
            "Return exactly one JSON object per step:",
            '  {"type":"tool_call","tool":"<server>.<tool>","arguments":{...}}',
            '  {"type":"final_answer","content":"..."}',
            "Rules: use only listed tools; one action per step; never fabricate a tool result.",
            "Tool schemas (arguments must satisfy the JSON Schema):",
        ]
        if tools:
            for binding in tools:
                schema = json.dumps(
                    binding.input_schema,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                )
                lines.append(
                    f"- {binding.name}: {binding.description or 'no description'}; args={schema}"
                )
        else:
            lines.append("- none")
        lines += [
            (
                f"Budget: max_tokens={budget.get('max_tokens', 'unset')} "
                f"tokens_used={state.tokens_used} "
                f"max_tool_calls={budget.get('max_tool_calls', 'unset')} "
                f"tool_calls_used={state.tool_calls_used}"
            ),
            f"Harness: {state.harness_version}",
        ]
        return "\n".join(lines)

    def _trim(
        self, transcript: list[TranscriptItem], *, reserved: int
    ) -> tuple[list[TranscriptItem], int]:
        budget = max(1, self._max_chars - reserved)
        items = list(transcript)
        used = sum(len(item.text) for item in items)
        omitted = 0
        while used > budget and len(items) > self._keep_recent:
            dropped = items.pop(0)
            used -= len(dropped.text)
            omitted += 1
        if used > budget:
            # Still too large: truncate the oldest remaining item, never the newest.
            head = items[0] if items else None
            if head is not None:
                over = used - budget
                keep = max(0, len(head.text) - over - 1)
                items[0] = TranscriptItem(
                    kind=head.kind,
                    text=head.text[:keep] + "…",
                    name=head.name,
                    seq=head.seq,
                )
        return items, omitted


def _tools_fingerprint(tools: list[ToolBinding]) -> str:
    parts = sorted(
        f"{binding.name}@{binding.version}#{binding.checksum}#{binding.risk}" for binding in tools
    )
    digest = hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()
    return digest
