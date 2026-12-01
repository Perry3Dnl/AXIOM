"""Checks native AXIOM Euler 59 against independent Python references. TEST CODE ONLY.

Run: python3 challenges/euler-59/verify.py [--cipher PATH] [--full] [--show]
  default  the parser on edge files (line breaks, CRLF, spaces; !Parse, !Range, !Io), 12 synthetic
           ciphers (English text from this repository, random keys) where the true key is known,
           and the real cipher file against oracle.py's exhaustive search.
  --cipher the Project Euler file (https://projecteuler.net/resources/documents/0059_cipher.txt).
           Default: 0059_cipher.txt next to this script. It is not stored in the repository.
  --full   also AXIOM's own exhaustive search over all 26^3 keys (e59all, about 7 s) must agree.
  --show   print the final answer. Off by default: Project Euler asks not to publish answers.
Every AXIOM value is computed by the engine: the solver reads each file itself with @File[path].
"""
from pathlib import Path
import json
import random
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import oracle  # noqa: E402


def run_axiom(exprs, cwd, timeout=600):
    """Each expression's value as parsed JSON. Files are read by AXIOM relative to cwd."""
    calls = " ++ ".join(f'enc(Json, {x}) ++ "\\n#\\n"' for x in exprs)
    src = (HERE / "solver.axc").read_text(encoding="utf-8") + f"\nmain = >Out {calls}\n"
    axc, binary = Path(cwd) / "run.axc", Path(cwd) / "run.axiom"
    axc.write_text(src, encoding="utf-8")
    subprocess.run([sys.executable, str(ROOT / "compiler/axc.py"), str(axc), "-o", str(binary)],
                   check=True, timeout=120)
    t0 = time.time()
    r = subprocess.run([str(ROOT / "axiom_adapter/axiom-host"), str(binary)], cwd=cwd,
                       check=True, capture_output=True, text=True, timeout=timeout)
    dt = time.time() - t0
    blocks = [b for b in r.stdout.split("#\n") if b.strip()]
    assert len(blocks) == len(exprs), r.stdout[-500:]
    return [json.loads(b) for b in blocks], dt


def outcome(path):
    """AXIOM expression: the solve result, or the failure's name."""
    return (f'(e59file("{path}") ? r → {{ok: true, key: r.key, sum: r.sum, fail: ""}}'
            f' | !Io → {{ok: false, key: "", sum: 0, fail: "Io"}}'
            f' | !Parse → {{ok: false, key: "", sum: 0, fail: "Parse"}}'
            f' | !Range → {{ok: false, key: "", sum: 0, fail: "Range"}}'
            f' | !Deny → {{ok: false, key: "", sum: 0, fail: "Deny"}}'
            f' | !Empty → {{ok: false, key: "", sum: 0, fail: "Empty"}})')


def english_samples(n, size, rng):
    """ASCII prose from this repository's documents, in chunks of `size` bytes."""
    text = " ".join((ROOT / p).read_text(encoding="utf-8") for p in ("README.md", "CONTRIBUTING.md"))
    text = "".join(ch for ch in text if 32 <= ord(ch) < 127 or ch == "\n").encode("ascii")
    starts = [rng.randrange(0, len(text) - size) for _ in range(n)]
    return [text[s:s + size] for s in starts]


def main():
    full, show = "--full" in sys.argv, "--show" in sys.argv
    cipher = HERE / "0059_cipher.txt"
    if "--cipher" in sys.argv:
        cipher = Path(sys.argv[sys.argv.index("--cipher") + 1]).resolve()
    failures = []

    def check(name, got, want):
        ok = got == want
        print(f"{'PASS' if ok else 'FAIL'} {name}" + ("" if ok else f": AXIOM {got} expected {want}"))
        if not ok:
            failures.append(name)

    rng = random.Random(59)
    with tempfile.TemporaryDirectory(prefix="euler59-") as tmp:
        tmp = Path(tmp)
        # 1. Parser edge cases: the same bytes in several layouts, and malformed files.
        base = [rng.randrange(256) for _ in range(40)]
        layouts = {"plain": ",".join(map(str, base)), "lf": ",".join(map(str, base)) + "\n",
                   "crlf": ",".join(map(str, base)) + "\r\n", "spaces": ", ".join(map(str, base)),
                   "lines": ",\n".join(map(str, base)) + "\n"}
        bad = {"empty_field": "1,,2", "big": "1,256", "letter": "1,a", "sign": "1,-2", "empty": ""}   # "-2" is a number (dec), but not a byte
        for name, body in {**layouts, **bad}.items():
            (tmp / f"{name}.txt").write_text(body, encoding="utf-8", newline="")
        (tmp / "latin1.txt").write_bytes(b"1,2\xff")
        (tmp / "adir").mkdir()
        exprs = [f'e59bytes(@File["{n}.txt"])' for n in layouts]
        exprs += [outcome(f"{n}.txt") for n in bad] + [outcome("latin1.txt"), outcome("missing.txt"), outcome("adir")]
        # 2. Synthetic ciphers with known keys.
        samples = english_samples(12, 1500, rng)
        truth = []
        for i, plain in enumerate(samples):
            key = bytes(rng.randrange(97, 123) for _ in range(3))
            cs = list(oracle.decrypt(plain, key))
            (tmp / f"syn{i}.txt").write_text(",".join(map(str, cs)), encoding="ascii")
            truth.append((key.decode(), sum(plain), cs))
        exprs += [f'e59file("syn{i}.txt")' for i in range(len(samples))]
        # 3. The real file, if present.
        real = cipher.is_file()
        if real:
            (tmp / "cipher.txt").write_bytes(cipher.read_bytes())
            exprs += ['e59file("cipher.txt")']
        got, dt = run_axiom(exprs, tmp)
        print(f"AXIOM: {len(exprs)} expressions in {dt:.2f} s")

        for (name, g) in zip(layouts, got):
            check(f"parse layout '{name}'", g, base)
        k = len(layouts)
        want_fail = {"empty_field": "Parse", "big": "Range", "letter": "Parse", "sign": "Range",
                     "empty": "Parse", "latin1": "Parse", "missing": "Io", "adir": "Io"}
        for name, g in zip(list(bad) + ["latin1", "missing", "adir"], got[k:]):
            check(f"malformed '{name}' fails !{want_fail[name]}", g["fail"], want_fail[name])
        k += len(bad) + 3
        for i, ((key, total, cs), g) in enumerate(zip(truth, got[k:])):
            okey, osum = oracle.solve(cs)
            assert okey.decode() == key and osum == total, f"oracle missed synthetic {i}"
            check(f"synthetic {i:2d}: key and sum", (g["key"], g["sum"]), (key, total))
        k += len(truth)
        if real:
            cs = oracle.parse(cipher.read_text(encoding="ascii"))
            okey, osum = oracle.solve(cs)
            plain = oracle.decrypt(cs, okey)
            assert oracle.looks_english(plain), "oracle key does not give English text"
            g = got[k]
            check(f"real file ({len(cs)} bytes): key", g["key"], okey.decode())
            check("real file: sum of the plain text", g["sum"], osum)
        else:
            print(f"SKIP real file: {cipher} not found (pass --cipher PATH)")

        if full and real:
            got, dt = run_axiom(['e59bytes(@File["cipher.txt"])',
                                 '[dec(Utf8, [c as U8 | c <- x.key]) | x <- slice(e59all(e59bytes(@File["cipher.txt"])), 0, 2)]'],
                                tmp, timeout=3600)
            print(f"AXIOM: exhaustive 26^3 search in {dt:.1f} s")
            check("AXIOM parse equals Python parse", got[0], cs)
            check("AXIOM 26^3 search: best key equals column-wise key", got[1][0], okey.decode())

    if show and real and not failures:
        print("answer:", osum)
    print("ALL PASS" if not failures else f"FAILURES: {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
