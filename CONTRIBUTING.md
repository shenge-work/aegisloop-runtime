# Contributing

1. Create a focused branch and keep unrelated refactors out of the change.
2. Install the development environment with `make setup`.
3. Run `make test` and `make lint` before opening a pull request.
4. Add contract or regression tests for behavior changes, especially recovery, authorization and idempotency.
5. Never commit API keys, private traces, real user data or generated benchmark results presented as reviewed evidence.
6. Update the README and relevant ADR when changing architecture or completion status.

Benchmark reports must link back to immutable configuration and raw evidence. Do not manually improve metrics or remove failed repetitions without documenting the reason and preserving the original records.
