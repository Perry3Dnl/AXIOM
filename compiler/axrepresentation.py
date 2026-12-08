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
        if None not in (self.lo, self.hi, other.lo, other.hi):
            products = (self.lo * other.lo, self.lo * other.hi,
                        self.hi * other.lo, self.hi * other.hi)
            return IntegerInterval(min(products), max(products))
        # Tagged endpoints sort as -infinity < integer < +infinity. Keep
        # the calculation integer-only, even for arbitrarily large bounds.
        def endpoints(interval):
            return ((-1, 0) if interval.lo is None else (0, interval.lo),
                    (1, 0) if interval.hi is None else (0, interval.hi))

        def product(a, b):
            if a == (0, 0) or b == (0, 0):
                return (0, 0)
            if a[0] == b[0] == 0:
                return (0, a[1] * b[1])
            sign_a = a[0] or (1 if a[1] > 0 else -1)
            sign_b = b[0] or (1 if b[1] > 0 else -1)
            return (sign_a * sign_b, 0)

        products = [product(a, b) for a in endpoints(self) for b in endpoints(other)]
        lo, hi = min(products), max(products)
        return IntegerInterval(None if lo[0] else lo[1], None if hi[0] else hi[1])

    def floor_div(self, divisor):
        """Floor division by a proven positive integer constant.

        Callers must establish the operation's domain before using the fact.
        This method does not prove that a possibly failing operation succeeds.
        """
        if divisor <= 0:
            raise ValueError("positive divisor required")
        return IntegerInterval(None if self.lo is None else self.lo // divisor,
                               None if self.hi is None else self.hi // divisor)

    def mod(self, divisor):
        """Euclidean remainder by a positive constant, without materialization."""
        if divisor <= 0:
            raise ValueError("positive divisor required")
        if (self.lo is not None and self.hi is not None and
                self.lo // divisor == self.hi // divisor):
            return IntegerInterval(self.lo % divisor, self.hi % divisor)
        return IntegerInterval(0, divisor - 1)

    def isqrt(self):
        """Integer square root on a proven nonnegative interval."""
        from math import isqrt
        if self.lo is None or self.lo < 0:
            raise ValueError("nonnegative interval required")
        return IntegerInterval(isqrt(self.lo), None if self.hi is None else isqrt(self.hi))


def constant_reduction(operation: str, count: int, value: int) -> int:
    """Exact reduction of a proven finite repeated integer, without a table.

    The caller proves purity, range validity and absence of observable
    intermediate storage. No target-width assumption is made here.
    """
    if count < 0:
        raise ValueError("negative sequence cardinality")
    if operation == "len":
        return count
    if operation == "sum":
        return count * value
    raise ValueError("unsupported constant reduction")


def local_table_payload_bytes(bounds):
    """Choose a byte payload for a proven unsigned byte interval, else words.

    This is a conservative realization choice, not a language width limit.
    Callers must separately prove that representation does not escape.
    """
    if bounds is not None and integer_shape(*bounds).fits(8, False):
        return 1
    return 8
