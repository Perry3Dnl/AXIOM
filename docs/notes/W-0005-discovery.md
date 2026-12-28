# W-0005 discovery report: source-backed inventory of implemented mathematics

Scope: every method below was read from this working copy with grep/sed
(exact file:line given). Nothing is listed that is not literally present in the
cited file. Line numbers are those of this commit.

Two sides are compared, because the item asks for the implemented methods *and*
their current shared EAM equivalents:

* **game engine**: compiler/modules/axiom/game/* (the engine library), the game
  games/procrastinate (+ games/modules/procrastinate/*) and the physics
  prototypes core/physics/{water,dddb}.
* **shared EAM core**: compiler/modules/axiom/*.axc and core/exact/*.

## 1. What the shared EAM core already has (the equivalence baseline)

Verified with `grep -n '^export' compiler/modules/axiom/<name>.axc`.

| module | exported contracts (line) |
|---|---|
| transforms.axc | walsh_hadamard(xs:Seq[I]) : Seq[I] !Range !Oob (20), inverse_walsh_hadamard (24), subset_zeta (30), subset_mobius (33), xor_convolution(xs,ys) (36), or_convolution(xs,ys) (42) |
| convolution.axc | ntt_convolution (59), crt_signed_pair(a:I,b:I) : I (65), karatsuba_convolution (120), integer_convolution (130) |
| polynomial.axc | polynomial_sum(cs:Seq[I],start:I,count:N) : I !Range !Oob (19) Horner over a shifted range; polynomial_moments(xs,origin,degree) : Seq[I] (27) sums of (x-origin)^k; update_moments(ms,x,delta) (36) binomial update of a moment vector; polynomial_matrix_vector(cs,xs,row_origin,column_origin,rows) : Seq[I] (42) |
| recurrence.axc | affine_advance(a:I,b:I,x:I,n:N) : I !Bound (3) closed form of x -> a*x+b; linear_nth(cs,initial,n) : I !Range !Oob !Bound (27) |
| constraints.axc | constraint_gram_apply(cs,ws,ls) : Seq[I] (43), constraint_multipliers(cs,ws,rhs) : Seq[I] !Div0 (51), constraint_project(cs,ws,vs,target) : Seq[I] (62) integer least-squares projection onto a linear constraint set |
| combinatorics.axc | binomial(n:N,k:N):N (7), binomial_row (15), multinomial (19), catalan (26), stirling_second (32), bell (43), derangements (47), binomial_mod_prime(n,k,p) : N !Range !Bound (56) |
| finite_field.axc | field_prime(p:N):B (42), field_add/sub/neg/mul (51-63), field_inverse (69), field_divide (79), field_power (84), field_sqrt(a:I,p:N) : Seq[N] (91) |
| residue.axc, residue_radix.axc | residue-system encode/decode/add/sub/mul (5-42); mixed_radix (16), centered_radix (30), radix_mod (39) |
| number_theory.axc | prime_count(n:N) : N !Range !Oob (11); line 13 calls the language builtin isqrt(n) |
| real_roots.axc | real_root_count(cs:Seq[I]) : N (121), root_count_between(cs,a,b,d) (127), isolate_real_roots(ps,bits) (152) |
| stats.axc | Summary (5), parse_numbers(t:Text) : Seq[I] !Parse (11), summarize(xs) : Summary !Empty (12), mean_of(xs) : Q !Empty (16) |
| structured.axc | separable_apply (3), kronecker_apply (10), matrix_product (31), separable_product (40) |
| sparse.axc | rounded_product_quotient(a,b,d) : I (17), sparse_graph_apply (62), sparse_graph_solve(...) (77) |
| toeplitz.axc | toeplitz_apply (12), hankel_apply (22), circulant_apply (30), lower_toeplitz_compose (39) |
| text.axc | words(t:Text) : Seq[Text] (3), repeat (4), pad_left (5), lines (6) - string helpers only, no metrics |
| core/exact/root2.axc (+ core/exact/README.md) | exact numbers a + b*sqrt2 and points turned in 45-degree steps, no rounding |

**Gap that the game engine fills (no shared equivalent at all today):**
fixed-point trigonometry and binary angles; any 2D/3D vector, box or ray geometry;
perspective projection, clipping, scanline fill, z-buffer; bitmap font metrics and
glyph rasterization; sample synthesis; integer PRNG/hash; a particle density
solver. A grep of compiler/modules/axiom/*.axc for sin, cos, clamp, aabb or
raster returns nothing, so none of these is duplicated in the shared core.

## 2. Game-engine library compiler/modules/axiom/game/

### 2.1 math.axc (42 lines) - fixed point, binary angles

| location | signature | mathematical contract | shared equivalent |
|---|---|---|---|
| 4 | one() : I = 16384 | fixed-point unity ONE = 16384, the scale of sin and cos (comment 2); lengths in the engine are millimetres (comment 3) | none |
| 5 | turn() : I = 4096 | one full turn in steps (binary angle) | none |
| 6-8 | imin, imax, iabs | min, max, absolute value over the sign root | none in a module |
| 9 | clamp(v:I, lo:I, hi:I) : I | interval clamp | none |
| 12-18 | sin(a:I) : I | round(16384*sin(2*pi*a/4096)) by Bhaskara I's rational form: h = (a%4096)%2048, p = h*(2048-h), s = 16384*16*p/(20971520-4*p) (comment 10-11: exact to about 0.2%); odd symmetry, w<2048 ? s : -s (18); division by zero guarded at 17 | none (closest exact alternative: core/exact/root2.axc 45-degree turns) |
| 19 | cos(a:I) : I = sin(a + 1024) | quarter-turn shift identity | none |
| 21-27 | sqrt_floor(n:I) : I | floor square root digit by digit over 30 bits, input clamped to 0..2^60-1 (22); bit-by-bit build from bit 29 down, keeping c = r + b when c*c <= m (23-26) | builtin isqrt(n:N), already used at number_theory.axc:13 and core/physics/water/solver.axc:95 - the only real duplication found |
| 29-36 | angle_of(x:I, z:I) : I | binary angle of the direction (x,z), 0 along +z and 1024 along +x, by 11 halving steps (fold 0..10, step 1024 down to 1) on the sign of cos(a)*x - sin(a)*z >= 0 (33-34); result r.lo % 4096 | none |
| 38 | mix(x:I) : I | one Lehmer/Park-Miller step (x%2147483647+1)*48271 mod 2147483647, output 0..2147483646 (comment 37) | none |
| 39-40 | hash2(a,b), hash3(a,b,c) | mix(mix(a + 7919) + b), mix(hash2(a, b) + c * 131) | none |
| 42 | ramp(v:I, lo:I, hi:I) : I | linear ramp rescaled to 0..256, endpoints clamped, hi<=lo guarded | none |

### 2.2 render.axc (1366 lines, 11 exports) - boxes, rasterization, shadow map

Public exports at lines 153, 159, 161, 162, 174, 294, 295, 503, 605, 1098, 1235:
touch(a:Box,b:Box):B !Oob !Div0 (153), bounds(b:Box):Seq[I] !Oob = box_aabb(b) (159),
lowest(b:Box):I !Oob !Div0 (161, lowest point of the surface),
holds_point(p:Seq[I],b:Box):B !Oob !Div0 (162), surface(b:Box):Seq[Seq[I]] !Oob !Div0
(174, the box's faces as polygons), table_words():I = 21512 (294),
make_tables(tb:I):I !Range >AppState (295), render(w,h,sc,fk,ty,th,tb,cam,boxes,...)
(503, one whole frame), gpu_scene(w,h,tb,sa,cam,boxes,mats,...) (605),
snow_caps(boxes,mats,dp,mt,roof,...) (1098), pixel(x,y,u,v,z,fw):I !Range !Div0 @AppState (1235).

Box model (comment 4-5): a box is a centre, half sizes, a turn about the vertical
axis and a material, in millimetres; a box may be round instead.

Private methods with their contracts:

| location | method | contract |
|---|---|---|
| 217-220 | project(p, w, h, ff) | perspective projection in fixed point: iz = 67108864 // z (2^26/z), sx = 2*w + p.x*ff//z, sy = 2*h - p.y*ff//z, attributes premultiplied uz = u*iz, vz = v*iz (screen-linear in 1/z); z=0 guarded at 218 |
| 221 | area2(a,b,c) | twice the signed screen area (b.sx-a.sx)*(c.sy-a.sy) - (c.sx-a.sx)*(b.sy-a.sy): orientation/backface test in quarter pixels |
| 222-227 | plane_of(a, b, c, va, vb, vc, d0, sg) (224) | exact integer screen-linear attribute numerators (comment 222-223): value * D = C + P*X + Q*Y; returns {c, p, q} with sg = -1 flipping a clockwise triangle (sg from area2 at 232) |
| 254 | spans(ps, w, ty, th) | per-scanline {y, x0, x1} x-extents of a convex screen polygon at pixel centres, rows ty..ty+th-1 |
| 267 | raster(sp, sf, id, w, zb) | z-buffer fill of the spans: a candidate word is (C + P*X + Q*Y) // sf.d * 4096 + face id and replaces the stored word only when larger (nearest), the depth values being iz = 2^26/z from project (so high bits = inverse depth, low 12 bits = face id, ids <= gpu_faces() = 1400); kinds 2, 6 and >= 7 write only every 2nd, 4th and 5th pixel (ghost, pane, bare 276) |
| 185-216 | view and clipping | vcam 187 (cos/sin of yaw and pitch), view 188 rotates a world point into view space; near() = 40 (192); clipall 213 clips a convex polygon against 5 planes (near z >= 40 plus a guard band 64 subpixels left, right, top, bottom, plane 195) by Sutherland-Hodgman steps clip1 202 / cut1 205 with lerpv 197 |
| 673-820 | shadow map | orthographic map from the sun onto a plane across its rays (axes e1, e2), keyed on the boxes and the sun so nothing is baked (673-679): sun_map 680, map_frame 686, map_draw 704, map_update 724, map_box 753, move_stamp 784 |
| 821 | map_hit(lx, ly, lz, vx, vy, vz, b) | exact ray-box exit toward the sun: t in mm where l + t v (v in 1024ths) leaves b, or -536870912 on a miss; shape 0 uses the slab bounds slab_lo/slab_hi (823-825), other shapes stretch the oval section to a circle (830-831), take the slab-clamped point nearest the axis tc = clamp(-(lb*vb+lz*vz)*1024//dd, s0, s1) (832-835), taper rr = r - r*clamp(shape//16,0,64)//64 * clamp(qa+ha,0,2*ha)//(2*ha+1) (836), and report min(s1, tc + rr) when qb*qb + qc*qc <= rr*rr (837) |
| 839, 844, 846 | slab, slab_lo, slab_hi | slab method ray-box intersection: per-axis t range where l + t v lies within -h..h (t in mm, v in 1024ths), max of entries and min of exits; v == 0 returns [-536870912, 536870912] when abs(l) <= h else the empty range [1, 0]; slab 839-842 returns [imin(t1, t2), imax(t1, t2)] and slab_lo/slab_hi (844, 846) are its ends without making a list (comment 843) |
| 1098 | snow_caps(boxes, mats, dp, mt, roof) : Seq[Box] !Oob !Range (export) | comment 1091-1097: snow settles on up-facing box parts (flat top, standing round top disc narrowed by taper, lying round crown), a layer dp mm thick of material mt; holds_snow 1101-1104 keeps only kinds 0, 4, 5 with tilt(b) == 0, not under roof [x0, x1, z0, z1, y], half sizes <= 5000 (a box over 10 m) and taper shape(b)//16 < 64 (a cone holds none) |
| 1235 | pixel(...) | shading of one pixel from the material tables |

Shared equivalent: none - the shared core has no vector, box, ray or
rasterization type. Candidates: fixed-point Vec3/Box + slab intersection,
project, area2.

### 2.3 text.axc (bitmap font)

| location | method | contract |
|---|---|---|
| 3, 5-91 | glyph(c:I) : I (private, no export keyword) | 5x7 font, bit r*5+c is row r column c, ASCII 32..126 by match on the code point; unknown code gives 0 (line 91) |
| 93 | width(t:Text, scale:I) : I = len(enc(Utf8,t)) * 6 * scale | text width: 6 pixels per UTF-8 byte (5 drawn + 1 gap) times scale |
| 96 | draw(t:Text,x:I,y:I,scale:I,colour:I,seed:I,fw:I,fh:I) : I !Range >Frame | draws glyph pixels into the frame; the baseline wanders by a seeded offset per text (comment 3-4), returns the width and skips pixels outside the frame (comment 94-95) |

Shared equivalent: compiler/modules/axiom/text.axc has only text splitting
(words 3, repeat 4, pad_left 5, lines 6); no font metrics.

### 2.4 audio.axc (34 lines)

| location | method | contract |
|---|---|---|
| 9 | rate() : I = 24000 | sample rate |
| 10-34 | ambience(n:I, at:I, mem:I, wind:I, fire:I, rain:I) : I !Range @AppState >AppState | writes n samples (-32767..32767) to app-buffer words at..at+n-1; 8 words of state from mem keep phase and noise continuous between calls (comment 5-6); levels 0..256; wind = low rumble + whoosh with slow gusts, fire = random crackles over a soft roar, rain = bright hiss with drops (comment 7-8) |

Shared equivalent: none (no signal or noise primitives in the shared core).

## 3. games/procrastinate - mathematics written in the game

| location | method | contract |
|---|---|---|
| games/procrastinate/procrastinate.axc:140 | pow2(k:I) : I | 2^k by fold; used at 141 as the bit test st(60)//pow2(k) % 2 == 1, an integer bitset of felled trees |
| 295-308 | solar position | sun_hours 295 (per season: rise, set, height), clock 296 (420 + st(1)), sun_now 299: f = (cm - hs[0])*2048 // (hs[1] - hs[0]) (302), el = sin(clamp(f, 0, 2048))*hs[2]//16384, az = 1024 + clamp(f,0,2048), ce = cos(el); x = sin(az)*ce//16384//16, y = sin(el)//16, z = cos(az)*ce//16384//16 (307); dawn = clamp((cm - hs[0] + 40)*1024//80, 0, 1024), dusk = clamp((hs[1] + 40 - cm)*1024//80, 0, 1024) (306); daylight = dawn*dusk//1024 (308) |
| 309-315 | lighting() | returns {ambient, sx, sy, sz, sun, px, py, pz, pw, snow, leaves, leaves_in}: ambient = 140 + (w.ambient + 280 - 140)*sn.day//1024; sun = w.sun * clamp(y*3,0,1024)//1024, times 3//4 in winter, 0 when the sun is down; snow depth - 30 in winter; leaf tint in autumn; light position from cabin.stove_light (309-315) |
| 321, 324 | sky(), sky_mix(a,b,t) = a + (b-a)*t//1024 | packed 0xRRGGBB colours interpolated in fixed point by a 0..1024 factor |
| 378-380 | smooth(p), mix(a,b,p), hop(h,p) | cubic ease in and out p*p//1024*(3072-2*p)//1024 on 0..1024; linear interpolation /1024; parabolic bounce 4*h*p//1024*(1024-p)//1024 |
| 407 | aim_fall(k:I) | the tree fall way + 8 * rest angle: keeps its intended way t.fall when rest_angle >= 900, else the way 0..3 with the greatest rest angle (407-412) |
| 429 | rest_angle(k, dir, cand) | the first lean angle (4096ths of a turn) at which the tree touches the ground (lowest < -30) or an obstacle not already touched while standing (431): scan 0..23 in 64-unit steps for the first blocked angle, then refine downward by 32, 16, 8, 4 so it never floats (comment 425-428, steps 433-434); rigid transforms come from leant_raw 390, leant 385, squash 386 |
| 693 | disc(cx, cy, r, col) | filled circle: for each row dy, ox = m.sqrt_floor(r*r - dy*dy), then fill cx-ox..cx+ox |
| games/modules/procrastinate/days.axc:2-5 | calendar | a year is 16 days, 4 per season (spring, summer, fall, winter); each season has a deck of four weather cards dealt in a seed-decided order, so every year is balanced but different (season 6, winter 7, perm4 9, card 15, book_place 19) |
| games/modules/procrastinate/cabin.axc:196, 202, 212, 231 | leaf_dx, size, look, shrink | leaf_dx 196: 8-direction dx table (0, 707, 1000, 707, 0, -707, -1000, -707); size 202: absolute value; look 212: deterministic per-tree variation 0..999; shrink 231: tier scale table (1024, 740, 540, 390, 285, 205) |

Cross-reference: procrastinate.axc:83 fits(mins) = st(1) + mins <= 960 (the day
is 960 minutes); procrastinate.axc:1-7 pins the module hashes it uses
(axiom.game.render, axiom.game.text, axiom.game.audio, axiom.game.math,
procrastinate.cabin, .days, .words).

## 4. Physics prototypes

### 4.1 core/physics/water/solver.axc (353 lines) - integer density-constraint water

Header 1-5: 2D, rest spacing 4096, kernel radius h = 8192 (two spacings), y up,
gravity pulls -y; phases 0 air, 1 water, 2 wood (one rigid body), 3 wall.

| location | method | contract |
|---|---|---|
| 21-24 | wsH, wsG, wsShift, wsCells | constants and the grid cell size (wsCells = 96, a 96x96 grid) |
| 31, 33 | wsW0() = 2097152, wsD0() = 3356664 | kernel peak W(0) = 2^21 (comment 30) and rest density of the full square lattice, both fixed point; under-relaxation wsOmN/wsOmD = 1/2 and warm start wsWarmN/wsWarmD = 1/2 (26-29) |
| 36-45 | wsMassG, wsFluid, wsAbs, wsDiv, wsClamp | per-phase mass (air 1225, water 1025000, wood sc.mw, wall 0), fluid test ph <= 1, absolute value, wsDiv (rounded integer division, half away from zero), clamp |
| 49, 52, 56 | wsAt, wsWalls, wsBlock | lattice position 4096*c + 2048, wall ring of a cols x rows scene, rectangular phase block |
| 61-65 | wsPsi(ps, i) | rest-volume compensation from the wall (phase 3) neighbours' kernel sum: wsDiv(64 * wsD0(), sum W over wall neighbours) for a wall packet, 64 otherwise |
| 70 | wsJit(ph, i, k) | deterministic off-lattice start for ph < 2, 0 otherwise (comment 68-69), offset at most 1/16 spacing |
| 95 | wsR(dx, dy) = isqrt(dx*dx + dy*dy) | exact distance using the builtin isqrt |
| 96-98 | wsKer(dx, dy) | kernel W(r) = shr((h - r)^3, 18), zero for r >= h, support radius h = wsH() = 8192 (comment 30) |
| 103-113 | wsPair(px, py, i, j) | one neighbour of i: {j, w: W(r), gx, gy: grad_i W(x_i - x_j)}, magnitude 3(h-r)^2/2^12 per 1/64 spacing (comment 100-102), truncated so G_ji = -G_ij exactly; coincident packets are separated along x by index |
| 115 | wsCell(x, y) | uniform-grid cell index on the 96x96 grid |
| 118 | wsTrunc(a, d) | truncating integer division toward zero (the solver's truncation rule) |
| 124-140 | wsNb(sc, mob, px, py) | neighbour lists within one kernel radius: cell keys 126, scatter count 127, prefix start 128, sort by cell 129, then 130-135 scan the 9 surrounding cells keeping pairs with abs(dx), abs(dy) < 8192 |
| 147-153 | wsInertia(sc, i, pr) | added mass from neighbours that are fluid of another phase: mg + wsDiv(sc.ca * sum(m_j W), 2 * max(sum W, wsD0() - wsW0())) (comment 141-146); walls 0 |
| 167-178 | wsLam(sc, mob, wv, i, pr) | Newton step: c = wsW0() + sum trunc(psi_j w, 64) - wsD0(); den = wv_i*(sx^2 + sy^2) + sum_j wv_j*(gx^2 + gy^2) with sx = sum trunc(psi_j gx, 64), sy likewise; l = wsTrunc(c * 2^36, den + 1) (wsShift = 36); returns the dominant packet (one holding >= half of den, else n) for wsShare |
| 183-186 | wsShare(sc, ls) | shared mobility: scatter-counts constraints by dominant packet and divides each lambda by its count, so constraints pushing one light packet do not overshoot |
| 191-198 | wsMove(sc, mob, wv, lam, j, pr) | position change of packet j: x = -wsDiv(wv_j * sum(trunc(lam_j psi_j, 64) gx_j + lam_j gx), 2^30 * wsOmD) and the same for y, with wsOmD = 2 (positions are 64x finer than the 1/64-spacing solve) |
| 202-215 | wsRigid(sc, x, y) | shape matching of the wood packets onto their rest shape sc.qx, sc.qy: centroid, then best rotation from the dot-sum sd and cross-sum sn normalised with the builtin isqrt (no trigonometry) |
| 221-232 | wsRound(sc, mob, wv, nb, q) | one constraint round, Jacobi form: every wsLam is computed from the same pre-round positions q, passed through wsShare, added to the kept multipliers and clamped >= 0, then wsApply moves all packets |
| 236-243 | wsApply(sc, mob, wv, q, pr, d, l) | applies the new multipliers with wsMove, clamps mobile positions to [0, sc.xw] x [0, 1000000000], shape-matches the rigid body with wsRigid, returns {x, y, l, b} |
| 248-255 | wsVisc(sc, mi, u, i, pr) | XSPH viscosity made pairwise: t = sum (u_j - u_i) * W * wsPart(mi_i, mi_j) with wsPart = 1024 * m_j / (m_i + m_j) (wall 1024); v = wsDiv(t * wsViscN(), (wsD0() - wsW0()) * 1024 * wsViscD()) with wsViscN = 1, wsViscD = 2; walls at rest; returns {v, t: abs sum} |
| 265-267, 269, 272, 279, 281, 340, 343 | wsEps, wsWake, wsRest, wsAny, wsTick, wsTopo, wsTickAwake, wsRun, wsSettle | sleep thresholds wsEps/wsWake/wsRest (24, 256, 24), max helper wsAny, wsTick: tick only when awake else unchanged, wsTopo = 2: warm-start invalidation threshold when a neighbour count changes by more than 2 or is 0 (277-279, 304-306), wsTickAwake: the tick, wsRun and wsSettle loops |
| 348-353 | wsDensity(sc, x, y) | read-only diagnostic returning a Seq[I]: density d_i of every packet at positions x, y (walls 0) as wsW0() + sum trunc(psi_j W, 64); rest is wsD0() |

Shared equivalent: none of the solver; only the builtin isqrt at line 95.

### 4.2 core/physics/dddb/dynamic.axc (376 lines) - moving 2D particle preview

Header 1-5: fixed point 16 units/pixel, contact cutoff 128 units, exact
squared-distance weight numerator, linked-list grid that never constrains
movement, capacity 13312 particles.

| location | method | contract |
|---|---|---|
| 18 | sin_knot(a) | 16-entry quarter-turn sine table scaled to +-256: 0, 98, 181, 237, 256, 237, 181, 98, 0, -98, ... |
| 19-21 | sine(a) | quarter-turn a (0..4095) interpolated linearly between the 16 knots (k = a//256, f = a%256): sdiv(sin_knot(k)*(256-f) + sin_knot((k+1)%16)*f, 256) with signed truncating division sdiv (16) |
| 22 | cosine(a) = sine((a + 1024) % 4096) | quarter-turn shift |
| 23-24 | log_x(i,a), log_y(i,a) | rotate a 32x32 sample lattice (x = i%32*4 - 62, y = i//32*4 - 14, spacing 4) by binary angle a: sdiv(x*cos - y*sin, 256), sdiv(x*sin + y*cos, 256) (truncating division) |
| 26-41 | px, py, vx, vy, put, cell, air_n ... | field access at fixed offsets (0, 13312, 26624, 39936), clamp(x//128,0,63) + 64*clamp(y//128,0,111) grid cell, counts |
| 51, 54-55, 97-120, 131, 147-175, 239-254 | contact_gain 51, accel 54, gravity_step 55, coarse_cell 97, pressure_insert 98, rebuild_grid 104, seed_region 131, contact_units 147, viscous_component 175, pressure_value 239, pressure_x 241, pressure_y 245, prepare_pressure 254 | grid pressure accumulation (count, then divide by degree), acceleration = force*128125/(m*2097152), contact weight from exact squared distance (contact_units 147), viscosity w*gain*dv/16384 (175), pressure gradients (239-254) |

Shared equivalent: none (neither the table sine nor the grid pressure). This is
the second own sine implementation in the repository (axiom.game.math.sin uses a
rational formula) - evidence that one shared fixed-point trig contract is wanted.

### 4.3 core/physics/spatial/*.axc (13 modules) - the shared AAM physics side

| file | lines | what it implements (first line of the file) |
|---|---|---|
| spatial.axc | 78 | AAM spatial kernels: explicit bounded integer realization, no approximation in search |
| pressure2d.axc | 100 | shared AAM 2D pressure/contact primitives, native bounded realization |
| pressure_motion2d.axc | 65 | experimental pressure-to-motion coupling, shared AAM core |
| scale2d.axc | 97 | AAM hard-disk scale kernel, 8192 particles, diameter 64, max axis move 16 |
| harddisk2d.axc | 51 | conservative hard-disk stepping experiment using the shared pressure2d predicates |
| adaptive_matter2d.axc | 155 | adaptive matter regions, no individual particles, no accuracy slider |
| adaptive_acoustics2d.axc | 236 | linear acoustic dynamics on adaptive material regions: compression in nL, momentum fN*s, pressure mPa, symplectic Euler (aq_bulk, aq_pressure, aq_speed, aq_impedance, ...) |
| physical_scene2d.axc | 161 | physical 2D scene initialization with explicit extrusion depth |
| physical_motion2d.axc | 99 | physical scene hard-contact geometry, positions and diameters in half-nanometre units |
| physical_mesh2d.axc | 74 | conservative 2D reference on an ordered logical quadrilateral mesh |
| physical_edges2d.axc | 234 | shared edge traction on a frozen logical mesh, pressure evaluated once |
| physical_columns2d.axc | 78 | conservative moving-volume reference for vertically ordered columns |
| physical_traction2d.axc | 25 | reference finite-volume pressure traction, static rectangular cells |

These are the shared side's own physics work; water/solver.axc and
dddb/dynamic.axc are independent prototypes that share no code with them.

## 5. Candidate reuse map (what this inventory supports)

Ranked by reuse across programs, clarity of the contract and absence of a shared
duplicate:

1. **Binary-angle fixed-point trig**: axiom.game.math.sin (12), cos (19),
   angle_of (29); a second, independent table version in
   core/physics/dddb/dynamic.axc:18-22. No shared equivalent, two
   implementations already. The contract must fix 4096 steps per turn, sine scale
   16384, and declare whether the result is exact or an approximation.
2. **sqrt_floor / isqrt wrapper**: axiom.game.math.sqrt_floor (21) duplicates the
   language builtin isqrt(n:N). Cheapest candidate: a shared sqrt_floor(n:I) that
   clamps and delegates, or remove the game's copy. It already has a real user
   (procrastinate.axc:693 disc).
3. **Small integer geometry**: Vec3/Box operations and the slab ray-box test
   (game/render.axc:839-851), project (217), area2 (221). No shared equivalent.
4. **Integer PRNG/hash**: mix (38), hash2 (39), hash3 (40), Park-Miller. No
   shared equivalent; used for noise, textures and the seeded weather deal.
5. **Fixed-point easing/interpolation**: smooth, mix, hop
   (procrastinate.axc:378-380) plus sky_mix (324) - four overlap spellings of a
   0..1024 lerp in the game code; one scaled-lerp contract is small and safe.
6. **Density-constraint kernel and gradient** (water/solver.axc:95, 96, 103):
   self-contained integer kernel with an exact antisymmetry guarantee;
   generalizing it properly also needs the unilateral projection (221/236), so it
   is a larger candidate to run after 1-5.
7. **Bitmap font and glyph metrics** (game/text.axc:5, 93, 96): reusable only
   together with a font contract, so lowest priority for the shared math core.

Left out of the shared core on purpose (game-specific): the calendar and weather
deal (days.axc), the tree lean (rest_angle 429), snow_caps, ambience, and the
material tables.

## 6. How this list was checked

Every row was produced by reading the file: `grep -n '^export' <file>` for
exported contracts, `grep -nE '^[a-z_][A-Za-z0-9_]*\(' <file>` for top-level
definitions, and `sed -n 'A,Bp' <file>` for the bodies quoted. Claims the
earlier, checked-and-rejected version of this note made about
`angle_from_coords`, `hash_pair`, `smooth_ramp`, `word_width`, `word_height`,
box_intersect, draw(scene, depth), sweep, ambience(at, dur), wsSort, wsFillN, wsFillD
were checked again and do not exist in the source; they have been removed. wsDensity is a Seq[I] diagnostic (348-353), wsRound is Jacobi (221), and every cited row was re-read from the file at this commit.
