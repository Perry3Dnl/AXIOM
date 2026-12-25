# AAM spatial mathematics — first native increment

This shared AXIOM module is a bounded native realization for the current direct scalar profile, not a restriction on mathematical values. Coordinates use an explicit local integer grid; 128 units is the search radius, not an implicit particle diameter. The 8192-particle limit is the selected scratch layout for the first fixture (the 16384 target needs a revised layout). No automatic compiler representation selection is claimed.

- sp_build(n): build exact linked spatial index; caller supplies valid points via sp_put. Rebuild after movement before querying. Unsuccessful input checks return 0 and do not mutate the index.
- sp_query(i,0): exact count of strict-radius neighbours, excluding self. No square root or false negatives. sp_query(i,1) additionally selects one nearest per signed directional sector (27 including coincident points), tie by stable ID. sp_winner returns -1 for empty sectors. This is a geometric selection only; a reciprocal physical graph and adaptive density refinement are not implemented.
- sp_move/sp_residual: explicit denominator 32 with signed residual preservation. Caller carries residual between steps; position quantization is not silently imposed.
- sp_cache_valid: sufficient validity predicate for buffered-radius lists using conservative L1 motion bounds; the lists and localized invalidation are not implemented yet.

Spatial index is shared across applications. Scratch is sequential and reusable; no allocation per query. Search is exact relative to represented coordinates, not arbitrary real positions. The sector approximation must be explicitly opted into by the physics model. Never equate 26 directional winners to all physical contacts.

Verification: tests/spatial_test.axc (EXONOMS, run by axiom-test as a native ARM64 executable) checks the kernels against an independent exhaustive distance and sector reference, including boundary, tie, coincident, random dense/sparse and 8192-ID scenes. tests/pressure2d_test.axc and tests/harddisk2d_test.axc do the same for the contact, pressure and hard-disk kernels. No physical device FPS claim. No 3D demo APK yet; next integrate reciprocal contact graph, physical error measurements and actual depth-aware rendering.
