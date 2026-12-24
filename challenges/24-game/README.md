# Independent 24-game witness verification

`verify.axc` replaces the Python AST/Fraction evaluator. It evaluates only the solver's
emitted grammar (four single-digit leaves, fully parenthesized binary expressions).
A stack parser checks structure, exact signed integer numerator/denominator arithmetic
checks the value, and digit multiplicities are checked independently of the solver.
Malformed input, division by zero, incorrect values, incorrect digit multisets and an
incorrect unsolvable marker are rejected. The output must contain exactly three lines.

Build with the shared checker and axs, then execute as a Linux ARM64 program:

```sh
sh tools/test/build.sh
sh core/native/self/compile-checked.sh "$PWD/tools/test/build/axs1" challenges/24-game/verify.axc /tmp/game-verify
chmod +x /tmp/game-verify
sh challenges/24-game/test-verifier.sh /tmp/game-verify
/tmp/game-verify /path/to/solver-output.txt
```

Since 12-24 the solver itself is native too: axs compiles its exact rationals (`a / b`), and the
workflow runs it as an ARM64 executable. Neither the solver nor the verifier needs Python or the C engine.
