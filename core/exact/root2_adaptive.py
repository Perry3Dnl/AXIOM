"""Select the adaptive realization of the existing root2 AXIOM core.

Temporary build-time bridge until direct native exact promotion is supported.
No runtime wrapper and no new mathematical type or opcode.
"""
from pathlib import Path

ROOT2 = Path(__file__).with_name("root2.axc")


def adaptive_source():
    source = ROOT2.read_text(encoding="utf-8")
    start = source.index("# sign(a^2")
    end = source.index("# The exact sign", start)
    source = source[:start] + "# Exact sign of a^2 - 2*b^2, using adaptive integer arithmetic.\nr2_sqcmp(a:I,b:I) =\n  x=a*a; y=2*b*b;\n  x>y ? true -> 1 | false -> (x<y ? true -> 0-1 | false -> 0)\n" + source[end:]
    start = source.index("# floor(b sqrt2)")
    end = source.index("# floor(n / d)", start)
    source = source[:start] + "# Exact floor(b sqrt2) for b >= 0. No fixed iteration count.\nr2_floor_root2(b:I) = isqrt((2*b*b) as N)\n" + source[end:]
    return source


if __name__ == "__main__":
    print(adaptive_source(), end="")
