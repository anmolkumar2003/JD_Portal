"""Email helpers that accept internal domains such as ``*.local``.

Pydantic's ``EmailStr`` / email-validator reject reserved TLDs (``.local``,
``.invalid``, …). Bootstrap and lab accounts in this portal use those addresses,
so response and login schemas need a slightly more permissive type.
"""

from typing import Annotated

from email_validator import EmailNotValidError, validate_email
from pydantic import AfterValidator, StringConstraints

_MAX_EMAIL_LEN = 320


def normalize_portal_email(value: str) -> str:
    text = value.strip().lower()
    if not text or len(text) > _MAX_EMAIL_LEN:
        raise ValueError("Enter a valid email address.")
    try:
        return validate_email(text, check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        # Allow reserved TLDs used for local/bootstrap accounts (e.g. user@hr-portal.local).
        if text.count("@") != 1 or " " in text:
            raise ValueError("Enter a valid email address.") from None
        local, domain = text.split("@", 1)
        if not local or not domain or "." not in domain:
            raise ValueError("Enter a valid email address.") from None
        if any(part == "" for part in domain.split(".")):
            raise ValueError("Enter a valid email address.") from None
        return text


PortalEmail = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=3, max_length=_MAX_EMAIL_LEN),
    AfterValidator(normalize_portal_email),
]
