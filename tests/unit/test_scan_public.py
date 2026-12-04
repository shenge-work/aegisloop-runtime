"""The public-tree scanner must pass on fixtures and still catch real secrets."""

from scripts.scan_public import ALLOWED_SAMPLES, scan_texts


def _fake(prefix: str, body: str) -> str:
    # Built by concatenation so this test file itself never looks like a leak.
    return prefix + body


def test_redaction_fixtures_are_allowed() -> None:
    for sample in ALLOWED_SAMPLES:
        assert scan_texts(f"sample: {sample}\n", "fixture") == []


def test_realistic_key_outside_allowlist_is_still_reported() -> None:
    key = _fake("sk-", "9f2c7a1b4d6e8f0a2c4b")
    hits = scan_texts(f"export LLM_API_KEY={key}\n", "leak")
    assert [h["rule"] for h in hits] == ["credential"]


def test_home_path_is_still_reported() -> None:
    home = "/Users/" + "shenge/Documents/somewhere/file.txt"
    hits = scan_texts(f"path = {home}\n", "leak")
    assert [h["rule"] for h in hits] == ["absolute_home_path"]
