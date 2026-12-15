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
from axc_registry import BUILTINS, BUILTIN_SIGS, APP_CALLS, APP_CONTRACTS  # noqa: E402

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

        apps = {c['name']: c for c in d['app_calls']}
        check("every app capability exposes its canonical contract",
              set(apps) == set(APP_CALLS) == set(APP_CONTRACTS) and
              all(apps[n] == dict(name=n, code=APP_CALLS[n][0], arity=APP_CALLS[n][1], **c)
                  for n, c in APP_CONTRACTS.items()))

        local = ('reader(n:I) : I !Range @AppState = native_get(n)\n'
                 'wider(n:I) : I !Range = n\n'
                 'clock() @Clock = native_ms()\n'
                 'inferred(n:I) = n\nmain = >Out ""\n')
        rc, d, err = at(local, '1:1')
        cs = {c['name']: c for c in d['callables']}
        check("explicit local failure and effect bounds are discoverable", rc == 0 and
              d['function']['declared'] == cs['reader']['declared'] ==
              {'fails': ['Range'], 'effects': ['@AppState']}, err or d)
        check("omitted local declarations remain distinct from empty contracts",
              cs['wider']['declared'] == {'fails': ['Range'], 'effects': None} and
              cs['clock']['declared'] == {'fails': None, 'effects': ['@Clock']} and
              'declared' not in cs['inferred'], cs)
        check("a local upper bound does not replace the inferred instance contract",
              cs['wider']['instances'] == [{'args': ['I'], 'result': 'I', 'fails': [], 'effects': []}], cs['wider'])

        rc, d, err = at('native_get(flag:B) : I = flag ? true → 1 | false → 0\n'
                        'main = x = native_get(true); >Out ""\n', '2:1')
        shadow = d and next((c for c in d['callables'] if c['name'] == 'native_get'), None)
        check("a local definition takes precedence without rewriting the registry contract", rc == 0 and
              shadow['params'] == [{'name': 'flag', 'type': 'B'}] and
              shadow['instances'][0]['effects'] == [] and
              next(c for c in d['app_calls'] if c['name'] == 'native_get')['effects'] == ['@AppState'], err or d)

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
              cs["stats.mean_of"]["from"] == "axiom.stats" and cs["stats.mean_of"]["declared"] == {"fails": ["Empty"], "effects": []}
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

        # Typed parameters prevent literal-specific proof shortcuts. Every app call
        # must report the same ABI and effects as the shared checker actually uses.
        for name, (code, arity, effects, fails) in sorted(APP_CALLS.items()):
            params = ', '.join(f'a{i}:I' for i in range(arity))
            args = ', '.join(f'a{i}' for i in range(arity))
            src = f'probe({params}) = {name}({args})\nmain = >Out ""\n'
            rc, d, err = at(src, '1:1')
            got = d and next((c['instances'] for c in d['callables'] if c['name'] == 'probe'), None)
            want = [{'args': ['I'] * arity, 'result': 'I', 'fails': sorted(fails), 'effects': sorted(effects)}]
            check(f'app contract of {name} matches the checker', rc == 0 and got == want, err or got)
            bad = f'main = x = {name}(' + ', '.join(['0'] * (arity + 1)) + '); >Out ""\n'
            rc, d, err = at(bad, '1:1')
            check(f'{name} rejects arguments outside its ABI arity', rc == 1 and
                  f'{name} takes {arity} argument(s)' in d.get('error', '') and
                  any(c['name'] == name for c in d.get('app_calls', [])), err or d)
            if arity:
                bad = f'main = x = {name}(' + ', '.join(['true'] + ['0'] * (arity - 1)) + '); >Out ""\n'
                rc, d, err = at(bad, '1:1')
                check(f'{name} rejects Boolean arguments in integer domains', rc == 1 and
                      'argument 1 must be an integer, got B' in d.get('error', ''), err or d)

    print(f"{len(failures)} failure(s)" if failures else "all context tests passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
