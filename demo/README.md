# Demo

- `scenario.py`: the controlled corpus, two tools, and the deterministic model script.
- `worker.py`: a real worker process (`python -m demo.worker`) that claims a lease, replays
  committed state, and commits one event at a time.
- `scenarios.py`: the five shots, each returning machine-checkable evidence.
- `run_demo.py`: CLI entry point.

See `docs/demo.md` for the commands and expected output.
