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
