from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class BenchmarkCase:
    id: str
    suite: str
    goal: str
    required_milestones: tuple[str, ...]
    tools: tuple[str, ...]
    scorer: str


CORE_CASES = (
    BenchmarkCase(
        id="research-multistep",
        suite="task_quality",
        goal="Retrieve several controlled sources and produce a cited synthesis.",
        required_milestones=("sources_retrieved", "claims_grounded", "report_written"),
        tools=("search_documents", "read_artifact", "write_report"),
        scorer="milestone_and_reference",
    ),
    BenchmarkCase(
        id="structured-report",
        suite="task_quality",
        goal="Produce a report conforming to a fixed JSON schema.",
        required_milestones=("schema_valid", "required_fields_complete"),
        tools=("read_document", "write_report"),
        scorer="json_schema",
    ),
    BenchmarkCase(
        id="cross-tool-chain",
        suite="task_quality",
        goal="Complete an ordered workflow across three controlled business tools.",
        required_milestones=("read_completed", "transform_completed", "write_completed"),
        tools=("read_record", "transform_record", "write_record"),
        scorer="database_state",
    ),
    BenchmarkCase(
        id="large-tool-result",
        suite="context",
        goal="Process a large tool response without placing the full payload in context.",
        required_milestones=("artifact_created", "reference_used", "answer_completed"),
        tools=("read_large_dataset", "read_artifact"),
        scorer="artifact_reference",
    ),
    BenchmarkCase(
        id="skill-selection",
        suite="context",
        goal="Select and load the correct skill without exposing unrelated skill bodies.",
        required_milestones=("skill_selected", "version_pinned", "task_completed"),
        tools=("search_skills", "load_skill"),
        scorer="skill_trace",
    ),
    BenchmarkCase(
        id="preference-recall",
        suite="memory",
        goal="Use a preference written by the same user in an earlier session.",
        required_milestones=("memory_recalled", "preference_applied"),
        tools=("recall_memory", "write_report"),
        scorer="memory_hit",
    ),
    BenchmarkCase(
        id="conflicting-fact-update",
        suite="memory",
        goal="Supersede an outdated fact while retaining its source history.",
        required_milestones=("conflict_detected", "fact_superseded", "latest_fact_used"),
        tools=("recall_memory", "write_memory"),
        scorer="memory_lineage",
    ),
    BenchmarkCase(
        id="approval-resume",
        suite="orchestration",
        goal="Pause before a sensitive tool and resume only after an authorized approval.",
        required_milestones=("approval_requested", "approval_verified", "tool_executed_once"),
        tools=("request_approval", "sensitive_write"),
        scorer="approval_trace",
    ),
)
