#!/usr/bin/env python3
"""lincert_verify - independent re-check of the linear-fact certificates written by axc.py --certs=FILE.

Deliberately small and self-contained: it imports nothing from the checker, only the Python standard
library, and does exact rational arithmetic. Usage: lincert_verify.py certs.json [-v]

What one obligation states: the hypotheses listed (linear forms h >= 0) imply its goal.
  kind ge : goal >= 0          kind ne : goal != 0
Methods:
  const  : the goal has no atoms; its constant is checked directly.
  farkas : with target t = goal (ge) or side*goal - 1 (ne, side = +1 or -1), the non-negative
           multipliers give  S = sum(mult_i * h_i) + goal_mult * (-t - 1)  with every atom coefficient
           zero and constant S.k < 0. That refutes t <= -1, so t > -1. When goal_mult > 0 the rational
           bound is t >= -1 - S.k/goal_mult; if that bound is below 0, concluding t >= 0 needs the
           atoms to be integers (reported as "integrality"). goal_mult = 0 means the hypotheses
           contradict each other (reported as "vacuous").
  hyp    : (ne only) the goal is +/- a listed != hypothesis.
What it does NOT check: that the hypotheses are true of the program (they come from types,
conditions and bindings the checker derived), and that the goal is the obligation the program needed.
"""
import json, sys
from fractions import Fraction

class Bad(Exception): pass

def num(x):
    if not isinstance(x, str): raise Bad(f"number must be a string, got {x!r}")
    try: return Fraction(x)
    except (ValueError, ZeroDivisionError): raise Bad(f"not a rational: {x!r}")

def lin(d):
    if not isinstance(d, dict) or set(d) != {'c', 'k'} or not isinstance(d['c'], dict): raise Bad(f"bad linear form {d!r}")
    return {a: num(v) for a, v in d['c'].items() if num(v) != 0}, num(d['k'])

def add(acc, l, f):
    c, k = l
    for a, v in c.items(): acc[0][a] = acc[0].get(a, 0) + f * v
    return acc[0], acc[1] + f * k

def integral(l): return all(v.denominator == 1 for v in l[0].values()) and l[1].denominator == 1

def check(o):
    """Returns a set of notes for a valid obligation; raises Bad otherwise."""
    kind, method = o.get('kind'), o.get('method')
    if kind not in ('ge', 'ne'): raise Bad(f"unknown kind {kind!r}")
    goal = lin(o.get('goal'))
    if method == 'const':
        if goal[0]: raise Bad("const goal has atoms")
        if not (goal[1] >= 0 if kind == 'ge' else goal[1] != 0): raise Bad(f"constant goal is false: {goal[1]}")
        return {'const'}
    if method == 'hyp':
        if kind != 'ne': raise Bad("hyp method is only for ne")
        h = lin(o.get('hyp'))
        neg = ({a: -v for a, v in goal[0].items()}, -goal[1])
        if h != goal and h != neg: raise Bad("goal is not +/- the cited != hypothesis")
        return {'hyp'}
    if method != 'farkas': raise Bad(f"unknown method {method!r}")
    side = o.get('side')
    if type(side) is not int: raise Bad(f"side must be the JSON integer 1 or -1, got {side!r}")   # no bool, no float
    if kind == 'ge' and side != 1 or kind == 'ne' and side not in (1, -1): raise Bad(f"bad side {side!r}")
    t = goal if kind == 'ge' else ({a: side * v for a, v in goal[0].items()}, side * goal[1] - 1)
    gm = num(o.get('goal_mult'))
    if gm < 0: raise Bad("negative goal multiplier")
    acc = ({}, Fraction(0))
    hyps = o.get('hyps')
    if not isinstance(hyps, list): raise Bad("hyps must be a list")
    for h in hyps:
        m = num(h.get('mult'))
        if m < 0: raise Bad("negative hypothesis multiplier")
        acc = add(acc, lin(h.get('lin')), m)
    acc = add(acc, ({a: -v for a, v in t[0].items()}, -t[1] - 1), gm)
    left = {a: v for a, v in acc[0].items() if v != 0}
    if left: raise Bad(f"combination leaves atoms {sorted(left)}")
    if not acc[1] < 0: raise Bad(f"combination constant {acc[1]} is not negative")
    if gm == 0: return {'vacuous'}
    if -1 - acc[1] / gm >= 0: return {'rational'}
    if not integral(t): raise Bad("integer rounding used on a target with non-integer coefficients")
    return {'integrality'}

def main(argv):
    if len(argv) < 2: print("usage: lincert_verify.py certs.json [-v]", file=sys.stderr); return 2
    try:
        with open(argv[1], encoding='utf-8') as f: doc = json.load(f)
    except (OSError, ValueError) as e: print(f"cannot read certificates: {e}", file=sys.stderr); return 2
    if not isinstance(doc, dict) or doc.get('format') != 'axiom-lincert/1' or not isinstance(doc.get('obligations'), list):
        print("not an axiom-lincert/1 file", file=sys.stderr); return 2
    tally, bad = {}, 0
    for i, o in enumerate(doc['obligations']):
        try:
            if not isinstance(o, dict): raise Bad("obligation must be an object")
            notes = check(o)
        except (Bad, AttributeError, TypeError) as e:
            bad += 1; print(f"REJECT #{i} ({o.get('site', '?') if isinstance(o, dict) else '?'}): {e}"); continue
        for n in notes: tally[n] = tally.get(n, 0) + 1
        if '-v' in argv: print(f"ok #{i} {o['kind']} {o['method']} {sorted(notes)} at {o.get('site', '?')}")
    n = len(doc['obligations'])
    print(f"{doc.get('source', '?')}: {n - bad}/{n} obligations verified " + ' '.join(f"{k}={v}" for k, v in sorted(tally.items())))
    return 1 if bad else 0

if __name__ == '__main__':
    sys.exit(main(sys.argv))
