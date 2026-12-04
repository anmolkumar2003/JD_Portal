"""Performance budgets for hang diagnosis (candidates list, dashboard, search)."""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Application, Candidate, Job, User
from app.models.enums import (
    ApplicationStatus,
    CandidateSource,
    EmploymentType,
    JobStatus,
    StageType,
    WorkMode,
)
from app.models.org_setup import Department, PipelineStage
from app.seed_demo import DEMO_EMAIL_DOMAIN
from tests.conftest import login

TARGET = 1000
LIST_BUDGET_MS = 750
DASH_BUDGET_MS = 500
SEARCH_BUDGET_MS = 750


async def _ensure_load(session: AsyncSession) -> None:
    user = await session.scalar(select(User).where(User.email == f"hradmin@{DEMO_EMAIL_DOMAIN}"))
    assert user is not None
    org_id = user.org_id
    count = int(
        await session.scalar(
            select(func.count()).select_from(Candidate).where(Candidate.org_id == org_id)
        )
        or 0
    )
    if count >= TARGET:
        return

    dept = await session.scalar(select(Department).where(Department.org_id == org_id).limit(1))
    job = await session.scalar(select(Job).where(Job.org_id == org_id, Job.slug == "perf-hang-job"))
    if job is None:
        job = Job(
            org_id=org_id,
            title="Perf Hang Job",
            slug="perf-hang-job",
            status=JobStatus.OPEN,
            department_id=dept.id if dept else None,
            created_by=user.id,
            description="perf",
            work_mode=WorkMode.REMOTE,
            employment_type=EmploymentType.FULL_TIME,
            published_at=datetime.now(UTC),
        )
        session.add(job)
        await session.flush()

    stage = await session.scalar(
        select(PipelineStage).where(
            PipelineStage.org_id == org_id,
            PipelineStage.type == StageType.APPLIED,
        )
    )
    assert stage is not None
    now = datetime.now(UTC)
    for i in range(count, TARGET):
        c = Candidate(
            org_id=org_id,
            email=f"perf{i:04d}-{uuid.uuid4().hex[:8]}@example.com",
            first_name=f"Perf{i}",
            last_name="Hang",
            source=CandidateSource.CAREER_SITE,
            consent_given_at=now,
            consent_version="2026-01",
            total_experience_years=Decimal("3"),
        )
        session.add(c)
        await session.flush()
        session.add(
            Application(
                candidate_id=c.id,
                job_id=job.id,
                stage_id=stage.id,
                reference_no=f"PERF-{i:06d}",
                status=ApplicationStatus.ACTIVE,
                applied_at=now - timedelta(days=i % 40),
                stage_entered_at=now,
                assigned_recruiter_id=user.id,
            )
        )
        if (i + 1) % 200 == 0:
            await session.commit()
    await session.commit()


@pytest.fixture
async def perf_ready(client: AsyncClient, db: async_sessionmaker[AsyncSession]) -> str:
    """Seed once and return a single access token for all budgets in this module."""
    async with db() as session:
        await _ensure_load(session)
    return await login(client, "hradmin")


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _timed(client: AsyncClient, token: str, method: str, path: str, **kw: Any) -> float:
    t0 = time.perf_counter()
    resp = await client.request(method, path, headers=_auth(token), **kw)
    assert resp.status_code == 200, resp.text[:300]
    return (time.perf_counter() - t0) * 1000


@pytest.mark.asyncio
async def test_hang_endpoint_budgets(client: AsyncClient, perf_ready: str) -> None:
    list_ms = await _timed(
        client, perf_ready, "GET", "/api/v1/applications", params={"page": 1, "page_size": 50}
    )
    dash_ms = await _timed(client, perf_ready, "GET", "/api/v1/analytics/overview")
    search_ms = await _timed(client, perf_ready, "GET", "/api/v1/search", params={"q": "Perf"})
    assert list_ms < LIST_BUDGET_MS, f"list {list_ms:.1f}ms > {LIST_BUDGET_MS}ms"
    assert dash_ms < DASH_BUDGET_MS, f"dashboard {dash_ms:.1f}ms > {DASH_BUDGET_MS}ms"
    assert search_ms < SEARCH_BUDGET_MS, f"search {search_ms:.1f}ms > {SEARCH_BUDGET_MS}ms"
