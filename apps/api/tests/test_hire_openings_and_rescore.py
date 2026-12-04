"""Hire openings (OFFER-05) and JD rescore enqueue (CV-10)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Application, Candidate, Job, User
from app.models.candidate import APPLICATION_REFERENCE_SEQ
from app.models.enums import ApplicationStatus, CandidateSource, JobStatus, StageType
from app.models.org_setup import PipelineStage
from app.schemas.application import StagePatch
from app.schemas.job import RequirementsIn, Skill
from app.services import applications, jobs

pytestmark = pytest.mark.usefixtures("db")


async def _next_reference(session: AsyncSession) -> str:
    sequence = int(await session.scalar(select(APPLICATION_REFERENCE_SEQ.next_value())) or 0)
    return f"APP-HIRE-{sequence:06d}"


async def test_move_to_hired_decrements_openings(
    db: async_sessionmaker[AsyncSession],
) -> None:
    async with db() as session:
        recruiter = await session.scalar(select(User).where(User.email.startswith("recruiter@")))
        job = await session.scalar(select(Job).where(Job.slug == "senior-android-developer"))
        assert recruiter and job
        hired = await session.scalar(
            select(PipelineStage).where(
                PipelineStage.org_id == job.org_id, PipelineStage.type == StageType.HIRED
            )
        )
        assert hired
        before = job.openings
        candidate = Candidate(
            org_id=job.org_id,
            first_name="Hire",
            last_name="Seat",
            email=f"hire-seat-{uuid.uuid4().hex[:8]}@example.com",
            source=CandidateSource.MANUAL,
        )
        session.add(candidate)
        await session.flush()
        app = Application(
            candidate_id=candidate.id,
            job_id=job.id,
            stage_id=(
                await session.scalar(
                    select(PipelineStage.id).where(
                        PipelineStage.org_id == job.org_id, PipelineStage.type == StageType.APPLIED
                    )
                )
            ),
            reference_no=await _next_reference(session),
            status=ApplicationStatus.ACTIVE,
            applied_at=datetime.now(UTC),
            stage_entered_at=datetime.now(UTC),
        )
        session.add(app)
        await session.commit()
        app_id = app.id
        user_id = recruiter.id
        job_id = job.id

    async with db() as session:
        user = await session.get(User, user_id)
        assert user is not None
        await applications.move_stage(session, user, app_id, StagePatch(stage_id=hired.id))
        refreshed = await session.get(Job, job_id)
        assert refreshed is not None
        assert refreshed.openings == before - 1
        if refreshed.openings == 0:
            assert refreshed.status == JobStatus.FILLED


async def test_second_hire_does_not_double_count(
    db: async_sessionmaker[AsyncSession],
) -> None:
    """Moving within Hired (no-op) or accepting after already hired must not re-consume."""
    async with db() as session:
        recruiter = await session.scalar(select(User).where(User.email.startswith("recruiter@")))
        job = await session.scalar(select(Job).where(Job.slug == "shopify-developer"))
        assert recruiter and job
        hired = await session.scalar(
            select(PipelineStage).where(
                PipelineStage.org_id == job.org_id, PipelineStage.type == StageType.HIRED
            )
        )
        assert hired
        job.openings = 2
        candidate = Candidate(
            org_id=job.org_id,
            first_name="Once",
            last_name="Hired",
            email=f"once-hired-{uuid.uuid4().hex[:8]}@example.com",
            source=CandidateSource.MANUAL,
        )
        session.add(candidate)
        await session.flush()
        applied = await session.scalar(
            select(PipelineStage.id).where(
                PipelineStage.org_id == job.org_id, PipelineStage.type == StageType.APPLIED
            )
        )
        app = Application(
            candidate_id=candidate.id,
            job_id=job.id,
            stage_id=applied,
            reference_no=await _next_reference(session),
            status=ApplicationStatus.ACTIVE,
            applied_at=datetime.now(UTC),
            stage_entered_at=datetime.now(UTC),
        )
        session.add(app)
        await session.commit()
        app_id, user_id, job_id, hired_id = app.id, recruiter.id, job.id, hired.id

    async with db() as session:
        user = await session.get(User, user_id)
        assert user is not None
        await applications.move_stage(session, user, app_id, StagePatch(stage_id=hired_id))
        mid = await session.get(Job, job_id)
        assert mid is not None
        assert mid.openings == 1
        # Same stage again: no further decrement.
        await applications.move_stage(session, user, app_id, StagePatch(stage_id=hired_id))
        end = await session.get(Job, job_id)
        assert end is not None
        assert end.openings == 1


async def test_replace_requirements_enqueues_rescore(
    db: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    called: list[str] = []

    class _Task:
        @staticmethod
        def delay(job_id: str) -> MagicMock:
            called.append(job_id)
            return MagicMock()

    monkeypatch.setattr("app.workers.tasks.rescore_job", _Task)

    async with db() as session:
        recruiter = await session.scalar(select(User).where(User.email.startswith("recruiter@")))
        job = await session.scalar(select(Job).where(Job.slug == "senior-android-developer"))
        assert recruiter and job
        job_id = job.id
        user = await session.get(User, recruiter.id)
        assert user is not None
        await jobs.replace_requirements(
            session,
            user,
            job_id,
            RequirementsIn(
                required_skills=[Skill(name="Kotlin", weight=1.0)],
                preferred_skills=[],
                min_experience=Decimal("5"),
                max_experience=Decimal("10"),
                education_level="Bachelor's",
            ),
        )

    assert called == [str(job_id)]
