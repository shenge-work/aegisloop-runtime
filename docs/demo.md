# Demo

A generic research task, five shots, no browser and no hand edits. Every shot starts a real
`python -m demo.worker` process; recovery kills it with `os._exit(137)` after two committed
events and restarts it.

## Run

```bash
make db-up          # embedded PostgreSQL + pgvector, once
make demo           # prints a JSON summary
```

Or step by step:

```bash
URL="$(.venv/bin/python scripts/dev_db.py --url-only)"
AEGISLOOP_DATABASE_URL="$URL" PYTHONPATH=src:. .venv/bin/python -m demo.run_demo
```

## Shots

1. **normal** — one task commits `TASK_CREATED`, three model decisions and two tool results
   (seq 1–6, no gaps). `write_report` stores the briefing as an artifact; reading it back returns
   the exact source text.
2. **recovery** — a second run dies after two worker events. Its lease expires, the reaper
   returns the attempt to the queue, a fresh process replays the committed prefix and finishes.
   The normalized state hash equals the uninterrupted reference run.
3. **cross-tenant** — the owner reads the artifact; another user and an unknown URI both get
   `ResourceNotFound`, with no way to tell those two cases apart.
4. **duplicate-effect** — the same idempotency key invokes `write_report` twice; both calls
   return the same envelope and the store records exactly one attempt.
5. **approval-gate** — without an `APPROVED` record for `write_report`, the worker exits 3 with
   no artifact and only the read tool executed.

## Expected summary

```json
[
  {"shot": "normal", "event_seqs": [1,2,3,4,5,6], "model_calls": 3, "tool_calls": 2, "artifact_matches": true},
  {"shot": "recovery", "crashed_after_events": 3, "final_events": 6, "seqs_gap_free": true, "state_hash_matches_reference": true},
  {"shot": "cross-tenant", "owner_read": true, "intruder_denied": 2},
  {"shot": "duplicate-effect", "responses_equal": true, "attempt_count": 1},
  {"shot": "approval-gate", "worker_exit": 3, "artifact_created": false}
]
```

`task_id`, artifact URIs and hashes vary between runs; the assertions above do not.

## Test

```bash
pytest tests/integration/test_end_to_end_demo.py -q
```

The suite runs all five shots against the real database and takes about ten seconds, mostly
waiting for the crashed lease to expire.

## External SIGKILL

`make kill-demo` starts a worker that pauses after committing two events, kills it with `SIGKILL`
from outside, waits for the lease to expire, lets the reaper reclaim the attempt, restarts the
worker and asserts six gap-free events with the same normalized hash as an uninterrupted reference.
The killed process returns `-9`; evidence is in `docs/evidence/D10-002.md`.
