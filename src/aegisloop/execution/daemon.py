"""Worker daemon: task workers plus the periodic maintenance loops."""

import asyncio
import logging
from pathlib import Path

import httpx

from aegisloop.application.approvals import ApprovalService
from aegisloop.application.delivery import DeliveryRecorder
from aegisloop.application.memory import MemoryService
from aegisloop.application.metering import MeteringService
from aegisloop.application.notifications import APPROVAL_TOPICS, WebhookNotifier
from aegisloop.application.outbox import OutboxDispatcher
from aegisloop.application.plans import PlanService
from aegisloop.application.tasks import TaskService
from aegisloop.application.tenancy import QuotaService
from aegisloop.application.tool_executor import ToolExecutor
from aegisloop.core.config import Settings
from aegisloop.core.providers import get_preset, is_preset
from aegisloop.domain.models import utc_now
from aegisloop.execution.approval_sweeper import ApprovalSweeper
from aegisloop.execution.pool import WorkerPool
from aegisloop.execution.queue_depth import QueueDepthMonitor
from aegisloop.execution.reaper import Reaper
from aegisloop.execution.runner import TaskRunner
from aegisloop.execution.trigger_scheduler import TriggerScheduler
from aegisloop.harness.dispatcher import ToolDispatcher
from aegisloop.infrastructure.artifacts import LocalArtifactStore
from aegisloop.infrastructure.models.embeddings import build_embedding_provider
from aegisloop.infrastructure.models.fake import FakeModelProvider, FakeToolCallingProvider
from aegisloop.infrastructure.models.openai_compat import OpenAICompatibleProvider
from aegisloop.infrastructure.persistence.approval_resume import PostgresApprovalResumer
from aegisloop.infrastructure.persistence.delivery import PostgresDeliveryStore
from aegisloop.infrastructure.persistence.governance import (
    PostgresApprovalStore,
    PostgresAuditStore,
)
from aegisloop.infrastructure.persistence.grants import PostgresRoleGrantStore
from aegisloop.infrastructure.persistence.kernel import (
    PostgresQuotaCounter,
    PostgresTenantStore,
)
from aegisloop.infrastructure.persistence.memory import PostgresMemoryStore
from aegisloop.infrastructure.persistence.outbox import PostgresOutboxStore
from aegisloop.infrastructure.persistence.plans import PostgresPlanStore
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.infrastructure.persistence.tool_calls import PostgresToolInvocationStore
from aegisloop.infrastructure.persistence.triggers import PostgresTriggerStore
from aegisloop.infrastructure.tools import build_default_registry
from aegisloop.mcp.gateway import McpGateway
from aegisloop.mcp.remote import register_remote_servers
from aegisloop.observability.telemetry import Telemetry
from aegisloop.observability.tracing import configure_observability
from aegisloop.security.authz import Authorizer, parse_tenant_role_map
from aegisloop.security.policy import DefaultPolicyEngine, PolicyBundle, RiskLevel
from aegisloop.security.tool_access import ToolAccessController
from aegisloop.skills.loader import SkillSelector
from aegisloop.skills.reranker import HttpSkillReranker
from aegisloop.skills.roster import load_skill_catalog

logger = logging.getLogger(__name__)


def build_policy_bundle(settings: Settings) -> PolicyBundle:
    try:
        threshold = RiskLevel(settings.policy_approval_risk)
    except ValueError:
        threshold = RiskLevel.HIGH
    overrides = {
        name.strip(): RiskLevel.HIGH
        for name in settings.policy_high_risk_tools.split(",")
        if name.strip()
    }
    return PolicyBundle(
        version=settings.policy_bundle_version,
        approval_threshold=threshold,
        overrides=overrides,
    )


def build_model(settings: Settings) -> object:
    if settings.llm_provider in {"fake", "deterministic"}:
        return FakeModelProvider()
    if settings.llm_provider == "fake_tool":
        return FakeToolCallingProvider()
    if not settings.llm_api_key:
        raise RuntimeError("LLM_API_KEY is required when llm_provider is not fake")
    return OpenAICompatibleProvider(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
        timeout=settings.llm_timeout_seconds,
        proxy=settings.llm_proxy,
        input_usd_per_million=settings.llm_input_usd_per_million,
        output_usd_per_million=settings.llm_output_usd_per_million,
        extra_body=get_preset(settings.llm_provider).extra_body
        if is_preset(settings.llm_provider)
        else None,
    )


async def run_daemon(settings: Settings, stop: asyncio.Event | None = None) -> None:
    if settings.persistence_backend != "postgres":
        raise RuntimeError("the worker daemon requires persistence_backend=postgres")

    configure_observability(settings)
    telemetry = Telemetry()
    database = PostgresDatabase(
        settings.database_url, max_payload_bytes=settings.event_payload_max_bytes
    )
    await database.ping()
    audit_store = PostgresAuditStore(database.sessionmaker)
    authorizer = Authorizer(
        settings.authz_mode,
        policy_version=settings.authz_policy_version,
        tenant_role_map=parse_tenant_role_map(settings.authz_tenant_role_map),
    )
    tasks = TaskService(
        unit_of_work=database.unit_of_work,
        attempts=database.attempt_queue,
        quota=QuotaService(
            PostgresTenantStore(database.sessionmaker),
            PostgresQuotaCounter(database.sessionmaker),
        ),
        max_inflight=settings.worker_max_inflight,
        authorizer=authorizer,
        audit_store=audit_store,
    )
    trigger_store = PostgresTriggerStore(database.sessionmaker)
    scheduler = TriggerScheduler(trigger_store, tasks)
    plan_service = PlanService(
        PostgresPlanStore(database.sessionmaker),
        tasks,
        audit=audit_store,
        authorizer=authorizer,
        ttl_seconds=settings.plan_approval_ttl_seconds,
    )

    bundle = build_policy_bundle(settings)
    registry = build_default_registry(
        file_root=Path(settings.file_tool_root),
        file_max_bytes=settings.file_tool_max_bytes,
        workspace_layout=settings.file_tool_workspace_layout,
    )
    client = httpx.AsyncClient(timeout=settings.remote_mcp_timeout_seconds)
    mounted = await register_remote_servers(registry, settings.remote_mcp_servers, client)
    if mounted:
        logger.info("remote MCP servers mounted: %s", ", ".join(mounted))
    access = ToolAccessController(DefaultPolicyEngine(bundle), authorizer=authorizer)
    audit = PostgresAuditStore(database.sessionmaker)
    approval_outbox = PostgresOutboxStore(database.sessionmaker)
    approvals = ApprovalService(
        PostgresApprovalStore(database.sessionmaker),
        audit,
        ttl_seconds=settings.approval_ttl_seconds,
        resume=PostgresApprovalResumer(database.sessionmaker).resume,
        authorizer=authorizer,
        outbox=approval_outbox,
    )
    gateway = McpGateway(
        registry,
        access,
        ToolExecutor(PostgresToolInvocationStore(database.sessionmaker)),
        audit,
    )
    memory = MemoryService(
        PostgresMemoryStore(database.sessionmaker),
        build_embedding_provider(
            provider=settings.embedding_provider,
            model=settings.embedding_model,
            dim=settings.embedding_dim,
            base_url=settings.embedding_base_url,
            api_key=settings.embedding_api_key,
            timeout_seconds=settings.embedding_timeout_seconds,
            proxy=settings.llm_proxy,
        ),
    )
    dispatcher = ToolDispatcher(gateway, registry=registry, access=access, telemetry=telemetry)
    model_gate = (
        asyncio.Semaphore(settings.model_concurrency) if settings.model_concurrency else None
    )
    tool_gate = asyncio.Semaphore(settings.tool_concurrency) if settings.tool_concurrency else None
    skill_catalog = load_skill_catalog(settings.skill_roster_path)
    skill_manifests = skill_catalog.manifests
    skill_selector = None
    if skill_manifests:
        reranker = (
            HttpSkillReranker(
                url=settings.skill_reranker_url,
                api_key=settings.skill_reranker_api_key,
                timeout_seconds=settings.skill_reranker_timeout_seconds,
            )
            if settings.skill_reranker_enabled
            else None
        )
        skill_selector = SkillSelector(
            reranker=reranker,
            reranker_timeout_seconds=settings.skill_reranker_timeout_seconds,
            reranker_cooldown_seconds=settings.skill_reranker_cooldown_seconds,
            limit=settings.skill_shortlist_size,
            always_on_token_budget=settings.skill_always_on_token_budget,
            instruction_tokens=skill_catalog.instruction_tokens,
        )
    runner = TaskRunner(
        database.sessionmaker,
        build_model(settings),
        max_steps=settings.worker_max_steps,
        dispatcher=dispatcher,
        approvals=approvals,
        metering=MeteringService(
            input_price_micros=settings.llm_input_usd_per_million,
            output_price_micros=settings.llm_output_usd_per_million,
            price_version=f"settings-{settings.llm_model}",
        ),
        telemetry=telemetry,
        model_gate=model_gate,
        tool_gate=tool_gate,
        skill_selector=skill_selector,
        skill_manifests=list(skill_manifests),
        skill_publisher=skill_catalog.publisher,
        memory=memory,
        memory_limit=settings.memory_recall_limit,
        memory_context_max_chars=settings.memory_context_max_chars,
        registered_harness_versions=list(settings.harness_versions),
        artifacts=LocalArtifactStore(Path(settings.artifact_dir)),
        prompt_render_mode=settings.prompt_render_mode,
        prompt_inline_limit=settings.prompt_inline_limit,
        step_timeout_seconds=settings.step_timeout_seconds,
    )
    pool = WorkerPool(
        database.attempt_queue,
        runner.handle,
        size=settings.worker_concurrency,
        lease_seconds=settings.lease_seconds,
        heartbeat_interval_seconds=settings.heartbeat_interval_seconds,
        poll_interval_seconds=settings.worker_poll_interval_seconds,
    )
    reaper = Reaper(database.attempt_queue)
    sweeper = ApprovalSweeper(
        database.sessionmaker,
        outbox=approval_outbox,
        audit=audit,
        role_grants=PostgresRoleGrantStore(database.sessionmaker),
    )
    delivery = DeliveryRecorder(
        PostgresDeliveryStore(database.sessionmaker),
        session_factory=database.sessionmaker,
        audit=audit_store,
    )
    outbox = OutboxDispatcher(
        PostgresOutboxStore(database.sessionmaker),
        WebhookNotifier(
            client,
            settings.notification_webhook_url,
            timeout_seconds=settings.notification_timeout_seconds,
            topics=APPROVAL_TOPICS,
        ),
        delivery=delivery,
        continue_on_error=True,
    )
    queue_depth = QueueDepthMonitor(database.sessionmaker, telemetry)

    pool.start()
    maintenance = [
        asyncio.create_task(
            _every(
                settings.reaper_interval_seconds,
                lambda: reaper.reclaim_expired(utc_now()),
                "reaper",
            )
        ),
        asyncio.create_task(_every(settings.outbox_interval_seconds, outbox.drain, "outbox")),
        asyncio.create_task(
            _every(
                settings.approval_sweep_interval_seconds,
                lambda: sweeper.sweep(utc_now()),
                "approval-sweeper",
            )
        ),
        asyncio.create_task(
            _every(
                settings.approval_sweep_interval_seconds,
                plan_service.sweep,
                "plan-sweeper",
            )
        ),
        asyncio.create_task(
            _every(
                settings.trigger_poll_interval_seconds,
                scheduler.tick,
                "triggers",
            )
        ),
        asyncio.create_task(
            _every(settings.queue_depth_interval_seconds, queue_depth.publish, "queue-depth")
        ),
    ]
    logger.info(
        "worker daemon started: size=%s lease=%ss",
        settings.worker_concurrency,
        settings.lease_seconds,
    )
    try:
        await (stop or asyncio.Event()).wait()
    finally:
        for task in maintenance:
            task.cancel()
        await asyncio.gather(*maintenance, return_exceptions=True)
        await pool.stop()
        await client.aclose()
        await database.dispose()


async def _every(interval: float, action, name: str) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            result = action()
            if asyncio.iscoroutine(result):
                await result
        except Exception:
            logger.exception("%s pass failed", name)
