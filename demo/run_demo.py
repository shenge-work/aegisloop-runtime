"""Run all four shots and print a JSON summary. No browser, no manual clicks."""

import argparse
import asyncio
import json
import os
from pathlib import Path

from demo.scenarios import run_all


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the AegisLoop demo")
    parser.add_argument("--url", default=os.environ.get("AEGISLOOP_DATABASE_URL", ""))
    parser.add_argument("--base", type=Path, default=Path(".dev/demo"))
    args = parser.parse_args()
    if not args.url:
        raise SystemExit("AEGISLOOP_DATABASE_URL or --url is required")
    shots = asyncio.run(run_all(args.url, args.base))
    print(json.dumps(shots, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
