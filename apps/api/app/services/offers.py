"""Offers and hired flow (OFFER-01..03, OFFER-05)."""

from __future__ import annotations

import io
import uuid
from datetime import UTC, date, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import storage
from app.core.deps import can_access_job, scope_jobs_query
from app.core.errors import AppError
from app.models import Application, Candidate, Document, Job, PipelineStage, User
from app.models.enums import ApplicationStatus, DocumentType, StageType
from app.models.hiring import Offer, OfferStatus
from app.services.jobs import consume_job_opening


def _offer_out(
    offer: Offer,
    *,
    candidate_id: uuid.UUID | None = None,
    job_title: str | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(offer.id),
        "application_id": str(offer.application_id),
        "designation": offer.designation,
        "ctc_breakdown": offer.ctc_breakdown or {},
        "joining_date": offer.joining_date.isoformat() if offer.joining_date else None,
        "status": offer.status.value,
        "approval_chain": list(offer.approval_chain or []),
        "document_id": str(offer.document_id) if offer.document_id else None,
        "sent_at": offer.sent_at.isoformat() if offer.sent_at else None,
        "responded_at": offer.responded_at.isoformat() if offer.responded_at else None,
        "created_by": str(offer.created_by),
        "created_at": offer.created_at.isoformat() if getattr(offer, "created_at", None) else None,
    }
    if candidate_id is not None:
        out["candidate_id"] = str(candidate_id)
    if job_title is not None:
        out["job_title"] = job_title
    return out


async def list_offers(
    session: AsyncSession,
    user: User,
    *,
    application_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    """List offers the caller may see (AUTH-06 via job access)."""
    stmt = (
        select(Offer, Application.candidate_id, Job.title)
        .join(Application, Application.id == Offer.application_id)
        .join(Job, Job.id == Application.job_id)
        .where(Job.org_id == user.org_id, Job.deleted_at.is_(None))
        .order_by(Offer.created_at.desc())
        .limit(100)
    )
    stmt = scope_jobs_query(user, stmt)
    if application_id is not None:
        stmt = stmt.where(Offer.application_id == application_id)
    rows = (await session.execute(stmt)).all()
    return [
        _offer_out(offer, candidate_id=candidate_id, job_title=job_title)
        for offer, candidate_id, job_title in rows
    ]


def _render_offer_pdf(
    *,
    candidate_name: str,
    designation: str,
    ctc: dict[str, Any],
    joining_date: date | None,
) -> bytes:
    """Generate a simple offer letter PDF locally (reportlab)."""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
    except ImportError:
        # Fallback plain-text "PDF" bytes for environments without reportlab
        text = (
            f"Offer Letter\n\nDear {candidate_name},\n\n"
            f"We are pleased to offer you the role of {designation}.\n"
            f"CTC: {ctc}\nJoining: {joining_date}\n"
        )
        return text.encode("utf-8")

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _, height = A4
    y = height - 72
    c.setFont("Helvetica-Bold", 16)
    c.drawString(72, y, "Offer of Employment")
    y -= 36
    c.setFont("Helvetica", 11)
    for line in [
        f"Dear {candidate_name},",
        "",
        f"We are pleased to offer you the position of {designation}.",
        f"Compensation (CTC breakdown): {ctc}",
        f"Proposed joining date: {joining_date or 'TBD'}",
        "",
        "This offer is subject to standard background checks and approvals.",
        "",
        "Sincerely,",
        "People Operations",
    ]:
        c.drawString(72, y, line[:100])
        y -= 18
    c.showPage()
    c.save()
    return buf.getvalue()


async def _load_accessible_offer(
    session: AsyncSession, user: User, offer_id: uuid.UUID
) -> tuple[Offer, Application]:
    """Return offer + application or 404 (AUTH-06: no probing across jobs)."""
    offer = await session.get(Offer, offer_id)
    if offer is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Offer not found")
    app = await session.get(Application, offer.application_id)
    if app is None or not await can_access_job(session, user, app.job_id):
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Offer not found")
    return offer, app


def _require_status(offer: Offer, allowed: set[OfferStatus], message: str) -> None:
    if offer.status not in allowed:
        raise AppError(status.HTTP_400_BAD_REQUEST, "invalid_status", message)


def _chain_user_ids(chain: list[dict[str, Any]]) -> set[uuid.UUID]:
    """Accept common keys used in offer approval_chain JSON entries."""
    ids: set[uuid.UUID] = set()
    for step in chain:
        raw = step.get("user_id") or step.get("approver_id") or step.get("id")
        if raw is None:
            continue
        try:
            ids.add(uuid.UUID(str(raw)))
        except ValueError:
            continue
    return ids


def _ensure_approver_in_chain(offer: Offer, user: User) -> None:
    """OFFER-02: when a chain is set, only listed users may approve."""
    chain = list(offer.approval_chain or [])
    if not chain:
        return
    if user.id not in _chain_user_ids(chain):
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "forbidden",
            "You are not in this offer's approval chain",
        )


async def create_offer(
    session: AsyncSession,
    user: User,
    *,
    application_id: uuid.UUID,
    designation: str,
    ctc_breakdown: dict[str, Any],
    joining_date: date | None,
    approval_chain: list[dict[str, Any]],
) -> dict[str, Any]:
    app = await session.get(Application, application_id)
    if app is None or not await can_access_job(session, user, app.job_id):
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Application not found")
    offer = Offer(
        application_id=application_id,
        designation=designation,
        ctc_breakdown=ctc_breakdown,
        joining_date=joining_date,
        approval_chain=approval_chain,
        created_by=user.id,
        status=OfferStatus.DRAFT,
    )
    session.add(offer)
    await session.commit()
    await session.refresh(offer)
    return _offer_out(offer)


async def submit_for_approval(
    session: AsyncSession, user: User, offer_id: uuid.UUID
) -> dict[str, Any]:
    offer, _app = await _load_accessible_offer(session, user, offer_id)
    _require_status(offer, {OfferStatus.DRAFT}, "Only draft offers can be submitted for approval")
    offer.status = OfferStatus.PENDING_APPROVAL
    await session.commit()
    return _offer_out(offer)


async def approve_offer(session: AsyncSession, user: User, offer_id: uuid.UUID) -> dict[str, Any]:
    offer, _app = await _load_accessible_offer(session, user, offer_id)
    _require_status(
        offer, {OfferStatus.PENDING_APPROVAL}, "Only pending offers can be approved"
    )
    _ensure_approver_in_chain(offer, user)
    offer.status = OfferStatus.APPROVED
    await session.commit()
    return _offer_out(offer)


async def send_offer(session: AsyncSession, user: User, offer_id: uuid.UUID) -> dict[str, Any]:
    offer, app = await _load_accessible_offer(session, user, offer_id)
    _require_status(
        offer, {OfferStatus.APPROVED, OfferStatus.SENT}, "Offer not approved"
    )
    candidate = await session.get(Candidate, app.candidate_id)
    if candidate is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Candidate not found")

    pdf = _render_offer_pdf(
        candidate_name=f"{candidate.first_name} {candidate.last_name}",
        designation=offer.designation,
        ctc=offer.ctc_breakdown,
        joining_date=offer.joining_date,
    )
    document_id = uuid.uuid4()
    storage_key = f"{user.org_id}/{candidate.id}/{document_id}.pdf"
    await storage.put_object(storage_key, pdf, "application/pdf")
    session.add(
        Document(
            id=document_id,
            candidate_id=candidate.id,
            application_id=app.id,
            type=DocumentType.OFFER,
            file_name=f"offer-{offer.designation.replace(' ', '-')}.pdf",
            mime_type="application/pdf",
            size=len(pdf),
            storage_key=storage_key,
            checksum="",
            is_primary=False,
        )
    )
    offer.document_id = document_id
    offer.status = OfferStatus.SENT
    offer.sent_at = datetime.now(UTC)
    await session.commit()
    out = _offer_out(offer)
    out["document_id"] = str(document_id)
    return out


async def accept_offer(session: AsyncSession, user: User, offer_id: uuid.UUID) -> dict[str, Any]:
    """OFFER-05: mark hired, decrement openings, auto-close job at zero."""
    offer, app = await _load_accessible_offer(session, user, offer_id)
    _require_status(offer, {OfferStatus.SENT}, "Only sent offers can be accepted")
    job = await session.get(Job, app.job_id)
    if job is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Job not found")

    hired_stage = await session.scalar(
        select(PipelineStage).where(
            PipelineStage.org_id == user.org_id, PipelineStage.type == StageType.HIRED
        )
    )
    already_hired = app.status == ApplicationStatus.HIRED
    offer.status = OfferStatus.ACCEPTED
    offer.responded_at = datetime.now(UTC)
    app.status = ApplicationStatus.HIRED
    if hired_stage:
        app.stage_id = hired_stage.id
        app.stage_entered_at = datetime.now(UTC)
    # Avoid double-counting when the pipeline already moved them to Hired.
    if not already_hired:
        consume_job_opening(job)
    await session.commit()
    out = _offer_out(offer)
    out["job_openings"] = job.openings
    out["job_status"] = job.status.value
    return out
