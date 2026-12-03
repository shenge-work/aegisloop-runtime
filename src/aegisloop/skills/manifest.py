from typing import Literal

from pydantic import BaseModel, Field


class SkillTool(BaseModel):
    name: str
    scopes: list[str] = Field(default_factory=list)
    risk: str = "low"
    approval: str = "not_required"


class SkillBudget(BaseModel):
    max_tool_calls: int = Field(default=20, ge=1)
    max_tokens: int = Field(default=60_000, ge=1)


class SkillManifest(BaseModel):
    id: str
    version: str
    description: str
    entrypoint: str
    # Four-part skill assets: reusable knowledge, slash command, persona and connector.
    kind: Literal["skill", "command", "expert", "connector"] = "skill"
    # Routing is deterministic first (`pinned` on mention, `always_on`), then BM25 keyword.
    routing: Literal["pinned", "keyword", "always_on"] = "keyword"
    tools: list[SkillTool] = Field(default_factory=list)
    budget: SkillBudget = Field(default_factory=SkillBudget)
    checksum: str = Field(pattern=r"^sha256:[a-fA-F0-9]{64}$")

    def summary(self) -> dict[str, str]:
        """Only metadata enters the planner before a skill is selected."""
        return {"id": self.id, "version": self.version, "description": self.description}
