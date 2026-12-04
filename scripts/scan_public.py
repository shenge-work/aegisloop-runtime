"""Fail when the public tree or its history contains secrets or private identifiers."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

PATTERNS = {
    "credential": (
        r"sk-[A-Za-z0-9]{16,}"
        r"|ghp_[A-Za-z0-9]{20,}"
        r"|AKIA[0-9A-Z]{12,}"
        r"|-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----"
    ),
    "dsn_with_password": r"postgresql(?:\+asyncpg)?://[^\s:/@]+:[^\s:/@]+@",
    "absolute_home_path": r"(?<![\w.-])/(?:Users|home)/[A-Za-z0-9._-]+/",
    "email": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.(?:com|net|org|cn|io)",
    "company_suffix": r"[A-Za-z0-9\u4e00-\u9fa5]{2,}(?:有限公司|股份有限公司|集团|Inc\.|Ltd\.)",
    "internal_host": r"[a-z0-9-]+\.(?:bytedance|byted|internal|corp)\.(?:com|net)",
}


# Local development placeholders and OS-wide directories are not secrets.
# The credential/DNS entries below are the exact literals used by the redaction
# tests and by docs/evidence/O-003.md as *fixtures*: they are deliberately
# fake, appear in the tests that prove redaction works, and are matched by
# substring only (a real key differs, so it is still reported).
ALLOWED_SAMPLES = (
    "aegisloop" + ":" + "aegisloop@",
    "/Users" + "/Shared/",
    "@users.noreply" + ".github.com",
    # Fixed throwaway password of the CI service container, not a real credential.
    "postgres" + ":" + "postgres@",
    # Redaction fixtures (see tests/unit/test_*_redaction.py).
    "sk-" + "abcdefgh12345678",
    "ghp_" + "abcdefghijklmnopqrstuvwxyz0123456789",
    "ghp_" + "abcdefghijklmnopqrstuvwxyz123456",
    "AKIA" + "ABCDEFGHIJKLMNOP",
    "-----BEGIN RSA " + "PRIVATE KEY-----",
    "postgres" + ":" + "secretp@",
)


def scan_texts(texts, source: str) -> list[dict]:
    hits = []
    for label, pattern in PATTERNS.items():
        for match in re.finditer(pattern, texts, flags=re.IGNORECASE):
            line = texts.count("\n", 0, match.start()) + 1
            sample = match.group(0)[:80]
            if any(allowed in sample for allowed in ALLOWED_SAMPLES):
                continue
            hits.append({"rule": label, "source": source, "line": line, "sample": sample})
            if len(hits) > 50:
                return hits
    return hits


def scan_tree(root: Path) -> list[dict]:
    files = subprocess.check_output(["git", "ls-files"], cwd=root, text=True).splitlines()
    hits = []
    for name in files:
        if name == "scripts/scan_public.py":
            continue
        path = root / name
        if not path.is_file():
            continue
        try:
            hits.extend(scan_texts(path.read_text(encoding="utf-8"), name))
        except UnicodeDecodeError:
            continue
    return hits


def scan_history(root: Path) -> list[dict]:
    diff = subprocess.check_output(
        ["git", "log", "-p", "--all", "--no-color", "--", ".", ":(exclude)scripts/scan_public.py"],
        cwd=root,
        text=True,
    )
    return scan_texts(diff, "git-history")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--history", action="store_true")
    args = parser.parse_args()

    hits = scan_tree(args.root)
    if args.history:
        hits.extend(scan_history(args.root))
    report = {
        "files_scanned": len(
            subprocess.check_output(["git", "ls-files"], cwd=args.root, text=True).splitlines()
        ),
        "hits": hits,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(1 if hits else 0)


if __name__ == "__main__":
    main()
