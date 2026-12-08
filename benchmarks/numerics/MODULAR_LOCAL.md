# Local modular arithmetic experiment

Candidate c9621ce854a270070689a1f9436b1f249f6b1d17; comparator a8f00f4e3f814fac9e4b2b75e106f5f24a92c789.
Extracted numerical functions reconstructed locally from repository source and existing square-root workspace experiment, not full translation unit or full VM. GCC 14.2.0, -O3, strict warnings. Both variants passed 3386 Python pow oracle cases, including signs, zero exponents, boundary moduli and randomized inputs; checked canonical output and immutable inputs.

Seven alternating-order timing trials pinned to one CPU, Python ctypes call including allocation/free overhead, median ns/call. One deterministic double-width random base per modulus, modulus 2^bits-59, exponent 2^127+1234567. Repetitions 1000 below 128 bits, otherwise 200.

| Modulus bits | Previous ns | Candidate ns | Speedup |
|---:|---:|---:|---:|
|16|5440|2901|1.875|
|32|6063|2848|2.129|
|64|14799|14807|0.999|
|128|23147|22364|1.035|
|256|47519|45292|1.049|
|512|138284|133622|1.035|

Keep specialized one-limb path. Larger improvements modest; no claim beyond measured inputs. Allocation counts not instrumented. Full runtime, sanitizer testing of new modular path and target parity pending. No CI dispatch. Direct local clone unavailable (DNS restriction).
