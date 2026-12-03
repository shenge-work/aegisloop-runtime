"""Load a static skill roster for selection; malformed rosters fail at startup."""

import json
from dataclasses import dataclass
from pathlib import Path

from aegisloop.skills.loader import InMemorySkillPublisher
from aegisloop.skills.manifest import SkillManifest


class SkillRosterError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class SkillCatalog:
    manifests: tuple[SkillManifest, ...]
    publisher: InMemorySkillPublisher | None


def load_skill_catalog(path: str) -> SkillCatalog:
    if not path:
        return SkillCatalog(manifests=(), publisher=None)
    try:
        raw = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise SkillRosterError(f"cannot read skill roster {path}: {exc}") from exc
    if not isinstance(raw, list):
        raise SkillRosterError("skill roster must be a JSON array")

    rows: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            raise SkillRosterError("each skill roster entry must be an object")
        rows.append(dict(item))
    instructions = [row.pop("instructions", None) for row in rows]
    try:
        manifests = [SkillManifest.model_validate(row) for row in rows]
    except ValueError as exc:
        raise SkillRosterError(f"invalid skill manifest: {exc}") from exc
    if len({manifest.id for manifest in manifests}) != len(manifests):
        raise SkillRosterError("skill roster contains duplicate ids")

    publisher: InMemorySkillPublisher | None = None
    if any(body is not None for body in instructions):
        if any(body is None for body in instructions):
            raise SkillRosterError("either every roster entry or none must carry instructions")
        publisher = InMemorySkillPublisher()
        for manifest, body in zip(manifests, instructions, strict=True):
            if not isinstance(body, str):
                raise SkillRosterError(f"{manifest.id} instructions must be a string")
            digest = publisher.publish(manifest.id, manifest.version, body)
            if digest != manifest.checksum.lower():
                raise SkillRosterError(f"{manifest.id}@{manifest.version} checksum mismatch")
    return SkillCatalog(manifests=tuple(manifests), publisher=publisher)


def load_skill_roster(path: str) -> list[SkillManifest]:
    return list(load_skill_catalog(path).manifests)


__all__ = ["SkillCatalog", "SkillRosterError", "load_skill_catalog", "load_skill_roster"]
