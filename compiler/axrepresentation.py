"""Transitional compile-time representation facts; no runtime dependency.

Widths describe mathematical payloads, not allocations or language limits.
Unknown bounds never justify a finite-width representation.
"""
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class IntegerShape:
    signed: bool
    bits: Optional[int]
    zero_only: bool = False

    def fits(self, width: int, signed: bool) -> bool:
        """Whether the complete represented interval fits a machine slot."""
        if width <= 0 or self.bits is None:
            return False
        if self.zero_only:
            return True
        if self.signed:
            return signed and self.bits <= width
        return self.bits + int(signed) <= width


def integer_shape(lo: Optional[int], hi: Optional[int]) -> IntegerShape:
    """Minimum unsigned or two's-complement width for an inclusive interval.

    None means an unproven bound, never a machine-width sentinel.
    The facts producer must supply mathematical bounds, not clipped ones.
    """
    if lo is not None and hi is not None and lo > hi:
        raise ValueError("empty integer interval")
    signed = lo is None or lo < 0
    if lo is None or hi is None:
        return IntegerShape(signed, None)
    if not signed:
        return IntegerShape(False, max(1, hi.bit_length()), hi == 0)
    return IntegerShape(True, max(1, (~lo).bit_length() + 1,
                                  hi.bit_length() + 1 if hi >= 0 else 1))


@dataclass(frozen=True)
class IntegerInterval:
    """Mathematical interval, with None denoting infinity on either side.

    This is not the conditional native range in axfacts.Ranges. No machine
    limit is assumed; a failed proof must not become a finite-width fact.
    """
    lo: Optional[int] = None
    hi: Optional[int] = None

    def __post_init__(self):
        if self.lo is not None and self.hi is not None and self.lo > self.hi:
            raise ValueError("empty integer interval")

    @property
    def shape(self):
        return integer_shape(self.lo, self.hi)

    def join(self, other):
        lo = None if self.lo is None or other.lo is None else min(self.lo, other.lo)
        hi = None if self.hi is None or other.hi is None else max(self.hi, other.hi)
        return IntegerInterval(lo, hi)

    def widen(self, other):
        """Conservative loop widening, independent of target width."""
        joined = self.join(other)
        return IntegerInterval(self.lo if joined.lo == self.lo else None,
                               self.hi if joined.hi == self.hi else None)

    def add(self, other):
        lo = None if self.lo is None or other.lo is None else self.lo + other.lo
        hi = None if self.hi is None or other.hi is None else self.hi + other.hi
        return IntegerInterval(lo, hi)

    def neg(self):
        return IntegerInterval(None if self.hi is None else -self.hi,
                               None if self.lo is None else -self.lo)

    def sub(self, other):
        return self.add(other.neg())

    def mul(self, other):
        if (self.lo == self.hi == 0 or other.lo == other.hi == 0):
            return IntegerInterval(0, 0)
        if None in (self.lo, self.hi, other.lo, other.hi):
            # Conservative until sign-sensitive infinite products are needed.
            return IntegerInterval()
        products = (self.lo * other.lo, self.lo * other.hi,
                    self.hi * other.lo, self.hi * other.hi)
        return IntegerInterval(min(products), max(products))
