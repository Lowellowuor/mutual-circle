"""Money helpers - convert user-entered KES strings to integer pence.

All money in the database is stored as integer minor units (pence).
Conversion MUST use Decimal, not float: int(float("2.29") * 100) returns
228 because 2.29 is not exactly representable in binary float.

This module is the single place that conversion happens.
"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def kes_to_pence(amount: str | int | float) -> int:
    """Convert a KES amount to integer pence.

    Accepts strings, ints, and floats. Strings are preferred - passing
    a float risks losing precision before we even start.

    Raises ValueError for non-numeric, non-finite, zero, or negative
    input. Rounds half-up to the nearest pence (standard money rounding).
    """
    try:
        d = Decimal(str(amount).strip())
    except InvalidOperation as exc:
        raise ValueError(f"Invalid amount: {amount!r}") from exc
    if not d.is_finite():
        raise ValueError(f"Amount must be finite: {amount!r}")
    if d <= 0:
        raise ValueError(f"Amount must be positive: {amount!r}")
    return int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
