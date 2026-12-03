"""Typed file tools rooted at one directory.

The tools are deliberately boring: read, overwrite, patch, search. They are
governance units, not a shell. Every path is resolved and checked against the
configured root after symlink expansion, so a model cannot walk out with ``..``
or a symlink. Writes are declared high risk by the registry and therefore pass
through the existing approval gate.
"""

import hashlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_MAX_BYTES = 1024 * 1024
DEFAULT_SEARCH_RESULTS = 20
WORKSPACE_ZONES = ("uploads", "deliver", "tmp", "repos")
READ_ZONES = frozenset(WORKSPACE_ZONES)
WRITE_ZONES = frozenset({"deliver", "tmp"})


def ensure_project_layout(root: Path) -> None:
    """Create the four semantic zones once; never delete existing content."""

    for zone in WORKSPACE_ZONES:
        (root / zone).mkdir(parents=True, exist_ok=True)


READ_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"path": {"type": "string", "minLength": 1, "maxLength": 500}},
    "required": ["path"],
    "additionalProperties": False,
}

WRITE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "minLength": 1, "maxLength": 500},
        "content": {"type": "string"},
    },
    "required": ["path", "content"],
    "additionalProperties": False,
}

PATCH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "minLength": 1, "maxLength": 500},
        "old_text": {"type": "string", "minLength": 1},
        "new_text": {"type": "string"},
        "replace_all": {"type": "boolean", "default": False},
    },
    "required": ["path", "old_text", "new_text"],
    "additionalProperties": False,
}

SEARCH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "minLength": 1, "maxLength": 200},
        "path": {"type": "string", "default": "."},
        "max_results": {"type": "integer", "minimum": 1, "maximum": 100},
    },
    "required": ["query"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class FileTools:
    root: Path
    max_bytes: int = DEFAULT_MAX_BYTES
    workspace_layout: bool = False

    def __post_init__(self) -> None:
        root = self.root.resolve()
        object.__setattr__(self, "root", root)
        if self.workspace_layout:
            ensure_project_layout(root)

    def zone(self, path: Path) -> str | None:
        try:
            relative = path.relative_to(self.root)
        except ValueError:
            return None
        return relative.parts[0] if relative.parts else None

    def resolve(self, raw: str, *, zones: frozenset[str] | set[str] | None = None) -> Path | None:
        if not raw or Path(raw).is_absolute():
            return None
        try:
            candidate = (self.root / raw).resolve(strict=False)
        except OSError:
            return None
        try:
            candidate.relative_to(self.root)
        except ValueError:
            return None
        if self.workspace_layout:
            zone = self.zone(candidate)
            if zone not in WORKSPACE_ZONES:
                return None
            if zones is not None and zone not in zones:
                return None
        return candidate

    def relative(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def read(self, raw_path: str) -> dict[str, Any]:
        path = self.resolve(raw_path, zones=READ_ZONES)
        if path is None:
            return {"error": self._resolve_error(raw_path, READ_ZONES)}
        if not path.is_file():
            return {"error": "not_found"}
        if path.stat().st_size > self.max_bytes:
            return {"error": "file_too_large", "max_bytes": self.max_bytes}
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return {"error": "unsupported_encoding"}
        data = content.encode("utf-8")
        return {
            "path": self.relative(path),
            "content": content,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }

    def write(self, raw_path: str, content: str) -> dict[str, Any]:
        path = self.resolve(raw_path, zones=WRITE_ZONES)
        if path is None:
            return {"error": self._resolve_error(raw_path, WRITE_ZONES)}
        if path.is_dir():
            return {"error": "is_a_directory"}
        data = content.encode("utf-8")
        if len(data) > self.max_bytes:
            return {"error": "file_too_large", "max_bytes": self.max_bytes}
        path.parent.mkdir(parents=True, exist_ok=True)
        path = self.resolve(self.relative(path), zones=WRITE_ZONES)
        if path is None:
            return {"error": self._resolve_error(raw_path, WRITE_ZONES)}
        existed = path.exists()
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as temporary:
            temporary.write(content)
            temporary_path = Path(temporary.name)
        os.replace(temporary_path, path)
        return {
            "path": self.relative(path),
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "created": not existed,
        }

    def patch(
        self,
        raw_path: str,
        old_text: str,
        new_text: str,
        *,
        replace_all: bool = False,
    ) -> dict[str, Any]:
        path = self.resolve(raw_path, zones=WRITE_ZONES)
        if path is None:
            return {"error": self._resolve_error(raw_path, WRITE_ZONES)}
        if not path.is_file():
            return {"error": "not_found"}
        if path.stat().st_size > self.max_bytes:
            return {"error": "file_too_large", "max_bytes": self.max_bytes}
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return {"error": "unsupported_encoding"}
        occurrences = content.count(old_text)
        if occurrences == 0:
            return {"error": "patch_not_found"}
        if occurrences > 1 and not replace_all:
            return {"error": "patch_ambiguous", "occurrences": occurrences}
        replacements = occurrences if replace_all else 1
        updated = content.replace(old_text, new_text, replacements)
        data = updated.encode("utf-8")
        if len(data) > self.max_bytes:
            return {"error": "file_too_large", "max_bytes": self.max_bytes}
        path.write_text(updated, encoding="utf-8")
        return {
            "path": self.relative(path),
            "replacements": replacements,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }

    def search(
        self,
        query: str,
        raw_path: str = ".",
        max_results: int = DEFAULT_SEARCH_RESULTS,
    ) -> dict[str, Any]:
        raw_directory = raw_path or "."
        if self.workspace_layout and raw_directory == ".":
            raw_directory = "uploads"
        directory = self.resolve(raw_directory, zones=READ_ZONES)
        if directory is None:
            return {"error": self._resolve_error(raw_directory, READ_ZONES)}
        if not directory.is_dir():
            return {"error": "not_found"}
        matches: list[str] = []
        truncated = False
        for candidate in sorted(directory.rglob("*")):
            if len(matches) >= max_results:
                truncated = True
                break
            resolved = self.resolve(self.relative(candidate), zones=READ_ZONES)
            if resolved is None or not resolved.is_file():
                continue
            if resolved.stat().st_size > self.max_bytes:
                continue
            try:
                lines = resolved.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            relative = self.relative(resolved)
            for number, line in enumerate(lines, start=1):
                if query in line:
                    matches.append(f"{relative}:{number}:{line.strip()}")
                    if len(matches) >= max_results:
                        truncated = True
                        break
        return {"matches": matches, "count": len(matches), "truncated": truncated}

    def _resolve_error(self, raw: str, allowed: frozenset[str] | set[str]) -> str:
        if not self.workspace_layout:
            return "path_out_of_root"
        candidate = (self.root / raw).resolve(strict=False) if raw else self.root
        zone = self.zone(candidate)
        if zone is not None and zone in WORKSPACE_ZONES and zone not in allowed:
            return "read_only_zone" if zone in {"uploads", "repos"} else "write_zone_required"
        if zone is None:
            return "path_out_of_root"
        return "zone_required"


def build_file_tools(
    root: Path,
    max_bytes: int,
    *,
    workspace_layout: bool = False,
) -> tuple[FileTools, list[Any], dict[str, Any]]:
    tools = FileTools(root, max_bytes, workspace_layout=workspace_layout)
    descriptors = [
        {
            "name": "read_file",
            "description": "Read a UTF-8 file inside the configured root.",
            "input_schema": READ_SCHEMA,
            "required_scope": "tools:call",
            "risk": "low",
        },
        {
            "name": "write_file",
            "description": "Overwrite a UTF-8 file inside the configured root.",
            "input_schema": WRITE_SCHEMA,
            "required_scope": "tools:call",
            "risk": "high",
        },
        {
            "name": "patch",
            "description": "Replace exact text in a UTF-8 file inside the configured root.",
            "input_schema": PATCH_SCHEMA,
            "required_scope": "tools:call",
            "risk": "high",
        },
        {
            "name": "search_files",
            "description": "Search UTF-8 files and return path:line:content matches.",
            "input_schema": SEARCH_SCHEMA,
            "required_scope": "tools:call",
            "risk": "low",
        },
    ]
    handlers = {
        "read_file": lambda args: _sync(tools.read(args["path"])),
        "write_file": lambda args: _sync(tools.write(args["path"], args["content"])),
        "patch": lambda args: _sync(
            tools.patch(
                args["path"],
                args["old_text"],
                args["new_text"],
                replace_all=bool(args.get("replace_all", False)),
            )
        ),
        "search_files": lambda args: _sync(
            tools.search(
                args["query"],
                args.get("path", "."),
                int(args.get("max_results", DEFAULT_SEARCH_RESULTS)),
            )
        ),
    }
    return tools, descriptors, handlers


async def _sync(payload: dict[str, Any]) -> dict[str, Any]:
    return payload


__all__ = [
    "DEFAULT_MAX_BYTES",
    "DEFAULT_SEARCH_RESULTS",
    "FileTools",
    "PATCH_SCHEMA",
    "READ_SCHEMA",
    "SEARCH_SCHEMA",
    "READ_ZONES",
    "WORKSPACE_ZONES",
    "WRITE_SCHEMA",
    "WRITE_ZONES",
    "build_file_tools",
    "ensure_project_layout",
]
