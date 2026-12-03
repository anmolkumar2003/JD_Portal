"""AUTH-06 / OFFER-02 hardening: search, emails, offers chain, anonymize orphans."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.models import Application, Candidate, Document, EmailLog, Job, OrphanStorageObject, User
from app.models.candidate import APPLICATION_REFERENCE_SEQ
from app.models.enums import ApplicationStatus, CandidateSource, DocumentType
from app.models.hiring import OfferStatus
from app.models.org_setup import PipelineStage
from app.services import compliance, emails, offers, search
from tests.conftest import login

pytestmark = pytest.mark.usefixtures("db")


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _user(db: async_sessionmaker[AsyncSession], handle: str) -> User:
    async with db() as session:
        user = await session.scalar(select(User).where(User.email.startswith(f"{handle}@")))
        assert user is not None
        return user


async def _job(db: async_sessionmaker[AsyncSession], slug: str) -> Job:
    async with db() as session:
        job = await session.scalar(select(Job).where(Job.slug == slug))
        assert job is not None
        return job


async def _next_reference(session: AsyncSession) -> str:
    sequence = int(await session.scalar(select(APPLICATION_REFERENCE_SEQ.next_value())) or 0)
    return f"APP-AUTH06-{sequence:06d}"


async def _candidate_on_job(
    db: async_sessionmaker[AsyncSession], *, email: str, job_slug: str
) -> Candidate:
    async with db() as session:
        job = await session.scalar(select(Job).where(Job.slug == job_slug))
        assert job is not None
        stage = await session.scalar(
            select(PipelineStage).where(PipelineStage.org_id == job.org_id).limit(1)
        )
        assert stage is not None
        candidate = Candidate(
            org_id=job.org_id,
            first_name="Scoped",
            last_name="Candidate",
            email=email.lower(),
            phone="+91 90000 11111",
            source=CandidateSource.MANUAL,
        )
        session.add(candidate)
        await session.flush()
        session.add(
            Application(
                candidate_id=candidate.id,
                job_id=job.id,
                stage_id=stage.id,
                reference_no=await _next_reference(session),
                status=ApplicationStatus.ACTIVE,
                applied_at=datetime.now(UTC),
                stage_entered_at=datetime.now(UTC),
            )
        )
        await session.commit()
        await session.refresh(candidate)
        return candidate


# --- Search -----------------------------------------------------------------------------------


async def test_global_search_hides_unassigned_candidates_from_manager(
    db: async_sessionmaker[AsyncSession],
) -> None:
    manager = await _user(db, "manager")
    # content-writer is recruiter-only in seed (not visible to manager).
    hidden = await _candidate_on_job(
        db, email="hidden-search@example.com", job_slug="content-writer"
    )
    visible = await _candidate_on_job(
        db, email="visible-search@example.com", job_slug="senior-android-developer"
    )

    async with db() as session:
        user = await session.get(User, manager.id)
        assert user is not None
        result = await search.global_search(session, user, "Scoped")

    ids = {c["id"] for c in result["candidates"]}
    assert str(visible.id) in ids
    assert str(hidden.id) not in ids


# --- Emails -----------------------------------------------------------------------------------


async def test_list_emails_404_for_manager_without_job_access(
    db: async_sessionmaker[AsyncSession],
) -> None:
    manager = await _user(db, "manager")
    candidate = await _candidate_on_job(
        db, email="email-hidden@example.com", job_slug="content-writer"
    )
    async with db() as session:
        session.add(
            EmailLog(
                candidate_id=candidate.id,
                to_address=candidate.email,
                subject="Hello",
                body="Body",
                status="sent",
            )
        )
        await session.commit()
        user = await session.get(User, manager.id)
        assert user is not None
        with pytest.raises(AppError) as exc:
            await emails.list_candidate_emails(session, user, candidate.id)
        assert exc.value.status_code == 404


async def test_list_emails_ok_for_manager_with_job_access(
    db: async_sessionmaker[AsyncSession],
) -> None:
    manager = await _user(db, "manager")
    candidate = await _candidate_on_job(
        db, email="email-visible@example.com", job_slug="senior-android-developer"
    )
    async with db() as session:
        session.add(
            EmailLog(
                candidate_id=candidate.id,
                to_address=candidate.email,
                subject="Hello",
                body="Body",
                status="sent",
            )
        )
        await session.commit()
        user = await session.get(User, manager.id)
        assert user is not None
        rows = await emails.list_candidate_emails(session, user, candidate.id)
    assert len(rows) == 1
    assert rows[0].subject == "Hello"


# --- Offers -----------------------------------------------------------------------------------


async def test_offer_status_and_approval_chain(
    db: async_sessionmaker[AsyncSession],
) -> None:
    recruiter = await _user(db, "recruiter")
    manager = await _user(db, "manager")
    hradmin = await _user(db, "hradmin")
    job = await _job(db, "senior-android-developer")
    candidate = await _candidate_on_job(
        db, email="offer-chain@example.com", job_slug="senior-android-developer"
    )

    async with db() as session:
        app = await session.scalar(
            select(Application).where(
                Application.candidate_id == candidate.id, Application.job_id == job.id
            )
        )
        assert app is not None
        rec = await session.get(User, recruiter.id)
        mgr = await session.get(User, manager.id)
        admin = await session.get(User, hradmin.id)
        assert rec is not None and mgr is not None and admin is not None

        created = await offers.create_offer(
            session,
            rec,
            application_id=app.id,
            designation="Engineer",
            ctc_breakdown={"base": 1000000},
            joining_date=None,
            approval_chain=[{"user_id": str(mgr.id)}],
        )
        offer_id = uuid.UUID(created["id"])

        with pytest.raises(AppError) as bad_status:
            await offers.approve_offer(session, mgr, offer_id)
        assert bad_status.value.code == "invalid_status"

        await offers.submit_for_approval(session, rec, offer_id)

        with pytest.raises(AppError) as not_in_chain:
            await offers.approve_offer(session, admin, offer_id)
        assert not_in_chain.value.status_code == 403

        approved = await offers.approve_offer(session, mgr, offer_id)
        assert approved["status"] == OfferStatus.APPROVED.value


async def test_accept_rejects_draft_offer(db: async_sessionmaker[AsyncSession]) -> None:
    recruiter = await _user(db, "recruiter")
    job = await _job(db, "senior-android-developer")
    candidate = await _candidate_on_job(
        db, email="offer-draft@example.com", job_slug="senior-android-developer"
    )
    async with db() as session:
        app = await session.scalar(
            select(Application).where(
                Application.candidate_id == candidate.id, Application.job_id == job.id
            )
        )
        assert app is not None
        rec = await session.get(User, recruiter.id)
        assert rec is not None
        created = await offers.create_offer(
            session,
            rec,
            application_id=app.id,
            designation="Engineer",
            ctc_breakdown={},
            joining_date=None,
            approval_chain=[],
        )
        with pytest.raises(AppError) as exc:
            await offers.accept_offer(session, rec, uuid.UUID(created["id"]))
        assert exc.value.code == "invalid_status"


# --- Anonymize orphans ------------------------------------------------------------------------


async def test_scrub_queues_orphan_when_storage_delete_fails(
    db: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    candidate = await _candidate_on_job(
        db, email="scrub-orphan@example.com", job_slug="senior-android-developer"
    )
    key = f"{candidate.org_id}/{candidate.id}/{uuid.uuid4()}.pdf"

    async def boom(storage_key: str) -> None:
        raise RuntimeError("minio down")

    monkeypatch.setattr("app.core.storage.delete_object", boom)

    async with db() as session:
        session.add(
            Document(
                candidate_id=candidate.id,
                type=DocumentType.CV,
                file_name="cv.pdf",
                mime_type="application/pdf",
                size=10,
                storage_key=key,
                checksum="abc",
                is_primary=True,
            )
        )
        await session.commit()
        row = await session.get(Candidate, candidate.id)
        assert row is not None
        await compliance.scrub_candidate_pii(session, row, soft_delete=False)
        await session.commit()

        orphan = await session.scalar(
            select(OrphanStorageObject).where(OrphanStorageObject.storage_key == key)
        )
        assert orphan is not None
        assert orphan.reason == "candidate_anonymized"
        refreshed = await session.get(Candidate, candidate.id)
        assert refreshed is not None
        assert refreshed.first_name == "Anonymized"
        assert refreshed.email.startswith("anon-")


async def test_anonymize_endpoint_admin_only(
    client: AsyncClient, db: async_sessionmaker[AsyncSession]
) -> None:
    candidate = await _candidate_on_job(
        db, email="anon-http@example.com", job_slug="senior-android-developer"
    )
    token = await login(client, "recruiter")
    denied = await client.post(
        f"/api/v1/candidates/{candidate.id}/anonymize", headers=_auth(token)
    )
    assert denied.status_code == 403

    admin = await login(client, "hradmin")
    ok = await client.post(
        f"/api/v1/candidates/{candidate.id}/anonymize", headers=_auth(admin)
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "anonymized"
