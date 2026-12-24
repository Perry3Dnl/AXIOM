# axs seed

`axs` here is an ARM64 Linux executable of the EXONOMS compiler `core/native/self/axs.axc`, built by
itself. It lets every build start from EXONOMS alone: `build.sh OUTPUT` compiles the current
`axs.axc` with the seed, compiles it again with the result, and requires the fixed point (two
successive builds byte-identical). No Python and no C engine take part.

The seed only has to compile the current `axs.axc` correctly; it need not be current itself. Update
it when `axs.axc` starts using something the seed cannot compile: copy a fixed-point build
(`sh build.sh /tmp/axs && cp /tmp/axs axs`) made with the previous seed, and record it below.

| Date | SHA-256 | Made from |
|---|---|---|
| 2026-12-24 | `6f5ee9f45654f9be2312e4e1e895ee60b91c519ccca09eb6967cd20913252b7e` | axs.axc at main 2c39e72: the engine bootstrap (axc.py, then the C engine) gave axs1; axs1 compiled axs.axc to the same bytes (fixed point), and axs2 compiled it to the same bytes again |
