"""Role grant stores: durable tenant grants that feed the PDP snapshot."""

from collections.abc import Iterable
from datetime import UTC, datetime

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.domain.roles import RoleGrant
from aegisloop.infrastructure.persistence.tables import authz_grants


class InMemoryRoleGrantStore:
    def __init__(self) -> None:
        self._rows: dict[tuple[str, str, str], RoleGrant] = {}

    async def grant(self, grant: RoleGrant) -> None:
        self._rows[(grant.tenant_id, grant.subject, grant.role)] = grant

    async def revoke(self, tenant_id: str, subject: str, role: str) -> bool:
        return self._rows.pop((tenant_id, subject, role), None) is not None

    async def list_grants(self, tenant_id: str, subject: str | None = None) -> list[RoleGrant]:
        rows = [
            grant
            for grant in self._rows.values()
            if grant.tenant_id == tenant_id and (subject is None or grant.subject == subject)
        ]
        return sorted(rows, key=lambda row: (row.subject, row.role))

    async def all_grants(self) -> list[RoleGrant]:
        return sorted(self._rows.values(), key=lambda row: (row.tenant_id, row.subject, row.role))


class PostgresRoleGrantStore:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessionmaker = sessionmaker

    async def grant(self, grant: RoleGrant) -> None:
        async with self._sessionmaker() as session:
            statement = pg_insert(authz_grants).values(
                tenant_id=grant.tenant_id,
                subject=grant.subject,
                role=grant.role,
                granted_by=grant.granted_by,
                created_at=grant.created_at,
            )
            await session.execute(
                statement.on_conflict_do_update(
                    index_elements=["tenant_id", "subject", "role"],
                    set_={"granted_by": grant.granted_by, "created_at": grant.created_at},
                )
            )
            await session.commit()

    async def revoke(self, tenant_id: str, subject: str, role: str) -> bool:
        async with self._sessionmaker() as session:
            result = await session.execute(
                sa.delete(authz_grants).where(
                    authz_grants.c.tenant_id == tenant_id,
                    authz_grants.c.subject == subject,
                    authz_grants.c.role == role,
                )
            )
            await session.commit()
            return bool(result.rowcount)

    async def list_grants(self, tenant_id: str, subject: str | None = None) -> list[RoleGrant]:
        query = sa.select(authz_grants).where(authz_grants.c.tenant_id == tenant_id)
        if subject is not None:
            query = query.where(authz_grants.c.subject == subject)
        async with self._sessionmaker() as session:
            rows = (await session.execute(query)).mappings().all()
        return [_row_to_grant(row) for row in rows]

    async def all_grants(self) -> list[RoleGrant]:
        async with self._sessionmaker() as session:
            rows = (await session.execute(sa.select(authz_grants))).mappings().all()
        return [_row_to_grant(row) for row in rows]


def _row_to_grant(row) -> RoleGrant:
    created_at = row["created_at"]
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=UTC)
    return RoleGrant(
        tenant_id=row["tenant_id"],
        subject=row["subject"],
        role=row["role"],
        granted_by=row["granted_by"],
        created_at=created_at,
    )


def grants_to_mapping(grants: Iterable[RoleGrant]) -> dict[str, dict[str, set[str]]]:
    mapping: dict[str, dict[str, set[str]]] = {}
    for grant in grants:
        mapping.setdefault(grant.tenant_id, {}).setdefault(grant.subject, set()).add(grant.role)
    return mapping


__all__ = [
    "InMemoryRoleGrantStore",
    "PostgresRoleGrantStore",
    "grants_to_mapping",
]


def utc_role_timestamp() -> datetime:
    return datetime.now(UTC)
