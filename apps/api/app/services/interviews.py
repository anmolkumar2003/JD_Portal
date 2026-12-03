"""Interview scheduling and scorecards (INT-01..04, INT-06)."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import ORG_WIDE_JOB_ROLES, can_access_job, scope_jobs_query
from app.core.errors import AppError
from app.models import Application, Candidate, Job, User
from app.models.interviews import (
    Interview,
    InterviewMode,
    InterviewPanel,
    InterviewStatus,
    InterviewType,
    Recommendation,
    Scorecard,
)
from app.schemas.comms import EmailSendIn
from app.services.compliance import write_audit
from app.services.emails import send_candidate_email
from app.workers.tasks import send_email

logger = logging.getLogger(__name__)

_MUTABLE = frozenset({InterviewStatus.SCHEDULED, InterviewStatus.RESCHEDULED})


def _interview_out(
    interview: Interview,
    *,
    candidate_name: str | None = None,
    candidate_id: uuid.UUID | None = None,
    job_title: str | None = None,
    application_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(interview.id),
        "application_id": str(application_id or interview.application_id),
        "round_name": interview.round_name,
        "type": interview.type.value,
        "mode": interview.mode.value,
        "scheduled_at": interview.scheduled_at.isoformat(),
        "duration_min": interview.duration_min,
        "meeting_link": interview.meeting_link,
        "location": interview.location,
        "status": interview.status.value,
    }
    if candidate_name is not None:
        out["candidate"] = candidate_name
    if candidate_id is not None:
        out["candidate_id"] = str(candidate_id)
    if job_title is not None:
        out["job_title"] = job_title
    return out


def _ics(
    interview: Interview,
    candidate_name: str,
    job_title: str,
    *,
    cancelled: bool = False,
    sequence: int = 0,
) -> str:
    uid = f"{interview.id}@hr-portal.local"
    start = interview.scheduled_at.strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//HR Portal//EN",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"SEQUENCE:{sequence}",
        f"DTSTAMP:{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}",
        f"DTSTART:{start}",
        f"SUMMARY:{interview.round_name} — {job_title}",
        f"DESCRIPTION:Interview with {candidate_name}",
        f"LOCATION:{interview.meeting_link or interview.location or ''}",
    ]
    if cancelled:
        lines.append("STATUS:CANCELLED")
    lines.extend(["END:VEVENT", "END:VCALENDAR"])
    return "\n".join(lines)


async def _load_mutable_interview(
    session: AsyncSession, user: User, interview_id: uuid.UUID
) -> tuple[Interview, Application, Candidate | None, Job | None]:
    interview = await session.get(Interview, interview_id)
    if interview is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Interview not found")
    app = await session.get(Application, interview.application_id)
    if app is None or not await can_access_job(session, user, app.job_id):
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Interview not found")
    if interview.status not in _MUTABLE:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "invalid_status",
            "Only scheduled interviews can be changed",
        )
    candidate = await session.get(Candidate, app.candidate_id)
    job = await session.get(Job, app.job_id)
    return interview, app, candidate, job


async def _notify_panel_and_candidate(
    session: AsyncSession,
    user: User,
    *,
    interview: Interview,
    app: Application,
    candidate: Candidate | None,
    job: Job | None,
    subject: str,
    body_prefix: str,
    cancelled: bool = False,
    sequence: int = 0,
) -> None:
    if candidate is None or job is None:
        return
    name = f"{candidate.first_name} {candidate.last_name}"
    ics = _ics(interview, name, job.title, cancelled=cancelled, sequence=sequence)
    panel_ids = list(
        await session.scalars(
            select(InterviewPanel.user_id).where(InterviewPanel.interview_id == interview.id)
        )
    )
    for uid in panel_ids:
        panel_user = await session.get(User, uid)
        if panel_user is None:
            continue
        try:
            send_email.delay(panel_user.email, subject, f"{body_prefix}\n\n{ics}")
        except Exception:
            logger.warning("Could not queue panel interview email", exc_info=True)
    try:
        await send_candidate_email(
            session,
            user,
            EmailSendIn(
                candidate_id=candidate.id,
                application_id=app.id,
                subject=subject,
                body=f"Hi {candidate.first_name},\n\n{body_prefix}\n\n{ics}",
            ),
        )
    except Exception:
        logger.warning("Could not send interview email to the candidate", exc_info=True)


async def create_interview(
    session: AsyncSession,
    user: User,
    *,
    application_id: uuid.UUID,
    round_name: str,
    type: InterviewType,
    mode: InterviewMode,
    scheduled_at: datetime,
    duration_min: int,
    panel_user_ids: list[uuid.UUID],
    meeting_link: str | None = None,
    location: str | None = None,
) -> dict[str, Any]:
    app = await session.get(Application, application_id)
    if app is None or not await can_access_job(session, user, app.job_id):
        raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Application not found")
    interview = Interview(
        application_id=application_id,
        round_name=round_name,
        type=type,
        mode=mode,
        scheduled_at=scheduled_at,
        duration_min=duration_min,
        meeting_link=meeting_link,
        location=location,
        created_by=user.id,
    )
    session.add(interview)
    await session.flush()
    for uid in panel_user_ids:
        session.add(InterviewPanel(interview_id=interview.id, user_id=uid))
    await session.commit()
    await session.refresh(interview)

    candidate = await session.get(Candidate, app.candidate_id)
    job = await session.get(Job, app.job_id)
    if candidate and job:
        ics = _ics(interview, f"{candidate.first_name} {candidate.last_name}", job.title)
        for uid in panel_user_ids:
            panel_user = await session.get(User, uid)
            if panel_user:
                try:
                    send_email.delay(
                        panel_user.email,
                        f"Interview: {interview.round_name}",
                        f"You are on the panel.\n\n{ics}",
                    )
                except Exception:
                    logger.warning("Could not queue the panel invite", exc_info=True)
        try:
            await send_candidate_email(
                session,
                user,
                EmailSendIn(
                    candidate_id=candidate.id,
                    application_id=app.id,
                    subject=f"Interview scheduled: {interview.round_name}",
                    body=f"Hi {candidate.first_name},\n\nYour interview is scheduled.\n\n{ics}",
                ),
            )
        except Exception:
            logger.warning("Could not send the interview email to the candidate", exc_info=True)

    return _interview_out(
        interview,
        candidate_name=f"{candidate.first_name} {candidate.last_name}" if candidate else None,
        candidate_id=candidate.id if candidate else None,
        job_title=job.title if job else None,
        application_id=app.id,
    )


async def list_interviews(
    session: AsyncSession,
    user: User,
    *,
    application_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    """List interviews: by application, org-wide for recruiters/admins, else panel ('mine')."""
    if application_id is not None:
        app = await session.get(Application, application_id)
        if app is None or not await can_access_job(session, user, app.job_id):
            raise AppError(status.HTTP_404_NOT_FOUND, "not_found", "Application not found")
        rows = (
            await session.execute(
                select(Interview, Application, Candidate, Job)
                .join(Application, Application.id == Interview.application_id)
                .join(Candidate, Candidate.id == Application.candidate_id)
                .join(Job, Job.id == Application.job_id)
                .where(Interview.application_id == application_id)
                .order_by(Interview.scheduled_at.desc())
            )
        ).all()
    elif user.role in ORG_WIDE_JOB_ROLES:
        stmt = (
            select(Interview, Application, Candidate, Job)
            .join(Application, Application.id == Interview.application_id)
            .join(Candidate, Candidate.id == Application.candidate_id)
            .join(Job, Job.id == Application.job_id)
            .order_by(Interview.scheduled_at.desc())
            .limit(100)
        )
        rows = (await session.execute(scope_jobs_query(user, stmt))).all()
    else:
        return await my_interviews(session, user)

    return [
        _interview_out(
            interview,
            candidate_name=f"{candidate.first_name} {candidate.last_name}",
            candidate_id=candidate.id,
            job_title=job.title,
            application_id=app.id,
        )
        for interview, app, candidate, job in rows
    ]


async def my_interviews(session: AsyncSession, user: User) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(Interview, Application, Candidate, Job)
            .join(InterviewPanel, InterviewPanel.interview_id == Interview.id)
            .join(Application, Application.id == Interview.application_id)
            .join(Candidate, Candidate.id == Application.candidate_id)
            .join(Job, Job.id == Application.job_id)
            .where(InterviewPanel.user_id == user.id)
            .order_by(Interview.scheduled_at)
        )
    ).all()
    return [
        _interview_out(
            interview,
            candidate_name=f"{candidate.first_name} {candidate.last_name}",
            candidate_id=candidate.id,
            job_title=job.title,
            application_id=app.id,
        )
        for interview, app, candidate, job in rows
    ]


async def submit_scorecard(
    session: AsyncSession,
    user: User,
    interview_id: uuid.UUID,
    *,
    ratings: dict[str, Any],
    comments: str | None,
    recommendation: Recommendation,
) -> dict[str, Any]:
    panel = await session.scalar(
        select(InterviewPanel).where(
            InterviewPanel.interview_id == interview_id, InterviewPanel.user_id == user.id
        )
    )
    if panel is None:
        raise AppError(status.HTTP_403_FORBIDDEN, "forbidden", "Not on this interview panel")
    card = await session.scalar(
        select(Scorecard).where(
            Scorecard.interview_id == interview_id, Scorecard.interviewer_id == user.id
        )
    )
    if card is None:
        card = Scorecard(interview_id=interview_id, interviewer_id=user.id)
        session.add(card)
    card.ratings = ratings
    card.comments = comments
    card.recommendation = recommendation
    card.submitted_at = datetime.now(UTC)
    panel.feedback_submitted_at = card.submitted_at
    await session.commit()
    return {"interview_id": str(interview_id), "submitted_at": card.submitted_at.isoformat()}


async def reschedule_interview(
    session: AsyncSession,
    user: User,
    interview_id: uuid.UUID,
    *,
    scheduled_at: datetime | None = None,
    duration_min: int | None = None,
    meeting_link: str | None = None,
    location: str | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    """INT-02: change time/details. Keep status scheduled so dashboard counts stay correct."""
    if (
        scheduled_at is None
        and duration_min is None
        and meeting_link is None
        and location is None
    ):
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "empty_patch",
            "Provide at least one field to update",
        )
    interview, app, candidate, job = await _load_mutable_interview(session, user, interview_id)
    before = interview.scheduled_at.isoformat()
    if scheduled_at is not None:
        interview.scheduled_at = scheduled_at
    if duration_min is not None:
        interview.duration_min = duration_min
    if meeting_link is not None:
        interview.meeting_link = meeting_link or None
    if location is not None:
        interview.location = location or None
    # Stay on scheduled so DASH-01 interviews_today still counts this row.
    interview.status = InterviewStatus.SCHEDULED
    await write_audit(
        session,
        actor_id=user.id,
        action="interview.rescheduled",
        entity_type="interview",
        entity_id=interview.id,
        diff={
            "from": before,
            "to": interview.scheduled_at.isoformat(),
            "reason": (reason or "")[:200] or None,
        },
    )
    await session.commit()
    await session.refresh(interview)
    await _notify_panel_and_candidate(
        session,
        user,
        interview=interview,
        app=app,
        candidate=candidate,
        job=job,
        subject=f"Interview updated: {interview.round_name}",
        body_prefix="This interview was rescheduled.",
        sequence=1,
    )
    return _interview_out(
        interview,
        candidate_name=f"{candidate.first_name} {candidate.last_name}" if candidate else None,
        candidate_id=candidate.id if candidate else None,
        job_title=job.title if job else None,
        application_id=app.id,
    )


async def cancel_interview(
    session: AsyncSession,
    user: User,
    interview_id: uuid.UUID,
    *,
    reason: str | None = None,
) -> dict[str, Any]:
    """INT-02: cancel a scheduled interview and notify panel + candidate."""
    interview, app, candidate, job = await _load_mutable_interview(session, user, interview_id)
    interview.status = InterviewStatus.CANCELLED
    await write_audit(
        session,
        actor_id=user.id,
        action="interview.cancelled",
        entity_type="interview",
        entity_id=interview.id,
        diff={"reason": (reason or "")[:200] or None},
    )
    await session.commit()
    await session.refresh(interview)
    await _notify_panel_and_candidate(
        session,
        user,
        interview=interview,
        app=app,
        candidate=candidate,
        job=job,
        subject=f"Interview cancelled: {interview.round_name}",
        body_prefix="This interview was cancelled.",
        cancelled=True,
        sequence=1,
    )
    return _interview_out(
        interview,
        candidate_name=f"{candidate.first_name} {candidate.last_name}" if candidate else None,
        candidate_id=candidate.id if candidate else None,
        job_title=job.title if job else None,
        application_id=app.id,
    )

