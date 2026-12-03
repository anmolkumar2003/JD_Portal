"""Daily email digests for recruiters/admins (COMM-03)."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Notification, Organization, User
from app.models.enums import UserRole
from app.services.analytics import overview

_DIGEST_ROLES = (UserRole.SUPER_ADMIN, UserRole.HR_ADMIN, UserRole.RECRUITER)

logger = logging.getLogger(__name__)


def _format_digest(
    *,
    org_name: str,
    full_name: str,
    counts: dict[str, Any],
    web_base_url: str,
) -> tuple[str, str]:
    subject = f"{org_name}: daily recruiting digest"
    body = "\n".join(
        [
            f"Hi {full_name},",
            "",
            "Here is your daily recruiting summary:",
            f"- Open jobs: {counts.get('open_jobs', 0)}",
            f"- Total applicants (in range): {counts.get('total_applicants', 0)}",
            f"- New this week: {counts.get('new_this_week', 0)}",
            f"- Interviews today: {counts.get('interviews_today', 0)}",
            f"- Offers pending approval: {counts.get('offers_pending', 0)}",
            f"- Hires this month: {counts.get('hires_this_month', 0)}",
            "",
            f"Open the portal: {web_base_url.rstrip('/')}/dashboard",
            "",
            "Scores and match numbers in the portal are advisory only.",
        ]
    )
    return subject, body


def _is_empty(counts: dict[str, Any]) -> bool:
    keys = (
        "open_jobs",
        "new_this_week",
        "interviews_today",
        "offers_pending",
        "hires_this_month",
    )
    return all(int(counts.get(k) or 0) == 0 for k in keys)


async def send_daily_digests(session: AsyncSession) -> dict[str, int]:
    """Email active org-wide recruiters/admins a scoped dashboard summary (COMM-03)."""
    settings = get_settings()
    if not settings.enable_email_digests:
        return {"enabled": 0, "sent": 0, "skipped_empty": 0, "users": 0}

    orgs = list(await session.scalars(select(Organization)))
    sent = 0
    skipped_empty = 0
    users_seen = 0

    for org in orgs:
        recipients = list(
            await session.scalars(
                select(User).where(
                    User.org_id == org.id,
                    User.is_active.is_(True),
                    User.role.in_(_DIGEST_ROLES),
                )
            )
        )
        for user in recipients:
            users_seen += 1
            counts = await overview(session, user)
            if _is_empty(counts):
                skipped_empty += 1
                continue
            subject, body = _format_digest(
                org_name=org.name or settings.org_name,
                full_name=user.full_name,
                counts=counts,
                web_base_url=settings.web_base_url,
            )
            try:
                from app.workers.tasks import send_email  # noqa: PLC0415

                send_email.delay(user.email, subject, body)
                sent += 1
            except Exception:
                logger.warning("digest_enqueue_failed user_id=%s", user.id, exc_info=True)
                continue
            session.add(
                Notification(
                    user_id=user.id,
                    type="daily_digest",
                    payload={
                        "open_jobs": counts.get("open_jobs", 0),
                        "new_this_week": counts.get("new_this_week", 0),
                        "interviews_today": counts.get("interviews_today", 0),
                        "offers_pending": counts.get("offers_pending", 0),
                        "hires_this_month": counts.get("hires_this_month", 0),
                    },
                )
            )

    await session.commit()
    return {
        "enabled": 1,
        "sent": sent,
        "skipped_empty": skipped_empty,
        "users": users_seen,
    }
