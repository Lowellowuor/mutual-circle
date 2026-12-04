"""Money conversion tests - regression for float-truncation bugs."""

import pytest

from mtc.money import kes_to_pence


def test_float_truncation_regression():
    """Regression: int(float(x) * 100) truncates on values like 4.35.

    The original code used int(float(x) * 100), which returns 434 for
    "4.35" and 114 for "1.15" because floats cannot represent those
    decimals exactly. mtc.money.kes_to_pence uses Decimal instead.
    """
    assert kes_to_pence("2.29") == 229
    assert kes_to_pence("4.35") == 435
    assert kes_to_pence("1.15") == 115


def test_19_99_no_truncation():
    assert kes_to_pence("19.99") == 1999


def test_integer_amount():
    assert kes_to_pence("500") == 50000


def test_leading_and_trailing_whitespace():
    assert kes_to_pence("  500.00  ") == 50000


def test_rounds_half_up():
    assert kes_to_pence("2.295") == 230
    assert kes_to_pence("2.294") == 229


def test_rejects_zero():
    with pytest.raises(ValueError):
        kes_to_pence("0")


def test_rejects_negative():
    with pytest.raises(ValueError):
        kes_to_pence("-500")


def test_rejects_non_numeric():
    with pytest.raises(ValueError):
        kes_to_pence("abc")


def test_rejects_infinity():
    with pytest.raises(ValueError):
        kes_to_pence("inf")


def test_accepts_int_and_float_inputs():
    assert kes_to_pence(500) == 50000
    assert kes_to_pence(19.99) == 1999
