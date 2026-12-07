"""@File[path] (opcode 73), slice (opcode 74) and the linear prelude split. Headless, a few seconds.

Usage: python3 compiler/tests/test_file_read.py path/to/axiom-host
@File[path] : Text !Deny !Io !Parse @File reads the whole file in one observation. Its trace event
`fread` is replayed without touching the disk. slice(xs, a, b) is Python's xs[max(a,0):max(b,0)];
split(t, c) is Python's t.split(c). Expected values come from Python.
"""
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"


def main():
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    host = Path(sys.argv[1]).resolve()
    failures = []

    def check(name, cond, detail=""):
        print(f"{name}: {'PASS' if cond else 'FAIL'}" + (f" ({detail})" if detail and not cond else ""))
        if not cond:
            failures.append(name)

    with tempfile.TemporaryDirectory(prefix="axiom-fread-") as tmp:
        work = Path(tmp)

        def build(name, source):
            src, out = work / f"{name}.axc", work / f"{name}.axiom"
            src.write_text(source, encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(AXC), str(src), "-o", str(out)],
                               capture_output=True, text=True, timeout=120, check=False)
            return out, r

        def run(*args, timeout=120):
            return subprocess.run([str(host), *map(str, args)], cwd=work, capture_output=True,
                                  timeout=timeout, check=False, stdin=subprocess.DEVNULL)

        # --- @File: contents, failures, effect and failure inference
        (work / "a.txt").write_bytes("héllo, 世界\nline 2\n".encode())
        (work / "empty.txt").write_bytes(b"")
        (work / "bad.txt").write_bytes(b"ok\xff")
        (work / "over.txt").write_bytes(b"\xc0\xaf")                 # overlong '/'
        (work / "d").mkdir()
        big = bytes(random.Random(1).choice(b"abc,\n") for _ in range(3_000_000))
        (work / "big.txt").write_bytes(big)
        prog = ('r(p:Text) = @File[p] ? t → "ok " ++ enc(Dec, len(t)) | !Deny → "Deny" | !Io → "Io" | !Parse → "Parse"\n'
                'main = >Out enc(Json, [r("a.txt"), r("empty.txt"), r("bad.txt"), r("over.txt"), r("d"), r("nope"),'
                ' r("")]) ++ "\\n"; >Out @File["a.txt"]\n')
        out, r = build("f", prog)
        check("@File program compiles", r.returncode == 0, r.stderr)
        res = run(out)
        lines = res.stdout.decode("utf-8")
        got = json.loads(lines[:lines.index("]") + 1])
        want = [f"ok {len('héllo, 世界\nline 2\n')}", "ok 0", "Parse", "Parse", "Io", "Io", "Io"]
        check("@File results and failures", got == want, got)
        check("@File text is decoded UTF-8", lines.endswith("héllo, 世界\nline 2\n"), lines[-40:])
        out, r = build("bigf", 'main = t = @File["big.txt"]; >Out enc(Dec, len(t)) ++ " " ++ enc(Dec, len(split(t, \',\'))) ++ "\\n"\n')
        t0 = time.time(); res = run(out); dt = time.time() - t0
        check("3 MB file: length and split", res.stdout == f"{len(big)} {big.count(b',') + 1}\n".encode(), res.stdout)
        check("3 MB file read and split in under 5 s", dt < 5, f"{dt:.1f} s")

        _, r = build("e1", 'f(p:Text) = @File[p]\nmain = >Out f("a.txt")\n')
        check("unhandled @File failure is allowed in main", r.returncode == 0, r.stderr)
        (work / "m.axc").write_text('export rd(p:Text) : Text !Io !Parse = @File[p]\n', encoding="utf-8")
        r = subprocess.run([sys.executable, "-I", str(AXC), "--interface", str(work / "m.axc")],
                           capture_output=True, text=True, timeout=60)
        check("signature must declare !Deny", r.returncode != 0 and "!Deny" in r.stderr, r.stderr)
        (work / "m.axc").write_text('export rd(p:Text) : Text !Deny !Io !Parse = @File[p]\n', encoding="utf-8")
        r = subprocess.run([sys.executable, "-I", str(AXC), "--interface", str(work / "m.axc")],
                           capture_output=True, text=True, timeout=60)
        check("signature must declare @File", r.returncode != 0 and "@File" in r.stderr, r.stderr)
        (work / "m.axc").write_text('export rd(p:Text) : Text !Deny !Io !Parse @File = @File[p]\n', encoding="utf-8")
        r = subprocess.run([sys.executable, "-I", str(AXC), "--interface", str(work / "m.axc")],
                           capture_output=True, text=True, timeout=60)
        check("full signature is accepted", r.returncode == 0, r.stderr)
        _, r = build("e2", 'main = >Out @File[3]\n')
        check("non-Text path is a compile error", r.returncode != 0 and "Text path" in r.stderr, r.stderr)
        _, r = build("e3", 'main = >Out @File["a", "b"]\n')
        check("two paths is a compile error", r.returncode != 0, r.stderr)

        out, _ = build("of", 'main = >Out enc(BoolText, offers("File")) ++ "\\n"\n')
        check('offers("File") is true on the console host', run(out).stdout == b"true\n")
        d = json.loads(run("--describe").stdout)
        check("--describe reports File read", d["services"]["File"].get("read") is True, d["services"]["File"])

        # Binary import/export preserves every octet, including invalid UTF-8.
        payload = bytes(range(256)) * 3
        (work / "raw.bin").write_bytes(payload)
        out, r = build("raw", 'main = >File["raw-copy.bin"] @File["raw.bin", Bytes]\n')
        check("binary import compiles", r.returncode == 0, r.stderr)
        if r.returncode == 0:
            res = run(out)
            check("binary round trip", res.returncode == 0 and (work / "raw-copy.bin").read_bytes() == payload, res.stderr)
        out, r = build("raw_empty", 'main = >Out enc(Dec, len(@File["empty.txt", Bytes]))\n')
        check("empty binary import", r.returncode == 0 and run(out).stdout == b"0", r.stderr)
        out, r = build("raw_missing", 'main = >Out (@File["nope", Bytes] ? t → "unexpected" | !Io → "io")\n')
        check("missing binary import", r.returncode == 0 and run(out).stdout == b"io", r.stderr)

        # --- record / replay
        rp, _ = build("rp", 'main = t = @File["a.txt"]; u = (@File["nope"] ? x → x | !Io → "io"); >Out t ++ u\n')
        rec = run("--record", "rp.tr", rp)
        trace = (work / "rp.tr").read_text().splitlines()
        check("fread events are recorded", trace[1].startswith("fread 1 " + b"a.txt".hex() + " ")
              and trace[2] == "fread 0 " + b"nope".hex() + " -", trace[1:3])
        (work / "a.txt").write_bytes(b"changed")
        res = run("--replay", "rp.tr", rp)
        check("replay returns the recorded content, not the disk", res.returncode == 0 and res.stdout == rec.stdout,
              (res.stdout, rec.stdout))
        de, _ = build("de", 'main = >Out (@File["a.txt"] ? x → x | !Deny → "denied") ++ "\\n"\n')
        (work / "de.tr").write_text("\n".join([trace[0], "fread -1 " + b"a.txt".hex() + " -",
                                                "out 1 " + b"denied\n".hex(), "end 0 - 0"]) + "\n")
        res = run("--replay", "de.tr", de)
        check("a recorded denial replays as !Deny", res.returncode == 0 and res.stdout == b"denied\n", res.stderr)
        other, _ = build("ot", 'main = t = @File["b.txt"]; >Out t\n')
        res = run("--replay", "rp.tr", other)
        e = json.loads(res.stderr.decode().strip().splitlines()[-1]) if res.stderr else {}
        check("another path diverges", e.get("issue") == "F_REPLAY_DIVERGED" and "path" in e.get("detail", ""), res.stderr)
        (work / "t.tr").write_text("\n".join([trace[0], "fread 0 " + b"a.txt".hex() + " 6869"] + trace[2:]) + "\n")
        res = run("--replay", "t.tr", rp)
        e = json.loads(res.stderr.decode().strip().splitlines()[-1]) if res.stderr else {}
        check("failed read with bytes is malformed", e.get("issue") == "F_TRACE_FORMAT", res.stderr)

        # --- slice: differential against Python
        rng = random.Random(74)
        cases = []
        for _ in range(300):
            xs = [rng.randrange(-50, 50) for _ in range(rng.randrange(0, 12))]
            a = rng.choice([rng.randrange(-5, 15), -2 ** 70, 2 ** 70, 0])
            b = rng.choice([rng.randrange(-5, 15), -2 ** 70, 2 ** 70, len(xs)])
            cases.append((xs, a, b))
        body = ", ".join(f"slice({json.dumps(xs)} ++ [0], {a}, {b})" for xs, a, b in cases)
        out, r = build("sl", f"main = >Out enc(Json, [{body}])\n")
        got = json.loads(run(out).stdout) if r.returncode == 0 else None
        want = [(xs + [0])[max(a, 0):max(b, 0)] for xs, a, b in cases]
        check("slice: 300 cases equal Python's xs[max(a,0):max(b,0)]", got == want, r.stderr)
        out, r = build("slt", 'main = t = "héllo"; >Out slice(t, 1, 3) ++ "|" ++ slice(t, 3, 1) ++ "|" ++ slice(t, 0, 99) ++ "\\n"\n')
        check("slice of Text is Text", run(out).stdout == "él||héllo\n".encode(), r.stderr)
        (work / "m.axc").write_text('export s(xs:Seq[N], a:I, b:I) : Seq[N] = slice(xs, a, b)\n', encoding="utf-8")
        r = subprocess.run([sys.executable, "-I", str(AXC), "--interface", str(work / "m.axc")],
                           capture_output=True, text=True, timeout=60)
        check("slice has no failures", r.returncode == 0, r.stderr)

        # --- split: differential against Python's str.split, and no failures
        texts = ["", ",", ",,", "a", "a,", ",a", "a,b", "a,,b", "héllo,世界,", "x" * 50]
        texts += ["".join(rng.choice("ab,") for _ in range(rng.randrange(0, 30))) for _ in range(100)]
        body = ", ".join("split(" + json.dumps(t, ensure_ascii=False) + ", ',')" for t in texts)
        out, r = build("sp", f"main = >Out enc(Json, [{body}])\n")
        got = json.loads(run(out).stdout.decode()) if r.returncode == 0 else None
        check("split: 110 cases equal Python's str.split", got == [t.split(",") for t in texts], r.stderr)
        (work / "m.axc").write_text("export sp(t:Text) : Seq[Text] = split(t, ',')\n", encoding="utf-8")
        r = subprocess.run([sys.executable, "-I", str(AXC), "--interface", str(work / "m.axc")],
                           capture_output=True, text=True, timeout=60)
        check("split has no failures", r.returncode == 0, r.stderr)
        out, r = build("spn", 'main = >Out enc(Json, split([1, 0, 2, 3, 0], 0))\n')
        check("split works on any sequence", json.loads(run(out).stdout) == [[1], [2, 3], []], r.stderr)
    print("all file-read tests passed" if not failures else f"{len(failures)} file-read test(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
