# W-0477 working notes: EXONOMS .axc format-2 emitter for semantics/failure

Scratch analysis for the next session on W-0477 (delete before final completion if not wanted in the PR).
No tool implementation exists yet on the base.

## Current-source host and reference output

Build host: `make -C axiom_adapter axiom-host AX_TLS=none`. The checked-in
bin/linux-x86_64/axiom-host does run format-2 hello/input/failure here (it printed `Hello from AXIOM.`,
`echo:41`, and `!Expected`), so the header and small images work; it rejects the 721-byte semantics image
with F_PROGRAM_FORMAT, which is consistent with the stale binary lacking the newer opcodes. Use the
rebuilt host for parity checks (W-0610 correction).

Reference files made with `python3 compiler/axc.py runtime/examples/NAME.axc -o OUT`:
- hello.axiom 38 bytes: `axiom-host` prints `Hello from AXIOM.` exit 0
- input.axiom 40 bytes: with stdin `41\n` prints `echo:41` exit 0
- semantics.axiom 721 bytes: prints 8 lines `1234567890123456789012345678907`, `1/2`, `55`, `50`, `6`, `3`, `caught`, `budget`, exit 0
- failure.axiom 51 bytes: prints `{"status":"failed","issue":"!Expected","instruction":0,"function":0,"at":7}`, exit 1
- long source `main = >Out enc(Dec, until(s -> false, s -> s+1, 0, 1000000000)) ++ "\n"` compiles to
  almost immediate failure/loop-free answer? See dump below; runs on host.
- `tools/build_android_assets.py` currently compiles the 4 examples into
  `android/app/src/main/assets/programs/*.axiom`, writes `main = >Out enc(Dec, until(...)) ...` as
  `android/app/src/androidTest/assets/programs/long.axc` and compiles it to `long.axiom`, and writes
  `android/app/src/androidTest/assets/programs/invalid.axiom` = `nope`.

## Format 2 layout (from axiom_adapter/axiom_vm2.c run2 ~2707-2746)

Bytes: `AXM\x02` then uv(rev=2) [header starts after magic 4 bytes], uv(nconst),
for each const: uv(len) + UTF-8 bytes; uv(nfail), for each fail: uv(code>=16), uv(name_const_index);
uv(nfunc) (>=1), for each func: uv(nparams), uv(nregs) (nr<=MAX_REGS, np<=nr), uv(len>0), code bytes;
uv(entry) with funcs[entry].nparams==0. Canonical unsigned base-128 varints (LSB group first).
Signed ints in the code use zigzag: uv(2*n if n>=0 else -2*n-1) = zz(n).

## Instruction byte layout

From compiler/axc_registry.py OPS: opcode uv, then operands per spec string:
`r`=register uv, `c`=const index uv, `u`=unsigned uv, `f`=function id uv, `i`=signed zz varint,
`j`=code byte offset uv, `s`/`t` etc. as in OPS (see registry). `L` = uv(count)+count regs;
`P` = uv(count)+count pairs of uv const index, uv register.

## Complete instruction dumps (opcode names, register/const/function indices)

Compiled by axc.py on this base; full `semantics.axc` dump follows (register numbers are axc.py's):

consts: ['\n', 'record', 'answer', 'label', 'caught', 'steps', 'budget']
fails: {}
specs: {('main', ()): 0, ('sum', (('Seq', 'N'),)): 1, ('sum', (('Seq', 'I'),)): 3}
--- func 0 name=main nparams=0 nregs=99
       0 LINT r:0 i:123456789012345678901234567890
      16 LINT r:1 i:10
      19 MUL r:2 r:0 r:1
      23 LINT r:3 i:7
      26 ADD r:4 r:2 r:3
      30 ENC r:5 u:1 r:4
      34 LTXT r:6 c:0
      37 CAT r:7 r:5 r:6
      41 OUT r:7
      43 LINT r:9 i:1
      46 LINT r:10 i:3
      49 DIV r:11 r:9 r:10
      53 LINT r:12 i:1
      56 LINT r:13 i:6
      59 DIV r:14 r:12 r:13
      63 ADD r:15 r:11 r:14
      67 ENC r:16 u:1 r:15
      71 LTXT r:17 c:0
      74 CAT r:18 r:16 r:17
      78 OUT r:18
      80 SEQ r:20 L[0:]
      83 LINT r:21 i:1
      86 LINT r:22 i:5
      89 LINT r:23 i:1
      92 RANGE r:24 r:21 r:22 r:23
      97 LEN r:25 r:24
     100 LINT r:26 i:0
     103 LINT r:27 i:1
     106 LT r:28 r:26 r:25
     110 JF r:28 j:132
     114 IDX r:29 r:24 r:26
     118 MUL r:30 r:29 r:29
     122 PUSH r:20 r:20 r:30
     126 ADD r:26 r:26 r:27
     130 JMP j:106
     132 CALLF r:31 f:1 L[1:20]
     137 ENC r:32 u:1 r:31
     141 LTXT r:33 c:0
     144 CAT r:34 r:32 r:33
     148 OUT r:34
     150 LINT r:36 i:42
     153 LTXT r:37 c:1
     156 REC r:38 P[2:2=36,3=37]
     163 LINT r:39 i:8
     166 CLOS r:40 f:5 L[1:38]
     171 CALL r:41 r:40 L[1:39]
     176 ENC r:42 u:1 r:41
     180 LTXT r:43 c:0
     183 CAT r:44 r:42 r:43
     187 OUT r:44
     189 LINT r:46 i:5
     192 LINT r:47 i:3
     195 BXOR r:48 r:46 r:47
     199 ENC r:49 u:1 r:48
     203 LTXT r:50 c:0
     206 CAT r:51 r:49 r:50
     210 OUT r:51
     212 LINT r:53 i:0
     215 LINT r:54 i:0
     218 LINT r:55 i:0
     221 SEQ r:56 L[3:53,54,55]
     227 LINT r:57 i:0
     230 LINT r:58 i:2
     233 LINT r:59 i:2
     236 SEQ r:60 L[3:57,58,59]
     242 CLOS r:61 f:6 L[0:]
     246 CLOS r:62 f:7 L[0:]
     250 MOVE r:63 r:56
     253 LINT r:56 i:0
     256 LEN r:64 r:60
     259 LINT r:65 i:0
     262 LINT r:66 i:1
     265 LT r:67 r:65 r:64
     269 JF r:67 j:333
     273 IDX r:68 r:60 r:65
     277 CALL r:69 r:61 L[2:63,68]
     283 LEN r:70 r:69
     286 LINT r:71 i:0
     289 LT r:72 r:71 r:70
     293 JF r:72 j:323
     297 IDX r:73 r:69 r:71
     301 IDX r:74 r:63 r:73
     305 CALL r:75 r:62 L[2:74,68]
     311 SETX r:63 r:63 r:73 r:75
     316 ADD r:71 r:71 r:66
     320 JMP j:289
     323 LINT r:69 i:0
     326 ADD r:65 r:65 r:66
     330 JMP j:265
     333 CALLF r:76 f:1 L[1:63]
     338 ENC r:77 u:1 r:76
     342 LTXT r:78 c:0
     345 CAT r:79 r:77 r:78
     349 OUT r:79
     351 TRYF r:81 r:82 f:8 L[0:]
     356 JT r:82 j:382
     360 LINT r:84 i:1
     363 EQ r:84 r:84 r:81
     367 JF r:84 j:380
     371 LTXT r:85 c:4
     374 MOVE r:83 r:85
     377 JMP j:392
     380 RAISE r:81
     382 ENC r:86 u:1 r:81
     386 MOVE r:83 r:86
     389 JMP j:392
     392 LTXT r:87 c:0
     395 CAT r:88 r:83 r:87
     399 OUT r:88
     401 TRYF r:90 r:91 f:10 L[0:]
     406 JT r:91 j:432
     410 LINT r:93 i:10
     413 EQ r:93 r:93 r:90
     417 JF r:93 j:430
     421 LTXT r:94 c:6
     424 MOVE r:92 r:94
     427 JMP j:442
     430 RAISE r:90
     432 ENC r:95 u:1 r:90
     436 MOVE r:92 r:95
     439 JMP j:442
     442 LTXT r:96 c:0
     445 CAT r:97 r:92 r:96
     449 OUT r:97
     451 RET r:98
--- func 1 name=sum nparams=1 nregs=9
       0 LINT r:1 i:0
       3 CLOS r:2 f:2 L[0:]
       7 MOVE r:3 r:1
      10 LEN r:4 r:0
      13 LINT r:5 i:0
      16 LINT r:6 i:1
      19 LT r:7 r:5 r:4
      23 JF r:7 j:42
      26 IDX r:8 r:0 r:5
      30 CALL r:3 r:2 L[2:3,8]
      36 ADD r:5 r:5 r:6
      40 JMP j:19
      42 RET r:3
--- func 2 name=sum (function value) nparams=2 nregs=3
       0 ADD r:2 r:0 r:1
       4 RET r:2
--- func 3 name=sum nparams=1 nregs=10
       0 LINT r:1 i:0
       3 CLOS r:3 f:4 L[0:]
       7 MOVE r:4 r:1
      10 LEN r:5 r:0
      13 LINT r:6 i:0
      16 LINT r:7 i:1
      19 LT r:8 r:6 r:5
      23 JF r:8 j:42
      26 IDX r:9 r:0 r:6
      30 CALL r:4 r:3 L[2:4,9]
      36 ADD r:6 r:6 r:7
      40 JMP j:19
      42 RET r:4
--- func 4 name=sum (function value) nparams=2 nregs=3
       0 ADD r:2 r:0 r:1
       4 RET r:2
--- func 5 name=main (function value) nparams=2 nregs=4
       0 GET r:2 r:0 c:2
       4 ADD r:3 r:1 r:2
       8 RET r:3
--- func 6 name=main (function value) nparams=2 nregs=3
       0 SEQ r:2 L[1:1]
       4 RET r:2
--- func 7 name=main (function value) nparams=2 nregs=4
       0 LINT r:2 i:1
       3 ADD r:3 r:0 r:2
       7 RET r:3
--- func 8 name=main (function value) nparams=0 nregs=3
       0 LINT r:0 i:1
       3 LINT r:1 i:0
       6 IDIV r:2 r:0 r:1
      10 RET r:2
--- func 9 name=main (function value) nparams=0 nregs=5
       0 LINT r:0 i:1
       3 LINT r:1 i:10
       6 LINT r:2 i:1
       9 RANGE r:3 r:0 r:1 r:2
      14 CALLF r:4 f:3 L[1:3]
      19 RET r:4
--- func 10 name=main (function value) nparams=0 nregs=5
       0 LINT r:0 i:1
       3 REC r:1 P[1:5=0]
       8 CLOS r:2 f:9 L[0:]
      12 GET r:3 r:1 c:5
      16 BUDGET r:4 r:2 r:3 r:1 r:1 u:1
      23 RET r:4
entry: [(('main', ()), 0), (('sum', (('Seq', 'N'),)), 1), (('sum', (('Seq', 'I'),)), 3)]

hello.axc:
```
consts: ['Hello from AXIOM.\n']
func 0 main nparams=0 nregs=2: LTXT r0 c0; OUT r0; RET r1
```
input.axc:
```
consts: ['echo:', '\n']
func 0 main nparams=0 nregs=6: LTXT r0 c0; INLINE r1; CAT r2 r0 r1; LTXT r3 c1; CAT r4 r2 r3; OUT r4; RET r5
```
failure.axc:
```
consts: ['unreachable', '!Expected']; fails: {'Expected': 16}
func 0 main nparams=0 nregs=3: LBOOL r0 u0; JT r0 -> 8; FAIL u16; LTXT r1 c0; OUT r1; RET r2
```
long source:
```
consts: ['\n']
func 0 main nparams=0 nregs=13: LINT r0 0; LINT r1 1000000000; CLOS r2 f1 L[0]; CLOS r3 f2 L[0];
  MOVE r4 r0; LINT r5 0; LINT r6 1; CALL r7 r2 L[1:4]; JT r7 -> 55;
  EQ r8 r5 r1; JT r8 -> 53; CALL r4 r3 L[1:4]; ADD r5 r5 r6; JMP -> 27; FAIL u6;
  ENC r9 u1 r4; LTXT r10 c0; CAT r11 r9 r10; OUT r11; RET r12
func 1 main(fn) nparams=1 nregs=2: LBOOL r1 u0; RET r1
func 2 main(fn) nparams=1 nregs=3: LINT r1 1; ADD r2 r0 r1; RET r2
```
Builtins used by semantics are ordinary AXIOM prelude functions in the reference (funcs 1..10):
sum(N) loops with CALL of a closure, TRYF/RAISE, BUDGET, REC/GET, CLOS/CALL, RANGE, LEN, IDX, SEQ/ROX.
The VM's TRYF layout from dump: `TRYF rFAIL rOK fHandler L[captures]` then `JT rOK -> else`
and handler body ends with a `RET` to the value register? (see funcs 8-10 dumps in sem dump above).

## Suggested implementation plan for next session

1. Write a self-contained `.axc` emitter (e.g. tools/axc_emit.axc) that lexes/parses the subset used by
   hello/input/semantics/failure/long and emits format-2 directly with its own simple register
   allocation (behavior-wise acceptance, no need to match axc.py register numbers). Required constructs:
   int/text/bool literals, binary + - * / (div), comparisons, ++, seq/range/comprehension, lambda,
   call, record `{k:v}`, get `.`, enc(Dec,x) ENC, xor BXOR, sum builtin, scatter (SEQ/IDX/SETX),
   `need cond !Fail`, `try`/`catch` around budget (TRYF/RAISE), `until` for long, OUT, INLINE, RET.
   Implement sum/scatter/until as emitter-generated helper functions or inline as in dumps.
2. Verify emitted bytes on current-source host above (byte-parity optional for semantics/failure).
3. Wire Android assets: decide how CI runs the AXIOM tool with no python3/axc.py. Open question:
   `axiom_adapter/axiom-host` runs format-2 `.axiom` bytecode, but there is no python-free way yet to
   compile the emitter `.axc` in CI (axs1 bootstrap in tools/test/build.sh calls python3; no axs seed
   exists on this base). Options: (a) check in the emitter's generated `.axiom` as bootstrap image
   alongside its `.axc` source and run `axiom-host tools/axc_emit.axiom`, or (b) use a checked-in axs
   seed from W-0056 when available. The tool should support emitting the 4 examples plus long.axc /
   invalid.axiom for the android asset dirs so the workflow step can call it directly.

## Session 2 findings (before implementation)

- Split 1 (W-0475, hello/input emitter) is NOT in this base (commit 8e41e7b): no tools/axc_emit.axc
  exists, and W-0475 is running concurrently (C-1606). On this branch build a self-contained
  `tools/axc_emit.axc` covering all of hello/input/semantics/failure/long; expect a merge conflict
  with W-0475 and coordinate/reuse its parser when both land.
- Format 2 exact layout (compiler/axc.py:compile, axiom_adapter/axiom_vm2.c run2):
  `41 58 4d 02` (AXM\x02), rev uv=2, uv(nconst), [uv(len)+utf8 bytes]*, uv(nfail),
  [uv(code)+uv(name_const_idx)]*, uv(nfunc), per func [uv(nparams), uv(nregs), uv(len), code],
  uv(entry_fid). All ints unsigned LEB128 uv; LINT immediate is zigzag (zz). Builtin fail codes:
  Div0=1 Oob=2 Parse=3 Range=4 Empty=5 Bound=6 Deny=7 Io=8 Pending=9 Budget=10; user fails >=16
  (failure.axc uses 16 for !Expected, and the fail table maps 16 -> const "!Expected").
- Instruction encoding = uv(opcode) then operands by axc_registry.OPS spec: r/u/c=uv, i=zz, j=uv(byte
  offset), L=uv(count)+uv(reg/fid)*, P=uv(count)+uv(const)+uv(reg). Key opcodes:
  LINT 1 ri, LTXT 2 rc, LBOOL 3 ru, MOVE 4 rr, ADD 5 rrr, SUB 6, MUL 7, DIV 8, IDIV 9, EQ 12, LT 13,
  JMP 16 j, JF 17 rj, JT 18 rj, SEQ 19 rL (reg list), LEN 20 rr, IDX 21 rrr, CAT 22 rrr,
  PUSH 23 rrr, RANGE 24 rrrr (lo,hi,step), REC 25 rP (const-field list), GET 26 rrc,
  CLOS 27 rfL, CALL 28 rrL, CALLF 29 rfL, RET 30 r, FAIL 31 u, RAISE 32 r, TRYF 33 rrfL,
  ENC 37 rur (REPS Dec=1), OUT 39 r, BUDGET 65 rrrrru (out, thunk, steps, cells, ms, mask;
  bits steps=1 cells=2 ms=4), SETX 67 rrrr (dst, table, idx, val), BXOR 70 rrr, ARGS 90 r.
- Semantics compiler strategy (behavior parity, not byte parity): compile whole program inline in one
  main function, allocating a fresh register per temp (no need for axc.py register reuse). Inline
  lambdas at their call site (semantics only calls f(8), and passes lambdas to builtins), so CLOS/CALL
  need not be emitted at all. `sum(seq)` can be a direct loop; comprehension `[i*i | i <- 1..5]` a
  direct loop building a SEQ with PUSH; `scatter(t0,xs,g,f)` use axc.py b_scatter's exact loop shape
  (lines ~1672-1720) with SETX; `budget(limits, () -> e)` = evaluated limits record + GET steps field
  (or 0) + BUDGET op with a thunk function; `e ? !F -> h | v -> body` = TRYF(out,ok,thunk_fid,[caps]),
  JT ok success, compare out with BUILTIN_FAIL[F], branch handler, else RAISE out. `need false !X`
  = LBOOL r 0; JT r ok; FAIL 16; place ok. `enc(Dec,x)` = ENC r,1,x.
- Android/CI wiring problem still open: the workflow runs on x86-64 and currently has no AXIOM
  toolchain (no axs seed checked in at this base; tools/test/build/axs1 is ARM64-only). Candidate
  approach: build the C host (`make -C axiom_adapter axiom-host AX_TLS=none`) in the workflow and
  run a checked-in format-2 bytecode image of the emitter, plus an AXIOM test checking source/bytecode
  parity; or use bin/linux-aarch64/axs-seed + qemu once W-0056 lands. tools/build_android_assets.py
  is Python, so to satisfy "no python3" it must be replaced (e.g. shell/tool mode) and workflow must
  stop invoking python3.
- AXIOM implementation notes: emitter itself must be compilable by axs1 subset (no failure arms);
  output must use Bytes (`Seq[U8]`) with >File[path] bytes for raw bytes >=128 (Text UTF-8 would
  corrupt varints); program_args() gives argv. tools/gen_registry.axc is a good style reference for
  Text/Seq recursion and joins.

## Continuation session C-1650: verified environment and wiring constraints

- Split 1 is still absent: `W-0475` is blocked and no `tools/axc_emit.axc` exists on base 5aa2989. The emitter must be self-contained for the hello/input/semantics/failure/long subset.
- Current-source host build verified this session: `make -C axiom_adapter axiom-host AX_TLS=none` succeeds and writes `axiom_adapter/axiom-host`.
- Reference format-2 files were generated into /work/scratch/ref (outside the repo) with
  `python3 compiler/axc.py runtime/examples/<name>.axc -o /work/scratch/ref/<name>.axiom`
  (sizes: hello 38, input 40, failure 51, semantics 721, long 104 bytes). Running them on the
  current-source host `./axiom_adapter/axiom-host /work/scratch/ref/<name>.axiom` gives:
  hello -> "Hello from AXIOM." exit 0; semantics -> the 8 expected lines exit 0; failure ->
  `{"status":"failed","issue":"!Expected",...}` exit 1. (input/long not exercised with stdin/timeout here.)
  Exact reference output for the expected semantics lines is now re-confirmed, so the emitter can be
  diffed byte-wise or behavior-wise against /work/scratch/ref when recreated.
- `long.axc` source used by `tools/build_android_assets.py` (verify exact text before final wiring):
  `main = >Out enc(Dec, until(s -> false,s -> s+1,0,1000000000)) ++ "\n"` (70 bytes); `long.axiom` 104 bytes.
- `tools/build_android_assets.py` (49 lines) compiles hello/semantics/input/failure with
  `subprocess.run([sys.executable, "-I", ROOT / "compiler/axc.py", ...])`, writes long.axc, compiles it,
  and writes invalid.axiom as text "nope". `.github/workflows/android-app.yml` has two jobs that both
  run `python3 tools/build_android_assets.py`.
- Wiring constraints: android-app.yml runs on x86_64 ubuntu-24.04; AXIOM `axs1` output is ARM64 ELF,
  so CI either needs qemu-user (network apt install) or a checked-in bootstrap format-2 emitter run by
  a current-source `make -C axiom_adapter axiom-host`. The latter keeps the workflow free of python3 and
  of `compiler/axc.py`; the emitter source remains `tools/axc_emit.axc` compiled locally by axs1.
  Decide the bootstrap file name/location and whether `build_android_assets.py` is kept (with no
  python3/axc.py call) or replaced by the tool plus a shell script before completing.
- Writing bytes in AXIOM: `>File[path] seq_of_N_bytes` works (see `company/exco.axc` `tb`/`>File`
  and `tools/gen_registry.axc`), and `@File[path]` reads Text; `program_args()` returns `Seq[Text]`.
  Avoid failure arms in the emitter if compiling with `axs1` as documented in docs/AI_GUIDE.md, but
  note `tools/check/check.axc` uses them; test with the ready-built `/work/tools/bin/axcheck` and
  `axs1` before assuming.

## Session C-1669 verified findings (host build + VM source + axs1 probes)

All checked in this container on the current base (4f23709 = 8e41e7b worktree):
- `make -C axiom_adapter axiom-host AX_TLS=none` builds `/work/axiom/axiom_adapter/axiom-host`.
- axs1 probes run fine: `printf 'SRC\nOUT\n' | /work/tools/bin/axs1`, then `chmod +x OUT`, `qemu-aarch64 OUT`.
  AXIOM program args are available as `program_args()` (Seq[Text] in axs1 too) and raw bytes can be
  written with `>File[path] [(b) as U8, ...]`; `axcheck` accepts both. So the emitter can be a normal
  axs1-compatible .axc tool taking `src.axc out.axiom` from program_args().
- Format-2 loader (`axiom_vm2.c` ax_load2, `FORMAT.md`): magic "AXM" 0x02, uv(2), const count + (len,utf8
  bytes) per const, fail count + (code>=16, const index), function count + (nparams, nregs, code_len,
  code bytes), entry uv(0). No working-slot count in format 2. The ONE const table serves LTXT, REC/GET
  field names and FAIL names. Jumps are ABSOLUTE byte offsets into the function code (spec 'j'), encoded
  as a uv at the jump operand position; fixed-point offset layout converges (start jlen=1, recompute).
- Exact operand specs (opcode, spec): LINT 1 ri (d, zigzag varint); LTXT 2 rc; LBOOL 3 ru; MOVE 4 rr;
  ADD 5 rrr, SUB 6, MUL 7, DIV 8, IDIV 9, EQ 12, LT 13, JMP 16 j, JF 17 rj, JT 18 rj, SEQ 19 rL,
  LEN 20 rr, IDX 21 rrr, CAT 22 rrr, PUSH 23 rrr, RANGE 24 rrrr (d, lo, hi, step with step>0; LINT 1),
  REC 25 rP (d, npairs, then constidx, reg pairs), GET 26 rrc (d, rec reg, const idx),
  CLOS 27 rfL (d, fid, capture regs), CALL 28 rrL (d, callee reg, arg regs), CALLF 29 rfL (d, fid, args;
  VM requires |L| == target nparams), RET 30 r, FAIL 31 u (user codes from 16),
  TRYF 33 rrfL (d=failure-val reg, ok=bool reg, fid, capture regs; |L| == nparams of lifted thunk;
  on X_FAIL d=vm->failure integer code and ok=false), ENC 37 rur (REPS Dec=1,Hex2=2,Utf8=3,BoolText=4),
  OUT 39 r, INLINE 51 r (@In.line; 52 = @In.secret), BUDGET 65 rrrrru (d, fn reg holding a K_FN closure,
  sr, cr, mr, mask: bit 1=steps, 2=cells, 4=ms), SETX 67 rrrr (table, table, idx, val), BXOR 70 rrr.
- Budget: BUDGET calls `call_fn` on a closure; when the thunk exceeds the mask limit the BUDGET
  instruction itself fails (X_FAIL with F_BUDGET unless an inner budget owns it), so an enclosing TRYF
  catches `!Budget`. `budget({steps:1}, () -> sum(1..10))` therefore yields "budget".
- Compiled shapes (from compiler/axc.py): `sum(xs)` is the prelude fold(0, xs, (s,x)->s+x) (can inline);
  `until(cond, step, init, limit)` is a loop calling the two lambdas (inlined in emitted code is fine);
  `xor` is BXOR; `enc(Dec, e)` is ENC rep 1; `scatter(t0, xs, g, f)` is the nested loop: out=MOVE t0,
  i=0..LEN(xs): x=IDX(xs,i), ks=CALL(g,[out,x]), j=0..LEN(ks): k=IDX(ks,j), old=IDX(out,k),
  v=CALL(f,[old,x]), SETX(out,out,k,v); LINT ks=0 between steps. Comprehension [e | x <- xs] is a
  push-into-list loop (`[]` then PUSH); range `a..b` is RANGE with step 1.
- AXIOM surface facts for writing the emitter: record type decls (`Str = {p:N, out:Seq[N]}`), lists of
  records, comprehensions with multiple generators/filters, `grow`, `until`, `fold`, ternary
  `c ? true -> a | false -> b`, `c ? 1 -> ... | _ -> ...`, `need ... !Name`, enc/dec(Utf8/Dec, ...),
  and `slice`. Recursive record types are not used in existing tools; use a FLAT AST: one list of
  `Node = {k:N, s:Text, n:N, xs:Seq[N], ts:Seq[Text]}` with child indices instead of nested nodes, and
  `St = {k:N, s:Text, e:N}` for body statements (assign/need/expr).


## Recovery review W-0610 (2026-12-23): defer

Base re-verified in the review session on 538a1f7 with the rebuilt host
(`make -C axiom_adapter axiom-host AX_TLS=none`): the axc.py reference images are hello 38, input 40,
semantics 721, failure 51 and long 104 bytes; semantics prints the 8 expected lines and exits 0,
failure prints `{"status":"failed","issue":"!Expected","instruction":0,"function":0,"at":7}` and exits 1,
hello prints `Hello from AXIOM.`. So no new orientation is needed; the next session should go straight
to code.

Why W-0477 is deferred rather than retried now: the 8 recorded contributions C-1608..C-1877 (13:44Z-15:45Z,
6 DeepSeek + 2 GLM, 35 cents) left this docs file as the only retained change (sha256 48ee03e7..., zero
source lines), including the two GLM sessions that ran after W-0571 mandated code-first checkpoints.
W-0477's intent starts "Extend the AXIOM-native emitter from split 1", and split 1 (W-0475, hello/input
emitter) now has a submission C-1876 under independent verification in W-0615 (created 15:56Z); it is not
in base 538a1f7 (`git ls-files` has no emitter .axc and no axs seed). Defer until W-0475 is verified and
merged, then retry W-0477 as an extension of that emitter.

When W-0477 is retried, keep the sessions code-first and tiny: add failure.axc first (a 2-statement
program: FAIL 31 + LTXT/OUT), then the semantics constructs in source order (big-int LINT via decimal
bytes to zigzag, DIV, comprehension/RANGE, REC/GET, CLOS/CALL or inlined lambdas, BXOR, scatter with two
SETX loops, TRYF/RAISE for `1//0`, BUDGET mask steps=1 with thunk). For the CI wiring on this base (no
seed; tools/test/build.sh still calls `python3 compiler/axc.py`), either check in a format-2 bootstrap
image of the emitter and run it on axiom_adapter/axiom-host built by `make`, or wait for W-0056's
bin/linux-aarch64/axs-seed to reach the base.
