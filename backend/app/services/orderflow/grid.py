"""Exact price handling (spec §1 rule 2, §4).

Prices are converted to integer minor units (paise) without binary floating point: a float is
read through ``Decimal(repr(float(x)))`` (the ``float()`` call normalizes numpy scalars, MS-24).
``int()``, ``round()`` or float multiplication on prices is never used.
"""

from decimal import Decimal
from fractions import Fraction

MINOR_UNITS_PER_RUPEE = 100


def _round_half_even(value: Fraction) -> int:
    floor = value.numerator // value.denominator
    rem = value - floor
    if rem > Fraction(1, 2):
        return floor + 1
    if rem < Fraction(1, 2):
        return floor
    return floor if floor % 2 == 0 else floor + 1


def to_minor_units(
    price: float | Decimal | int, minor_per_unit: int = MINOR_UNITS_PER_RUPEE
) -> tuple[int, bool]:
    """Return ``(minor_units, exact)``.

    ``exact`` is False when the price is not a whole number of minor units; the value is then
    rounded half-even and the caller flags ``PRICE_NOT_EXACT``.
    """
    if isinstance(price, bool):
        raise TypeError("price must be numeric, not bool")
    if isinstance(price, Decimal):
        dec = price
    elif isinstance(price, int):
        dec = Decimal(price)
    else:
        dec = Decimal(repr(float(price)))
    if not dec.is_finite():
        raise ValueError("price must be finite")
    scaled = Fraction(dec) * minor_per_unit
    if scaled.denominator == 1:
        return scaled.numerator, True
    return _round_half_even(scaled), False


def level_for(price_minor: int, tick_minor: int) -> tuple[int, bool]:
    """Grid level ``k`` with ``price = k * tick`` (spec §4.3). Returns ``(k, off_tick)``.

    Off-tick prices are binned to the nearest level, half-even (MS-19).
    """
    if tick_minor <= 0:
        raise ValueError("tick must be positive")
    if price_minor % tick_minor == 0:
        return price_minor // tick_minor, False
    return _round_half_even(Fraction(price_minor, tick_minor)), True


def ratio_6dp(numerator: int, denominator: int) -> Decimal | None:
    """Exact ``numerator / denominator`` quantized to 6 decimals, half-even (spec §1 rule 1)."""
    if denominator == 0:
        return None
    scaled = _round_half_even(Fraction(numerator * 10**6, denominator))
    return Decimal(scaled).scaleb(-6)
