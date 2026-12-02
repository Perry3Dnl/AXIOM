"""Tests for axc --at=LINE:COL (docs/CONTEXT.md): what can be written at a position of a program.

Usage: python3 compiler/tests/test_context.py [path/to/axiom-host]   (the host is not needed; accepted for uniformity)
"""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
AXC = HERE.parent / "axc.py"
sys.path.insert(0, str(HERE.parent))
from axc_registry import BUILTINS, BUILTIN_SIGS  # noqa: E402

PROGRAM = """half(n:N) = need n > 0 !Zero; n / 2
avg(xs) =
  k = len(xs);
  need k > 2 !Few;
  t = sum(xs);
  t / k
total(xs:Seq[N]) = fold(0, xs, (acc, x) -> acc + x * 2)
pick(n:N) = n ? 0 → "zero" | m → enc(Dec, m)
main =
  s = @In.line;
  xs = [1, 2, 3];
  m = avg(xs);
  h = half(3);
  >Out enc(Dec, half(len(s))) ++ pick(total(xs))
"""


def main():
    failures = []

    def check(name, cond, detail=""):
        print(f"{name}: {'PASS' if cond else 'FAIL'}" + (f" ({detail})" if detail and not cond else ""))
        if not cond:
            failures.append(name)

    with tempfile.TemporaryDirectory(prefix="axiom-context-") as tmp:
        tmp = Path(tmp)

        def at(src, pos, name="p.axc"):
            f = tmp / name; f.write_text(src, encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(AXC), str(f), f"--at={pos}"], capture_output=True, text=True)
            try:
                return r.returncode, json.loads(r.stdout), r.stderr
            except ValueError:
                return r.returncode, None, r.stdout + r.stderr

        def names(d):
            return [n["name"] for n in d["instances"][0]["names"]]

        rc, d, err = at(PROGRAM, "5:3")
        check("a compiling program answers with exit 0", rc == 0 and d is not None and d["format"] == "axiom-context/1", err)
        inst = d["instances"][0]
        check("the enclosing function and its instance", d["function"]["name"] == "avg" and inst["args"] == ["Seq[N]"] and inst["result"] == "Q")
        check("names in scope, with types", [(n["name"], n["type"], n["kind"]) for n in inst["names"]] ==
              [("xs", "Seq[N]", "parameter"), ("k", "N", "local")], inst["names"])
        check("facts use source names", "len(xs) == k" in inst["facts"] and "k >= 3" in inst["facts"], inst["facts"])
        check("an unproven need is an open obligation",
              [(o["kind"], o["fail"], o["text"], o["line"]) for o in inst["open"]] == [("need", "Few", "need k > 2 !Few", 4)], inst["open"])

        _, d, _ = at(PROGRAM, "12:3")
        check("a name is in scope only after its binding", names(d) == ["s", "xs"], names(d))
        _, d, _ = at(PROGRAM, "13:3")
        check("…and from the next statement on", names(d) == ["s", "xs", "m"], names(d))
        check("a literal sequence's length is a fact", "len(xs) == 3" in d["instances"][0]["facts"], d["instances"][0]["facts"])
        opens = d["instances"][0]["open"]
        check("an unproven call precondition is open, with the callee's need",
              [(o["kind"], o["callee"], o["fail"], o["text"], o["line"]) for o in opens] ==
              [("precondition", "half", "Zero", "need n > 0 !Zero", 14)], opens)

        _, d, _ = at(PROGRAM, "7:44")
        check("inside a function value: its parameters and the names it may capture",
              [(n["name"], n["type"]) for n in d["instances"][0]["names"]] == [("xs", "Seq[N]"), ("acc", "N"), ("x", "N")], d["instances"][0]["names"])
        _, d, _ = at(PROGRAM, "8:34")
        check("inside a match arm: the arm's binding and its facts", "m" in names(d) and "m >= 1" in d["instances"][0]["facts"], d["instances"][0])

        _, d, _ = at(PROGRAM, "1:1")
        cs = {c["name"]: c for c in d["callables"]}
        check("callables: requires and compiled instances", cs["half"]["requires"] == ["need n > 0 !Zero"] and
              cs["half"]["instances"] == [{"args": ["N"], "result": "Q", "fails": ["Zero"], "effects": []}], cs["half"])
        check("callables include the prelude", cs.get("mean", {}).get("from") == "prelude" and cs["mean"]["requires"] == ["need len(xs) > 0 !Empty"])
        check("every builtin is described", sorted(re.match(r"\w+", b["sig"]).group(0) for b in d["builtins"]) == sorted(BUILTINS))
        check("user failures are listed", d["failures"]["user"] == ["Few", "Zero"], d["failures"])

        broken = PROGRAM.replace(">Out enc(Dec, half(len(s))) ++", ">Out half(len(s)) ++")
        rc, d, err = at(broken, "13:3")
        check("a program that does not compile: exit 1, the error, and the scope found before it",
              rc == 1 and d is not None and "Text" in d.get("error", "") and names(d) == ["s", "xs", "m"], err or d)
        rc, d, err = at(PROGRAM, "99:1")
        check("a position outside the file is exit 2", rc == 2 and "inside the file" in err, err)

        _, d, _ = at('main = >Out "x"\nhelper(a:N) = a + 1\nunused(b) = b\n', "3:13")
        check("an uncompiled definition says why", d["instances"] == [] and "not compiled" in d.get("note", ""), d)

        checks = "f(xs:Seq[N], i:I, d:N) =\n  a = xs[0];\n  b = i as N;\n  need d > 0 !Zero;\n  c = a // d;\n  xs[b] + c / i\nmain = >Out enc(Dec, f([1, 2], 1, 3))\n"
        _, d, _ = at(checks, "6:3")
        got = [(o["kind"], o["fail"], o["line"]) for o in d["instances"][0]["open"]]
        check("unproven builtin checks are open: index, 'as N', division; a proven divisor is not",
              got == [("check", "Oob", 2), ("check", "Range", 3), ("need", "Zero", 4), ("check", "Oob", 6), ("check", "Div0", 6)], got)

        mod = (HERE / "modules" / "report.axc").read_text(encoding="utf-8")
        f = HERE / "modules" / "report.axc"
        r = subprocess.run([sys.executable, "-I", str(AXC), str(f), "--at=6:1"], capture_output=True, text=True)
        cs = {c["name"]: c for c in json.loads(r.stdout)["callables"]}
        check("header-module functions show as alias.member, with their full name and declared signature",
              cs["stats.mean_of"]["from"] == "std.stats" and cs["stats.mean_of"]["declared"] == {"fails": ["Empty"], "effects": []}
              and "text.repeat" in cs and mod.count("text.repeat(") == 1, cs.get("stats.mean_of"))

        # The registry's builtin signatures must agree with what the compiler infers for a call.
        sample = {"N": "1", "I": "0 - 1", "Text": '"Out"', "Bytes": 'enc(Utf8, "a")'}
        for name, (sig, fails, effects, note) in sorted(BUILTIN_SIGS.items()):
            params = re.findall(r"\w+:([^,()]+?)(?=[,)])", sig[:sig.rindex(")") + 1])
            if not params or any(p.strip().replace(" literal", "") not in sample for p in params) or note:
                continue
            call = f"{name}({', '.join(sample[p.strip().replace(' literal', '')] for p in params)})"
            src = f"f() = {call}\nmain = x = f(); >Out \"\"\n"
            rc, d, err = at(src, "1:1")
            got = d and next((c["instances"] for c in d["callables"] if c["name"] == "f"), None)
            want = {"fails": sorted(fails), "effects": sorted(effects)}
            ok = rc == 0 and got and {"fails": got[0]["fails"], "effects": got[0]["effects"]} == want
            check(f"registry signature of {name} matches the compiler", ok, f"{err or ''} {got} vs {want}")

    print(f"{len(failures)} failure(s)" if failures else "all context tests passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
