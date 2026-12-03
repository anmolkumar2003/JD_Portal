import pytest
from pydantic import TypeAdapter, ValidationError

from app.schemas.email import PortalEmail, normalize_portal_email


def test_normalize_allows_reserved_local_tld() -> None:
    assert normalize_portal_email("Akanksha@HR-Portal.Local") == "akanksha@hr-portal.local"


def test_normalize_still_rejects_garbage() -> None:
    with pytest.raises(ValueError, match="valid email"):
        normalize_portal_email("not-an-email")


def test_user_out_accepts_local_domain_emails() -> None:
    adapter = TypeAdapter(PortalEmail)
    assert adapter.validate_python("admin@hr-portal.local") == "admin@hr-portal.local"
    with pytest.raises(ValidationError):
        adapter.validate_python("nope")
