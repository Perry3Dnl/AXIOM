#!/usr/bin/env python3
"""Value provenance for a compiled AXIOM program: which observations can reach each way out.

    python3 tools/flow.py program.axiom [--json] [--strict] [--deny SOURCE:SINK[:data|any]] [--allow SOURCE:SINK]

Reads a format-2 program (the binary, so it works for any compiler) and reports,
for each way values leave the program (>Out, >File, >Net, >Relay), which
observations (@In, @In.secret, @Rnd, @Scr, @Net, @Relay, @Env, @Clock) can
influence what is emitted there:

  data     the observed value, or something computed from it, is part of what is emitted
  control  the observation decides whether, how often or which emission happens
           (a branch, loop count or failure depends on it), e.g. printing one '*' per
           character of a secret leaks its length

Policy: by default no sink may receive @In.secret as data; control flows are
reported but allowed, because this analysis over-approximates them (an index the
compiler proved in range still counts as a possible failure point). --strict
makes every rule cover control flows too. --deny adds a rule (mode defaults to
any), --allow removes the rules for SOURCE:SINK; SOURCE and SINK may be '*'.
Exit 1 if a rule is broken, 2 for a usage or format error.

The analysis is conservative (sound for the explicit and branch-based flows it
models, never guesses a flow away). Opcode behaviour comes only from
registry/registry.json ("defs", "calls", "observes", "emits"), so an opcode the
registry does not describe is an error, not a silent hole. Not modelled: timing,
resource exhaustion, and whether the program terminates; a call through a
closure is assumed to reach every function the program turns into a closure.
Idea after Perry's Lineage ("why does this value have this value?"), applied
statically to whole programs.
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
PC = '#pc'


class FormatError(Exception):
    pass


class Reader:
    def __init__(self, b, pos=0, end=None):
        self.b, self.p, self.end = b, pos, len(b) if end is None else end

    def uv(self):
        v, sh = 0, 0
        while True:
            if self.p >= self.end:
                raise FormatError('truncated varint')
            x = self.b[self.p]; self.p += 1
            v |= (x & 127) << sh; sh += 7
            if not x & 128:
                return v

    def take(self, n):
        if self.p + n > self.end:
            raise FormatError('truncated section')
        s = self.b[self.p:self.p + n]; self.p += n
        return s


def load_ops():
    reg = json.loads((ROOT / 'registry' / 'registry.json').read_text(encoding='utf-8'))
    return {e['code']: e for e in reg['opcodes']}


def decode(data, ops):
    if data[:4] != b'AXM\x02':
        raise FormatError('not a format-2 AXIOM program')
    r = Reader(data, 4)
    rev = r.uv()
    if rev not in (2, 3):
        raise FormatError(f'unknown registry revision {rev}')
    consts = [r.take(r.uv()).decode('utf-8', 'replace') for _ in range(r.uv())]
    for _ in range(r.uv()):
        r.uv(); r.uv()
    funcs = []
    for _ in range(r.uv()):
        nparams, _, n = r.uv(), r.uv(), r.uv()
        start = r.p; r.take(n)
        funcs.append((nparams, decode_code(data, start, start + n, ops)))
    entry = r.uv()
    if entry >= len(funcs):
        raise FormatError('entry out of range')
    annex = {}
    while rev == 3 and r.p < len(data):         # chunks (FORMAT.md); unknown kinds are skipped
        kind, n = r.uv(), r.uv()
        body = Reader(data, r.p, r.p + n); r.take(n)
        text = lambda: body.take(body.uv()).decode('utf-8', 'replace')
        if kind == 1:
            annex['names'] = [text() for _ in range(body.uv())]
        elif kind == 2:
            annex['sources'] = [text() for _ in range(body.uv())]
        elif kind == 3:
            annex['lines'] = [[(body.uv(), body.uv(), body.uv(), body.uv()) for _ in range(body.uv())]
                              for _ in range(body.uv())]
        elif kind == 4:
            annex['digest'] = text()
    if r.p != len(data):
        raise FormatError('trailing bytes after entry')
    return funcs, entry, consts, annex


def site_name(annex, fi, at):
    """'show, line 2:13' from the annex, or 'function 3 @ 17' without one."""
    names, lines, sources = annex.get('names'), annex.get('lines'), annex.get('sources', [])
    where = None
    if lines and fi < len(lines):
        for off, si, ln, col in lines[fi]:
            if off <= at:
                src = sources[si] if si < len(sources) else ''
                where = (src + ' ' if src else '') + f'line {ln}:{col}'
    who = names[fi] if names and fi < len(names) else f'function {fi}'
    return f'{who}, {where}' if where else f'{who} @ {at}'


def decode_code(data, start, end, ops):
    r, ins = Reader(data, start, end), []
    while r.p < end:
        at = r.p - start
        code = r.uv()
        if code not in ops:
            raise FormatError(f'opcode {code} at {at} is not in registry.json')
        e = ops[code]
        if 'defs' not in e:
            raise FormatError(f'opcode {e["name"]} has no flow description in registry.json')
        args = []
        for k in e['operands']:
            if k in 'rcufj':
                args.append(r.uv())
            elif k == 'i':
                z = r.uv(); args.append(z >> 1 if not z & 1 else -((z + 1) >> 1))
            elif k == 'L':
                args.append([r.uv() for _ in range(r.uv())])
            elif k == 'P':
                n = r.uv(); args.append([(r.uv(), r.uv()) for _ in range(n)])
        ins.append((at, e, args))
    return ins


def ctl(labels):
    return frozenset((n, True) for n, _ in labels)


# A value is (labels, fields): labels apply to the whole value; fields is None, or a frozenset of
# (field name, labels) for a record whose fields are tracked separately (so that p.first does not
# inherit p.password). A label is (name, is_control). '#p<i>' stands for parameter i of the
# function being summarised, '#p<i>.<f>' for field f of it, and '#pc' for the caller's control context.
BOTTOM = (frozenset(), None)


def flat(v):
    out = set(v[0])
    for _, lab in v[1] or ():
        out |= lab
    return frozenset(out)


def join(v, w):
    if v is None:
        return w
    if v[1] is not None and w[1] is not None:
        f = dict(v[1])
        for n, lab in w[1]:
            f[n] = f.get(n, frozenset()) | lab
        return (v[0] | w[0], frozenset(f.items()))
    return (flat(v) | flat(w), None)


def plus(v, labels):
    return (v[0] | frozenset(labels), v[1])


def field(v, name):
    if v[1] is not None:
        f = dict(v[1])
        if name in f:
            return (v[0] | f[name], None)
        return (flat(v), None)
    out = set()
    for n, c in v[0]:
        out.add((n + '.' + name, c) if n.startswith('#p') and n != PC and '.' not in n else (n, c))
    return (frozenset(out), None)


def subst(labels, params, pc):
    out = set()
    for n, c in labels:
        if n == PC:
            src = pc
        elif n.startswith('#p'):
            k, _, fname = n[2:].partition('.')
            p = params[int(k)] if int(k) < len(params) else BOTTOM
            src = field(p, fname)[0] if fname else flat(p)
        else:
            out.add((n, c)); continue
        out |= ctl(src) if c else src
    return frozenset(out)


def subst_value(v, params, pc):
    return (subst(v[0], params, pc),
            None if v[1] is None else frozenset((n, subst(lab, params, pc)) for n, lab in v[1]))


def regions(ins):
    """Byte ranges controlled by each conditional jump (structured code; loops widened)."""
    back = [(a, args[0]) for a, e, args in ins if e['name'] == 'JMP' and args[0] <= a]
    out = []
    for a, e, args in ins:
        if e['name'] in ('JF', 'JT'):
            lo, hi = min(a, args[1]), max(a, args[1])
            for j, h in back:                       # a loop exit decides how often the body runs
                if h <= a < j:
                    lo, hi = min(lo, h), max(hi, j)
            out.append((args[0], lo, hi, a))
    return out


UNKNOWN = object()


def constants(ins, ctx):
    """Registers holding one known Boolean or integer literal in every definition (flow-insensitive)."""
    val = {i: c for i, c in enumerate(ctx) if c is not None}
    for _ in range(len(ins) + 2):
        defs = {}
        for _, e, args in ins:
            name = e['name']
            for d in e['defs']:
                if name in ('LBOOL', 'LINT'):
                    v = bool(args[1]) if name == 'LBOOL' else args[1]
                elif name == 'MOVE':
                    v = val.get(args[1], UNKNOWN)
                elif name == 'EQ' and args[1] in val and args[2] in val:
                    v = val[args[1]] == val[args[2]]
                elif name == 'NOT' and isinstance(val.get(args[1]), bool):
                    v = not val[args[1]]
                else:
                    v = UNKNOWN
                defs.setdefault(args[d], []).append(v)
        new = {i: c for i, c in enumerate(ctx) if c is not None and i not in defs}
        for r, vs in defs.items():
            if r >= len(ctx) and all(v is not UNKNOWN and v == vs[0] and type(v) is type(vs[0]) for v in vs):
                new[r] = vs[0]
        if new == val:
            break
        val = new
    return val


def reachable(ins, val):
    """Instruction offsets reachable from the start when known-constant conditions decide branches."""
    index = {a: k for k, (a, _, _) in enumerate(ins)}
    seen, todo = set(), [0] if ins else []
    while todo:
        k = todo.pop()
        if k in seen or k >= len(ins):
            continue
        seen.add(k)
        at, e, args = ins[k]
        name = e['name']
        if name in ('RET', 'FAIL', 'RAISE'):
            continue
        if name == 'JMP':
            todo.append(index.get(args[0], len(ins))); continue
        if name in ('JF', 'JT'):
            c = val.get(args[0], UNKNOWN)
            if isinstance(c, bool):
                jump = (not c) if name == 'JF' else c
                todo.append(index.get(args[1], len(ins)) if jump else k + 1)
                continue
            todo.append(index.get(args[1], len(ins)))
        todo.append(k + 1)
    return {ins[k][0] for k in seen}


def analyse(funcs, entry, consts):
    closure_targets = sorted({args[1] for _, ins in funcs for _, e, args in ins if e['name'] == 'CLOS'})
    # Summaries are per (function, context): the context holds the known literal value of each
    # parameter (or None), so a call like ask(q, false) is analysed without the branch it never takes.
    summ = {}
    EMPTY = dict(ret=BOTTOM, emits={}, decide=frozenset(), fails=frozenset())

    def summary(t, ctx):
        key = (t, ctx)
        if key not in summ:
            summ[key] = EMPTY
        return summ[key]

    def run(fi, ctx):
        nparams, all_ins = funcs[fi]
        val = constants(all_ins, ctx)
        live = reachable(all_ins, val)
        ins = [x for x in all_ins if x[0] in live]
        regs = {i: (frozenset({(f'#p{i}', False)}), None) for i in range(nparams)}
        get = lambda r: regs.get(r, BOTTOM)
        branches = [b for b in regions(all_ins) if b[3] in live and not isinstance(val.get(b[0], UNKNOWN), bool)]
        loops = [(args[0], a) for a, e, args in ins if e['name'] == 'JMP' and args[0] <= a]
        fail_points = {}
        changed = True
        while changed:
            changed = False
            ret, emits, decide, failing = None, {}, set(), set()
            for at, e, args in ins:
                pc = {(PC, True)}
                for cond, lo, hi, _ in branches:
                    if lo < at < hi:
                        pc |= ctl(flat(get(cond)))
                for fa, lab in fail_points.items():   # a possible failure decides whether later work happens
                    lo = min([h for h, j in loops if h <= fa < j], default=fa)
                    if at > fa or lo <= at < fa:
                        pc |= lab
                pc = frozenset(pc)
                kinds, defs, calls, name = e['operands'], set(e['defs']), set(e.get('calls', [])), e['name']
                reads = set()
                for i, k in enumerate(kinds):
                    if i in defs or (i in calls and k == 'f'):
                        continue
                    if k == 'r':
                        reads |= flat(get(args[i]))
                    elif k == 'L':
                        for x in args[i]:
                            reads |= flat(get(x))
                    elif k == 'P':
                        for _, x in args[i]:
                            reads |= flat(get(x))
                direct = name in ('CALLF', 'TRYF')     # arguments reach the result only through the callee
                value = None if direct else (frozenset(reads), None)
                if name == 'REC':
                    value = (frozenset(), frozenset((consts[c] if c < len(consts) else str(c), flat(get(x)))
                                                    for c, x in args[1]))
                elif name == 'MOVE':
                    value = get(args[1])
                elif name == 'GET':
                    value = field(get(args[1]), consts[args[2]] if args[2] < len(consts) else str(args[2]))
                # budget observes the clock only with an ms limit (mask bit 4, manual 8a); steps and cells are deterministic
                if 'observes' in e and not (name == 'BUDGET' and not args[-1] & 4):
                    value = plus(value, {(e['observes'], False)})
                may_fail = set()
                if e.get('fails'):
                    # A device that refuses or fails reveals its availability, not the value it would have given.
                    may_fail = (set() if 'observes' in e or 'emits' in e else ctl(reads)) | pc
                for i in calls:
                    targets = [args[i]] if kinds[i] == 'f' else closure_targets
                    for t in targets:
                        if direct:
                            argregs = [x for k, a in zip(kinds, args) if k == 'L' for x in a]
                            ps = [get(x) for x in argregs]
                            sub_ctx = tuple(val.get(x) for x in argregs)
                        else:                       # closure or budgeted call: every parameter may see every input
                            ps = [(frozenset(reads), None)] * funcs[t][0]
                            sub_ctx = (None,) * funcs[t][0]
                        s = summary(t, sub_ctx)
                        r = subst_value(s['ret'], ps, pc)
                        value = join(value, r) if direct else plus(value, flat(r))
                        for site, lab in s['emits'].items():
                            emits.setdefault(site, set()).update(subst(lab, ps, pc))
                        d = subst(s['decide'], ps, pc)
                        decide |= d
                        if name == 'TRYF':          # a caught failure reveals what decided it
                            value = plus(value, ctl(d) | subst(s['fails'], ps, pc))
                        else:
                            may_fail |= subst(s['fails'], ps, pc)
                value = value or BOTTOM
                if name in ('JF', 'JT', 'RAISE'):
                    decide |= ctl(reads)
                if name in ('RET', 'RAISE'):
                    ret = join(ret, plus(get(args[0]), pc))
                if 'emits' in e:
                    emits.setdefault((e['emits'], fi, at), set()).update(reads | pc)
                if may_fail:
                    failing |= may_fail
                    old = fail_points.get(at, frozenset())
                    if not frozenset(may_fail) <= old:
                        fail_points[at] = old | frozenset(may_fail); changed = True
                for d in defs:
                    new = join(regs.get(args[d]), plus(value, pc))
                    if new != regs.get(args[d]):
                        regs[args[d]] = new; changed = True
        return dict(ret=ret or BOTTOM, emits={k: frozenset(v) for k, v in emits.items()},
                    decide=frozenset(decide), fails=frozenset(ctl(failing)))

    summary(entry, ())
    for _ in range(500):
        stable, known = True, len(summ)
        for key in sorted(summ, key=repr):
            s = run(*key)
            if s != summ[key]:
                summ[key] = s; stable = False
        if stable and len(summ) == known:
            break
    else:
        raise FormatError('flow analysis did not converge')
    report, sites = {}, []
    for (sink, fi, at), labels in sorted(summ[(entry, ())]['emits'].items()):
        real = {(n, c) for n, c in labels if not n.startswith('#')}
        here = {n: ('data' if (n, False) in real else 'control') for n, _ in sorted(real)}
        merged = report.setdefault(sink, {})
        for n, how in here.items():
            if merged.get(n) != 'data':
                merged[n] = how
        sites.append((sink, fi, at, here))
    return report, sites


def check(sites, rules, annex):
    broken = []
    for src, sink, mode in rules:
        for s, fi, at, labels in sites:
            if sink not in ('*', s):
                continue
            for n, how in labels.items():
                if src in ('*', n) and (mode == 'any' or how == mode):
                    broken.append(f'{n} reaches {s} ({how}) at {site_name(annex, fi, at)}')
    return sorted(set(broken))


def registry_digest():
    sys.path.insert(0, str(ROOT / "compiler"))
    from axc_registry import REGISTRY_DIGEST   # kept current by tools/registry/build.sh --check
    return REGISTRY_DIGEST


def main(argv):
    args, rules = [], {('@In.secret', '*', 'data')}
    i = 1
    while i < len(argv):
        a = argv[i]
        if a in ('--allow', '--deny') and i + 1 < len(argv):
            parts = argv[i + 1].split(':')
            if len(parts) == 2:
                parts.append('any')
            if len(parts) != 3 or parts[2] not in ('data', 'any'):
                print(__doc__.strip(), file=sys.stderr); return 2
            if a == '--deny':
                rules.add(tuple(parts))
            else:
                rules = {r for r in rules if r[:2] != tuple(parts[:2])}
            i += 2; continue
        if a == '--strict':
            rules = {(r[0], r[1], 'any') for r in rules}; i += 1; continue
        if a == '--json' or not a.startswith('--'):
            args.append(a); i += 1; continue
        print(__doc__.strip(), file=sys.stderr); return 2
    files = [a for a in args if a != '--json']
    if len(files) != 1:
        print(__doc__.strip(), file=sys.stderr); return 2
    try:
        funcs, entry, consts, annex = decode(Path(files[0]).read_bytes(), load_ops())
        if 'digest' in annex and annex['digest'] != registry_digest():
            raise FormatError('the program was built against another registry numbering (annex digest differs); recompile it')
        report, sites = analyse(funcs, entry, consts)
    except (OSError, FormatError) as e:
        print(f'flow: {e}', file=sys.stderr); return 2
    broken = check(sites, rules, annex)
    if '--json' in args:
        print(json.dumps({'emits': report, 'violations': broken}, indent=1, sort_keys=True))
    else:
        if not report:
            print('no emissions')
        for sink in sorted(report):
            labels = report[sink]
            print(f'{sink}: ' + (', '.join(f'{n} ({how})' for n, how in labels.items()) if labels else 'constant (no observation reaches it)'))
        for b in broken:
            print('violation: ' + b)
    return 1 if broken else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
