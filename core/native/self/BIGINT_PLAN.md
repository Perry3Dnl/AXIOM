# W-0460 working note: axs exact big integers (temporary; delete when the feature lands)

Rewritten by recovery review W-0588 (worker-deployds-1798042670590039) on base f219e26
(2020 lines, core/native/self/axs.axc). The previous text of this note (C-1565, base a55bfe5,
1974 lines) had stale line numbers and planned a runtime `__big` prelude/prim route and a
hand-written r_bigof routine. C-1584/C-1597/C-1742/C-1766/C-1789 left axs.axc untouched.

## Blocker (verified on base f219e26)
- `axs1` rejects `4611686018427387904` with "integer literal beyond 63 bits" (message 13, rc 1);
  axcheck accepts the same file (rc 0). No op 63, no big-int kind, no bigint test exists.
- /work/in/review.patch (sha256 bb165828...) is the artifact of C-1597/C-1742/C-1766/C-1789: it
  only adds this note and two build outputs (`.axs2_base`, `.axs3_base`). No source was written,
  so there is nothing to build (S-0077: check the patch's file list first).
- Base is healthy: native_axs_test.axc 10/10 checks (1.8 s); axs1 -> axs2 8.6 s, axs2 -> axs3
  9.6 s, identical bytes (sha256 bde61c528f475fc6bd698a559edb2c010b9f4b255dba0cffd6653df7f7794a2c).

## Verified object layout (f219e26)
- ptr is tagged (addr + 1). Object: rc word at ptr-1; info at ptr+7 = kind | (class << 8) |
  (shape << 16); len at ptr+15; cap at ptr+23; items at ptr+31, each word 8 bytes.
- kinds: 1 seq, 2 text, 3 record, 4 raw bytes; 5 and 6 are free for big positive / negative.
- class 255 means "never freed": r_free (859, label 400) skips it; static literals use it.
- litobj (1151) is the static literal object: `[hx("10000000000"), 2 + 255 * 256, len, len] ++
  [2*x | x <- xs]` (rc huge, kind 2, class 255, tagged items). Static data is writable (retain
  bumps rc there).
- r_release (862-864, label 500) frees kinds other than 1 and 3 directly (jumps to r_free, 400);
  tagged limbs (low bit 0) need no release, so no GC change is needed for kinds 5/6.
- retain(r) (782) bumps the rc word inline with no kind branch; emit op 37 (1112) is
  `daddr(0, g.lits[i]), addi(0, 0, 1), retain(0), push(0)`.

## Route for the retry: static literal objects, limbs built at compile time in AXIOM
No runtime construction routine, no prim, no CALLRT, no new prelude definition.

1. Representation. kind 5 = positive, 6 = negative. info = kind + 255 * 256 (class 255, shape 0).
   len = limb count, items = tagged limbs (limb * 2), little-endian, base 10^9 (fits in 30 bits;
   limb products stay below 10^18 < 2^62 for W-0461; printing needs no division), top limb != 0.
2. Compile-time limb builder (ordinary AXIOM in axs.axc; use fold/until/scan only, message 3):
   number tokens have e = exclusive end (lex ~87: `{k: 2, s: j, e: e, v: numval(bs, j, e)}`), so
   digits are c.bs[t.s .. t.e - 1]. Do NOT call unesc (1140): it starts at s+1 and stops at e-2,
   correct for `"..."` but it drops the first and last digit of an integer token.
   `biglimbs(bs, s, e)`: n = (e - s + 8) // 9; group k (0 = least significant) covers
   p = max(s, e - 9*(k+1)) .. e - 9*k - 1 and is `fold(0, p..q-1, (v, i) -> v*10 + (at(bs, i) - 48))`;
   then drop high zero groups (source may have leading zeros) with the first non-zero index:
   `[limbs[k] | k <- nz[0]..n - 1]`. Non-empty for every v < 0 literal (value >= 2^62).
3. Parser. primary (317-319): `t.k == 2` and `t.v < 0` -> `res(p + 1, l, [op(63, p, 0)])`
   instead of bad 13. unary (263-266): `v == 0 - 2` -> `res(p + 2, l, [op(63, p + 1, 1)])`
   instead of bad 13; keep v == -1 (negval(-1) = -2^62 stays tagged). A big literal is only
   negative when `-` precedes the digits directly: `-(4611...)` goes through op 10 (NEG), which
   needs big-int arithmetic and is out of scope here.
4. Literals. litof (1149): op 37 as is; op 63 -> `biglimbs(c.bs, t.s, t.e)`. layout (1167):
   `isl = [o.o == 37 or o.o == 63 | o <- code]`. Data writer (1178): replace
   `litobj(lits[i])` by `litw(code[i], lits[i])` where
   `litw(o, xs) = [hx("10000000000"), (o.o == 63 ? (o.b == 1 ? 6 : 5) : 2) + 255 * 256, len(xs), len(xs)] ++ [2*x | x <- xs]`.
5. emit (1077): add `| 63 ->` with the same four words as op 37 (1112), using g.lits[i].
6. r_eq (910-913, label 1400 at 910): (a) line 910 tests only a's tag bit; add
   `andr(2, 1, 1); jtbz(2, 0, 1491)` so an object vs a tagged int does not read b+7; (b) after
   kinds ka (x4) and kb (x5) are loaded at 911, compare them when either is >= 4 (bytes,
   big): `cmpi(4, 4); jbc(10, chk); cmpi(5, 4); jbc(11, ok); lab(chk): cmpr(4, 5); jbc(1, 1491);
   lab(ok):` using two new labels (1492 and 1493 are free) -> +big != -big, big != text.
7. Comparisons. One new hand-written routine r_cmp (lab 2800, free; 2900-3600 also free) added to
   runtime() (1058-1060). emit op 11 (1090) becomes
   `pop(1), pop(0), jbl(2800), cmpi(0, 0), cset(0, o.a), lsli(0, 0, 1), push(0)`
   with r_cmp returning a tagged -2/0/2 in x0: a == b -> 0; both even (tagged ints) -> signed
   compare as today; big vs tagged int -> sign of the big value (5 -> +, 6 -> -) because every
   big value has |v| >= 2^62; big vs big -> compare sign (kind), then limb count (+15), then
   limbs from the top (tagged values < 2^31, so cmpr is exact), multiplied by the sign; any other
   pointer pair -> raw signed compare as today.
8. WASM refusal. message (1960) add id 36 "integer literal beyond 63 bits is not compiled for
   WebAssembly"; compile() line 1997 add
   `wasm ? true -> ... ++ [op(30, o.a, 36) | o <- code, o.o == 63]`. Required because wop's
   default arm is `_ -> []` (would drop the push) and wpp (1484) has no 63 entry; compile()
   returns before wimage when errs is non-empty (2001). resolve (687) and arm_op (1071) leave
   op 63 untouched; no new arm in wop.
9. Test compiler/tests/axiom/bigint_test.axc: 4611686018427387903 == itself and
   < 4611686018427387904; -4611686018427387905 < -4611686018427387904 (kind 6 vs tagged -2^62,
   exercises the big-vs-tagged path); 1000000000000000000000000000000 (10^30) !=
   1000000000000000000000000000001; 1267650600228229401496703205376 (2^100) >
   633825300114114700748351602688 (2^99); equal and unequal negative big literals; a negative
   big on the left and a positive big on the right (sign decides).
10. Gates: axiom-test bigint_test.axc and native_axs_test.axc; axcheck core/native/self/axs.axc;
    rebuild axs1 -> axs2 and axs2 -> axs3 (~9 s each, `printf 'core/native/self/axs.axc\nOUT\n'`)
    and compare bytes; delete this file when the feature lands.

## Do not retry
- CALLRT / new prelude definition: rtname (679) is a fixed id table ending `_ -> "rt_inline"`;
  primcall (1130) and wprim (1475) map unknown ids to readline (2200 / 23).
- A runtime decimal-to-limb parser routine (r_bigof): unnecessary now that limbs are built at
  compile time in ordinary AXIOM arithmetic.
- unesc for number tokens (drops the first and last digit).
