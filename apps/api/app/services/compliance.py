"""Consent, export, anonymize, audit (ADM-01..03)."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import storage
from app.core.errors import AppError
from app.models import (
    Application,
    Candidate,
    Document,
    EmailLog,
    Note,
    OrphanStorageObject,
    ParsedProfile,
    User,
)
from app.models.compliance import AuditLog, ConsentRecord

logger = logging.getLogger(__name__)


async def write_audit(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID | None,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | None,
    diff: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    session.add(
        AuditLog(
            actor_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            diff=diff or {},
            ip=ip,
        )
    )


async def scrub_candidate_pii(
    session: AsyncSession,
    candidate: Candidate,
    *,
    soft_delete: bool = False,
    now: datetime | None = None,
) -> None:
    """Clear profile PII, redact notes/emails/parsed text, and delete stored files.

    Used by admin anonymize and retention. Continues when a storage delete fails so the
    DB scrub still completes.
    """
    stamp = now or datetime.now(UTC)
    candidate.first_name = "Anonymized"
    candidate.last_name = "Candidate"
    candidate.email = f"anon-{candidate.id}@invalid.local"
    candidate.phone = None
    candidate.linkedin_url = None
    candidate.portfolio_url = None
    candidate.current_company = None
    candidate.current_location = None
    candidate.current_title = None
    candidate.tags = []
    candidate.anonymized_at = stamp
    if soft_delete:
        candidate.deleted_at = stamp

    docs = list(
        await session.scalars(select(Document).where(Document.candidate_id == candidate.id))
    )
    failed_keys: list[str] = []
    for doc in docs:
        try:
            await storage.delete_object(doc.storage_key)
        except Exception:
            logger.warning(
                "anonymize_delete_object_failed key=%s", doc.storage_key, exc_info=True
            )
            failed_keys.append(doc.storage_key)
        doc.file_name = "redacted"
        doc.checksum = ""

    if failed_keys:
        # Same retry path as hard-delete: Celery cleanup_orphan_storage will retry.
        await session.execute(
            pg_insert(OrphanStorageObject)
            .values(
                [
                    {"storage_key": key, "reason": "candidate_anonymized", "attempts": 1}
                    for key in failed_keys
                ]
            )
            .on_conflict_do_nothing(index_elements=["storage_key"])
        )

    notes = list(await session.scalars(select(Note).where(Note.candidate_id == candidate.id)))
    for note in notes:
        note.body = "[redacted]"
        note.mentions = []

    emails = list(
        await session.scalars(select(EmailLog).where(EmailLog.candidate_id == candidate.id))
    )
    for log in emails:
        log.to_address = "redacted@invalid.local"
        log.subject = "[redacted]"
        log.body = "[redacted]"

    profiles = list(
        await session.scalars(
            select(ParsedProfile).where(ParsedProfile.candidate_id == candidate.id)
        )
    )
    for profile in profiles:
        profile.raw_text = None
        profile.data = {}
        profile.confidence = {}
        profile.corrected_data = None
        profile.error = None


async def export_candidate(
    session: AsyncSession, user: User, candidate_id: uuid.UUID
) -> dict[str, Any]:
    candidate = await session.get(Candidate, candidate_id)
    if candidate is None or candidate.org_id != user.org_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Candidate not found")
    apps = list(
        await session.scalars(select(Application).where(Application.candidate_id == candidate_id))
    )
    docs = list(
        await session.scalars(select(Document).where(Document.candidate_id == candidate_id))
    )
    consents = list(
        await session.scalars(
            select(ConsentRecord).where(ConsentRecord.candidate_id == candidate_id)
        )
    )
    await write_audit(
        session,
        actor_id=user.id,
        action="candidate.exported",
        entity_type="candidate",
        entity_id=candidate_id,
    )
    await session.commit()
    return {
        "candidate": {
            "id": str(candidate.id),
            "first_name": candidate.first_name,
            "last_name": candidate.last_name,
            "email": candidate.email,
            "phone": candidate.phone,
            "source": candidate.source.value,
        },
        "applications": [{"id": str(a.id), "reference_no": a.reference_no} for a in apps],
        "documents": [
            {"id": str(d.id), "file_name": d.file_name, "type": d.type.value} for d in docs
        ],
        "consents": [
            {"purpose": c.purpose, "version": c.version, "granted_at": c.granted_at.isoformat()}
            for c in consents
        ],
    }


async def anonymize_candidate(
    session: AsyncSession, user: User, candidate_id: uuid.UUID
) -> dict[str, str]:
    candidate = await session.get(Candidate, candidate_id)
    if candidate is None or candidate.org_id != user.org_id:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Candidate not found")
    await scrub_candidate_pii(session, candidate, soft_delete=False)
    await write_audit(
        session,
        actor_id=user.id,
        action="candidate.anonymized",
        entity_type="candidate",
        entity_id=candidate_id,
    )
    await session.commit()
    return {"id": str(candidate_id), "status": "anonymized"}


async def list_audit_logs(
    session: AsyncSession, user: User, limit: int = 100
) -> list[dict[str, Any]]:
    """Return recent audit rows for actors in the caller's org only."""
    rows = await session.scalars(
        select(AuditLog)
        .join(User, User.id == AuditLog.actor_id)
        .where(User.org_id == user.org_id)
        .order_by(AuditLog.occurred_at.desc())
        .limit(limit)
    )
    return [
        {
            "id": str(r.id),
            "action": r.action,
            "entity_type": r.entity_type,
            "entity_id": str(r.entity_id) if r.entity_id else None,
            "occurred_at": r.occurred_at.isoformat(),
        }
        for r in rows
    ]
