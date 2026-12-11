import pytest

from mtc.auth.donor import token_digest
from mtc.routes.donor_auth import _normalize_kenyan_phone


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0712 345 678", "+254712345678"),
        ("+254 712 345 678", "+254712345678"),
        ("254112345678", "+254112345678"),
        ("0112-345-678", "+254112345678"),
    ],
)
def test_normalize_kenyan_mobile(value: str, expected: str) -> None:
    assert _normalize_kenyan_phone(value) == expected


@pytest.mark.parametrize("value", ["071234567", "07123456789", "+1 202 555 0100", "254912345678"])
def test_reject_non_kenyan_or_invalid_mobile(value: str) -> None:
    with pytest.raises(Exception):
        _normalize_kenyan_phone(value)


def test_session_token_digest_is_deterministic_and_not_the_token() -> None:
    token = "a-long-random-session-token-value-that-is-not-stored"
    digest = token_digest(token)
    assert digest == token_digest(token)
    assert digest != token
    assert len(digest) == 64
