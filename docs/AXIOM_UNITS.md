# axiom.units: exact quantities foundation (O-0009 / W-0373)

Module: `compiler/modules/axiom/units.axc`
Current module pin: `units => axiom.units#fd6683dbaea8503f` (regenerate with
`tools/test/build/axcheck --interface --path=compiler/modules axiom.units`).

## Representation and exactness contract

* `Dimension` is the canonical 8-component integer exponent record
  `{length, mass, time, current, temperature, amount, luminous, angle}`.
  Multiplication adds exponents, division subtracts them, and `dim_same`
  compares all eight components. There is no hashing, tolerance or float.
* A `Unit` stores its symbol, canonical `Dimension`, exact rational scale and
  offset as integer `num`/`den` fields (no Q values), and an `absolute` flag.
  The defining relation is `SI_value = value * scale + offset`, with all
  arithmetic in exact reduced integers (`den > 0`, `gcd(|num|, den) = 1`).
* Conversion between two linear units computes the scale ratio and offset
  difference over one common denominator and normalizes once, so no
  intermediate `Rational` allocation or repeated gcd is needed.
* Absolute and delta temperatures are separate units. Only absolute units may
  carry a non-zero offset. Converting an absolute temperature to a delta
  temperature (or the reverse) is rejected as `!UnsupportedAffine`; converting
  absolute to absolute is affine, delta to delta is linear.

## Failure contract

All fallible entry points declare their failure set explicitly:

* `!InvalidInput`: unknown symbol, malformed unit (zero denominator, non-positive
  scale denominator, offset on a non-temperature unit, offset on a delta unit),
  or an invalid rational denominator.
* `!AmbiguousUnit`: more than one catalog entry matches a symbol.
* `!IncompatibleDimension`: the two units differ in any canonical dimension
  component.
* `!UnsupportedAffine`: linear/absolute temperature conversion that would
  discard or invent a reference-point offset.
* `!Div0`: integer division guard (declared alongside the semantic failures on
  conversion).

## Catalog schema and extension

A catalog is a `Seq[Unit]`. Built-in SI units, prefixed units, common
time/speed/pressure/energy units and the absolute `degC`/`degF` plus delta
`ddegC`/`ddegF`/`dK` temperature units are defined in `units.axc`. New units
are added without changing the core with
`add_unit(catalog, unit(symbol, dimension, scale_num, scale_den,
offset_num, offset_den, absolute))`, and looked up with `lookup(catalog,
symbol)`, which resolves by exact symbol and rejects duplicates.

## APIs

`catalog`, `lookup`, `valid_unit`, `add_unit`, `unit`, `convert` (rational
value between two units), `quantity`/`convert_quantity` (rational value paired
with its unit), dimension constructors and helpers (`dim`, `dimensionless`,
`length_dim`, `mass_dim`, `time_dim`, `velocity_dim`, `acceleration_dim`,
`force_dim`, `pressure_dim`, `energy_dim`, `power_dim`, `dim_mul`, `dim_div`,
`dim_same`).

## Reusable native consumer: axiom.units_physics

Module: `compiler/modules/axiom/units_physics.axc`
Current module pin: `units_physics => axiom.units_physics#cbf061e4f55779a4`
(uses `axiom.units#fd6683dbaea8503f`; regenerate with
`tools/test/build/axcheck --interface --path=compiler/modules axiom.units_physics`).

`axiom.units_physics` is the verified minimal native consumer of `axiom.units`.
It defines the derived SI units directly as `Unit` values (`joule()`, `watt()`,
`kelvin()`, `delta_kelvin()`) so no call allocates or scans the catalog, and
exports:

* `multiply(a, b)` / `divide(a, b)`: exact rational magnitude with additive and
  subtractive `Dimension` algebra. Both operands must be linear; absolute
  temperature operands are rejected with `!UnsupportedAffine`, and a zero
  divisor is `!InvalidInput`.
* `velocity(distance, time)`, `acceleration(v, time)`, `power(energy, time)`:
  dimension-checked division (`!IncompatibleDimension` on wrong operands).
  `power` normalizes the quotient to SI watts.
* `kinetic_energy(mass, speed)`: `m * v^2 / 2` over one common denominator with
  a single final `quantity` normalization, returning joules. Absolute units
  exist only for the temperature dimension, so checked mass/velocity quantities
  can never be affine; wrong dimensions fail `!IncompatibleDimension`.
* `temperature_difference(a, b)`: converts two absolute temperatures to kelvin
  exactly and returns their exact difference as a delta-kelvin quantity.
  Delta-temperature and non-temperature operands fail `!UnsupportedAffine` or
  `!IncompatibleDimension`.

All exports consume and return `axiom.units` types, so applications combine
these helpers with `convert_quantity`, `lookup` and custom catalogs.

## Verification and gaps (this stage)

`compiler/tests/axiom/units_test.axc` checks 60 independent SI oracle values
(including 36 km/h = 10 m/s, 1 in = 127/5000 m, absolute/delta temperatures,
round trips, negative values, custom catalog entries, and dimension
algebra). `units_{invalid_input,ambiguous_unit,incompatible_dimension,
unsupported_affine}_test.axc` are separate `#exit 1` fixtures for the four
semantic failure classes.

`compiler/tests/axiom/units_physics_test.axc` (50 checks, pinned to
`axiom.units_physics#cbf061e4f55779a4`) verifies the consumer against
hand-derived SI oracle values: 36 km / 1 h = 10 m/s, 1 g at 36 km/h = 1/20 J,
1500 kg at 108 km/h = 675 kJ, 2 kg at 10 m/s = 100 J, 10 m/s / 2 s = 5 m/s^2,
100 J / 2 s = 50 W, 100 degC - 0 degC = 100 dK, 32 degF - 0 degC = 0 dK,
300 K - 0 degC = 537/20 dK, re-conversion of delta results to ddegC/ddegF/dK,
negative differences, and a `2 km * 3 cm / 3 cm = 2 km` multiply/divide round
trip. Three `#exit 1` fixtures cover a wrong-dimension `kinetic_energy`
(`units_physics_ke_dimension_test.axc`), a delta-kelvin operand to
`temperature_difference` (`units_physics_temperature_delta_input_test.axc`),
and an absolute temperature operand to `multiply`
(`units_physics_affine_multiply_test.axc`).

## Measured native performance run

Measured 2026-12-23 in the worker image: each benchmark `.axc` was compiled with
`printf '<file>.axc\n<bin>\n' | /work/tools/bin/axs1`, marked executable, and
run as `/usr/bin/qemu-aarch64 ./<bin>` (ARM64 user-mode emulation on x86_64).
Times are wall clock over 5 runs, minimum and median; N = 20000 loop iterations
using `until` over `{i, acc}` records.

| loop body per iteration | checksum | min | median | net per call |
| --- | --- | --- | --- | --- |
| startup only (`>Out "ok\n"`) | `ok` | 5.77 ms | 6.18 ms | - |
| `acc + ((i * 36 * 1000) // 3600)` | 1999900000 | 12.00 ms | 15.52 ms | 0.31 us |
| `u.convert_quantity(36 km/h, m/s).num` | 200000 | 79.46 ms | 95.95 ms | 3.68 us |
| `p.kinetic_energy(1 g, 36 km/h).den as I` | 400000 | 126.59 ms | 141.15 ms | 6.04 us |
| `p.temperature_difference(100 degC, 0 degC).num` | 2000000 | 472.42 ms | 484.98 ms | 23.33 us |

Net per call subtracts the startup-only minimum and divides by 20000. The
checksums match the independent oracle values (10 m/s, 1/20 J, 100 dK) on every
iteration. The linear conversion path executes one `linear_convert` (one
normalization/gcd) with no catalog lookup; the physics helpers construct their
derived SI `Unit` values directly and `kinetic_energy` normalizes once at the
end rather than through intermediate `Rational` values. The affine
`temperature_difference` path is the slowest because it performs two exact
absolute-to-kelvin conversions (common-denominator integer arithmetic plus one
gcd each); it remains allocation-free apart from the returned records. These
are emulated ARM64 timings for relative comparison, not native hardware rates.

Remaining scope for O-0009 (split into later items): full UnitTools catalog
ingestion and parity measurement, compound-unit expressions, parsing and
formatting, custom-unit definitions from text, arbitrary-scale numeric
provider integration, and wiring `axiom.units_physics` into the calculator and
the physics/game engine. Precision is exact for every supported rational input;
no fixed-width or Q approximation is used in this foundation.
