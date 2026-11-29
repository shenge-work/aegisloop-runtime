"""Worker entry point; the durable execution loop is implemented in D2-D4."""


class AgentWorker:
    async def run_once(self) -> None:
        raise NotImplementedError(
            "Durable queue leasing, event replay and command execution are scheduled for D2-D4"
        )


def main() -> None:
    print("AegisLoop Worker scaffold: durable execution is not enabled yet (see docs/roadmap.md).")
