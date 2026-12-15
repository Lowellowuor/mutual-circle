"""Strength rules for staff passwords."""

import re

MIN_LENGTH = 12
MAX_BYTES = 72  # bcrypt ignores or rejects anything longer

_COMMON = (
    "password",
    "qwerty",
    "letmein",
    "welcome",
    "mutualcircle",
    "123456",
    "abc123",
    "iloveyou",
    "nairobi",
)


def password_problem(password: str, *, personal: tuple[str | None, ...] = ()) -> str | None:
    """Return why a password is not acceptable, or None when it is fine."""
    if len(password) < MIN_LENGTH:
        return f"Use at least {MIN_LENGTH} characters"
    if len(password.encode("utf-8")) > MAX_BYTES:
        return f"Use at most {MAX_BYTES} characters"
    if not re.search(r"[a-z]", password) or not re.search(r"[A-Z]", password):
        return "Use both upper and lower case letters"
    if not re.search(r"\d", password):
        return "Include a number"
    if len(set(password)) < 6:
        return "Use a wider mix of characters"

    squashed = re.sub(r"[\s_\-.]", "", password.lower())
    if any(word in squashed for word in _COMMON):
        return "Avoid common words such as 'password' or 'mutualcircle'"
    for value in personal:
        local = (value or "").split("@")[0].lower()
        for part in re.split(r"[^a-z0-9]+", local):
            if len(part) >= 4 and part in squashed:
                return "Do not use your name, email or phone number"
    return None
