"""Tests for compiler/modules/perry/ginor.axc (Ginor syllable numerals, from Perry's Ginor/site/app.js).

Usage: python3 compiler/tests/test_ginor.py path/to/axiom-host   (headless)

The AXIOM module is compared with REFERENCE below, a line-by-line Python copy of
encodeNameInteger in Ginor/site/app.js, and checked to be a bijection.
"""
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"
LIB = HERE.parent / "modules" / "perry" / "ginor.axc"
SYLLABLES = [c + v for c in "bdfgklmn" for v in "aeiou"]


def reference(value):
    """encodeNameInteger from Ginor/site/app.js, transcribed."""
    alphabet = len(SYLLABLES); continuation = alphabet - 1
    length, block, ordinal = 1, alphabet, value
    while ordinal >= block:
        ordinal -= block; block *= continuation; length += 1
    result, place, previous = [], continuation ** (length - 1), -1
    for position in range(length):
        if position == 0:
            digit = ordinal // place; ordinal %= place
        else:
            rank = ordinal // place; ordinal %= place
            digit = rank + 1 if rank >= previous else rank
        result.append(SYLLABLES[digit]); previous = digit
        if position + 1 < length:
            place //= continuation
    return "".join(result)


def main():
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    host = str(Path(sys.argv[1]).resolve())
    failures = []

    def check(name, cond, detail=""):
        print(f"{name}: {'PASS' if cond else 'FAIL'}" + (f" ({detail})" if detail and not cond else ""))
        if not cond:
            failures.append(name)

    rng = random.Random(7)
    big = [40 ** 20, 10 ** 50, 39 ** 30 - 1] + [rng.randrange(10 ** 30) for _ in range(20)]
    small = list(range(0, 2001))
    bad = ["", "b", "bab", "baba", "xa", "Ba", "banunu", "ba be"]
    pairs = [(a, b) for a in range(12) for b in range(12)]
    prog = (
        'use "ginor.axc" (ginor_name, ginor_value, pair)\n'
        'line(t:Text) = >Out t ++ "\\n"\n'
        'try(t:Text) = ginor_value(t) ? v → enc(Dec, v) | !Parse → "!Parse"\n'
        'main =\n'
        f'  line(join([ginor_name(n) | n <- 0..2000], " "));\n'
        f'  line(join([ginor_name(n) | n <- [{", ".join(map(str, big))}]], " "));\n'
        f'  line(enc(BoolText, [ginor_value(ginor_name(n)) | n <- 0..2000] == [n | n <- 0..2000]));\n'
        f'  line(join([try(t) | t <- [{", ".join(chr(34) + t + chr(34) for t in bad)}]], ","));\n'
        f'  line(join([enc(Dec, pair(a, b)) | a <- 0..11, b <- 0..11], " "))\n'
    )
    with tempfile.TemporaryDirectory(prefix="axiom-ginor-") as tmp:
        tmp = Path(tmp)
        shutil.copy(LIB, tmp / "ginor.axc")
        (tmp / "g.axc").write_text(prog, encoding="utf-8")
        c = subprocess.run([sys.executable, "-I", str(AXC), str(tmp / "g.axc"), "-o", str(tmp / "g.axiom")],
                           capture_output=True, text=True)
        check("module compiles without warnings", c.returncode == 0 and "warning" not in c.stderr, c.stderr)
        if c.returncode != 0:
            return 1
        r = subprocess.run([host, str(tmp / "g.axiom")], capture_output=True, text=True, timeout=120)
        out = r.stdout.split("\n")
        check("runs", r.returncode == 0 and len(out) >= 5, r.stdout[-300:] + r.stderr)
        if r.returncode != 0 or len(out) < 5:
            return 1
        names = out[0].split(" ")
        check("names of 0..2000 match Ginor's encodeNameInteger", names == [reference(n) for n in small])
        check("names are unique (injective)", len(set(names)) == len(names))
        check("names of large numbers match", out[1].split(" ") == [reference(n) for n in big], out[1][:200])
        check("ginor_value inverts ginor_name on 0..2000", out[2] == "true", out[2])
        check("non-names are rejected with !Parse", out[3].split(",") == ["!Parse"] * len(bad), out[3])
        want = [(a + b) * (a + b + 1) // 2 + b for a, b in pairs]
        got = [int(x) for x in out[4].split(" ")]
        check("pair is Cantor pairing", got == want)
        check("pair is injective on a 12x12 grid", len(set(got)) == len(got))

        # Surjectivity: every 1- and 2-syllable word without a repeat is a name, i.e. decodes and re-encodes to itself.
        words = SYLLABLES + [a + b for a in SYLLABLES for b in SYLLABLES if a != b]
        lst = ", ".join(chr(34) + w + chr(34) for w in words)
        (tmp / "s.axc").write_text('use "ginor.axc" (ginor_name, ginor_value)\n'
                                   f'main = >Out enc(BoolText, [ginor_name(ginor_value(w)) | w <- [{lst}]] == [{lst}])\n',
                                   encoding="utf-8")
        c = subprocess.run([sys.executable, "-I", str(AXC), str(tmp / "s.axc"), "-o", str(tmp / "s.axiom")],
                           capture_output=True, text=True)
        r = subprocess.run([host, str(tmp / "s.axiom")], capture_output=True, text=True, timeout=120)
        check(f"all {len(words)} words of 1-2 syllables round-trip (surjective there)", r.stdout == "true", r.stdout + r.stderr + c.stderr)

    print(f"{len(failures)} failure(s)" if failures else "all ginor tests passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
