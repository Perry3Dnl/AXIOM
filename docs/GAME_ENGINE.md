# The EXONOMS game engine

**Status: first version (2026-12-18), built for the Procrastinate vertical slice
([games/procrastinate](../games/procrastinate/README.md)). Runs in browsers as WebAssembly written by axs.**

## No editor: games are written by AI, as checked text

There is no editor for people. A person plays the result and says in words what should change; an AI
model writes everything else from a design document. So every kind of asset is text that the
compiler checks and an AI can read, compare and change:

| Asset | Form | Where |
|---|---|---|
| Objects and scenes | records: boxes with centre, half sizes, turn, material, outline | `games/modules/<game>/*.axc` |
| Textures | rules: a material is tone, colour, stroke angle and kind; hatching and paint are computed | `axiom.game.render` |
| Sound | synthesis rules with levels (wind, fire, rain), sample by sample | `axiom.game.audio` |
| Text and dialogue | lists of lines, a font defined as bits | `axiom.game.text`, the game's words module |
| Rules and calendar | ordinary EXONOMS functions | the game |
| Level checks | an EXONOMS test program in place of an editor's eye | the game's `*_test.axc` |

No bitmaps, recordings or meshes from tools. A wrong field or type is a compile error; a misplaced
object is a failed validation check (the first run found floating ceiling beams, a door handle inside
the door and books that could start in the same place).

## Modules

- **`axiom.game.math`**: integer sine and cosine (binary angles, 4096 per turn, scaled by 16384),
  square root, direction angle, hashes, ramps. No floating point anywhere in the engine.
- **`axiom.game.render`**: `render(w, h, sc, fk, ty, th, tb, cam, boxes, mats, light, srcs)` draws a
  scene of boxes into the frame: a w×h view whose pixels are sc×sc screen blocks, rows ty..ty+th-1
  only (a band), with the hatching drawn for focal length fk so strokes keep their size on screen at
  any resolution. `make_tables(tb)` fills its tables once. Millimetres throughout.
- **`axiom.game.physics`**: rigid bodies in whole numbers: `body`, `solid`, `step`, `run`, `turn_of`,
  `angles_of` (see "Weather, night, reflections and physics").
- **`axiom.game.text`**: `draw(text, x, y, scale, colour, seed, fw, fh)` letters text pixel by pixel on a
  slightly wandering baseline (handwriting); `width(text, scale)`.
- **`axiom.game.audio`**: `ambience(n, at, mem, wind, fire, rain)` writes n samples at 24 kHz.

For exact 3D rotation arithmetic outside the renderer’s fixed-point transforms, see
[`axiom.rotation3`](ROTATION3.md). The renderer does not use that module.

## How the renderer works

Every pixel is computed in EXONOMS. A frame takes two passes over a depth buffer kept in the app
buffer (one word per pixel: inverse depth × 4096 + face number):

1. **Depth.** Each box gives its faces towards the camera (and, for outlined boxes, its grown faces
   turned away: the inverted hull). Faces are clipped against the near plane and a guard band,
   projected, and rasterised in scanline spans. Inverse depth and u/z, v/z are planes on the screen,
   kept as exact integer numerators.
2. **Shading.** Each face walks its spans again and shades only the pixels it won, so every pixel is
   shaded once. Per-face values are named once; each kind of face (hatched gray, coloured, glowing,
   ink, ghost) has its own pixel loop.

**Hatching in object space.** Strokes are computed from the face's own (u, v) millimetres, so they
stay on the geometry while the camera moves (no "shower door"). Darkness picks up to four layers of
strokes at different angles (a tonal art map). Stroke spacing is a base of 20 mm times a power of two,
chosen from the pixel's size on screen: a coarser level keeps every other line of the finer one, and
lines only the finer level has fade out, so walking never makes lines pop. Lines wobble and break into
segments by seeded tables; faces also ink their own edges.

**Gray to colour.** Every bloom source (a point and a radius) colours what lies inside it: full colour
within 70% of the radius, fading over the rest, with a brushy edge. Inside, light falls in soft bands,
paint strokes follow the face's hatching direction and ink is lighter. A face no source can reach
takes the gray-only loop.

**Light.** Ambient plus a directional sun per face, a point light by distance (the stove), and contact
shadow near the floor.

## Speed

The game's frame is 1920×1080. While the player moves, the scene is drawn as a 384×216 view in 5×5
blocks (about 50–70 ms a frame in V8, node and Chromium, on the cloud test machine). As soon as
nothing changes, it is drawn again sharper in two stages, one band of rows per frame (about 50 ms
each): 960×540 in six bands (sharp enough after about 0.3 s), then 1920×1080 in 24 bands (about 1.5 s
in all). Input is never held up, and any change starts over with the quick view. A band's depth
buffer is at most 86,400 words, so the app buffer stays within the 196,608 words every target allows.
The game draws only when something changed (moving, acting, a bloom growing).

The frame limit for apps is 4..2048 pixels a side on every target (it was 1024): the WebAssembly
memory keeps 16 MiB for the frame, and the app buffer follows it at frame + 16 MiB.

axs also writes a WebAssembly name section, so browser and node profilers show EXONOMS function
names (the render module's `stroke`, `tam`, `walk_gray` and so on) instead of numbers. Two things made the
loops faster and are worth knowing when writing hot EXONOMS code for the web target:

- axs now emits `*`, `//` and `%` inline with a fast path (products of small factors need no overflow
  check; division by a positive divisor is a corrected truncating division). The checked routine is
  still called for everything else, so results are unchanged.
- Every branch in axs's WebAssembly goes through the function's jump table, so the pixel loops write
  `max(x, 0)` as `x * (1 + x // 2^40)` and look things up in tables instead of matching.

Next: structured control flow in axs's WebAssembly output (no jump table for local branches), and the
same game as a native ARM64 / Android build.

## On the graphics card

Perry wanted every frame at 1920×1080, also while walking, so the browser build draws on the
graphics card. The CPU only lays out the scene: `axiom.game.render.gpu_scene` writes every visible
face as a polygon plus a 40-word record of its shading constants, and the game's `ui_pixel` calls
`pixel`, which axs compiles to GLSL as well (core/native/device/INTERFACE.md, "GPU scenes"). So the
card runs EXONOMS code, in whole numbers within 32 bits, and it gives exactly the CPU's colours
(`node web/wasm/gpu-check.mjs games/procrastinate/procrastinate.wasm 1920 1080 196608 '<steps>'`:
564 of 564 probe pixels equal while walking, 649 of 649 standing).

The card's pixel function adds what the CPU renderer could not afford per pixel:

- **Real-time shadows** from the stove and the window light: for every pixel, a segment to each
  light is tested against the shadow boxes (furniture, the stove; walls and the floor don't cast).
  The test is a separating-axis test in the box's own axes with no division: the segment's
  midpoint and half length against the three box axes and three cross axes.
- **Ambient occlusion**: how close the point is to a box (within 320 mm) and to the room's own
  corners darkens it.
- **Hatching follows light**: darkness (ambient, both lights, shadow, occlusion) picks the strokes
  from the tonal art map, so shadows and corners get more and denser cross-hatching.
- **Watercolour wash**: two scales of smooth table noise blot the paper (soft pigment pools and a
  fine grain) and darken the rims of shadow, over the paper grain.

Per-face box lists keep it cheap: the CPU finds, per face, the boxes whose bounding box meets the
space between the face and a light it looks at, or lies within 320 mm of it; big faces (walls, the
floor) are split into tiles of at most 700 mm, each with its own list. That took the shadow tests
per pixel from about 46 to 8. axs's GLSL writes division and remainder by a constant power of two as
a shift and a mask. In headless Chromium's software renderer (SwiftShader, no graphics card) a
1080p frame takes about 2.7 s, down from 25 s; a real graphics card is orders of magnitude faster.

The host shows a GPU frame only when the game drew a new one (state slot 28, see INTERFACE.md):
standing still, the card is idle and the picture stays (2 of 130 frames drawn in a test, 5 of 6
while walking). Textures and the vertex buffer are made once and overwritten, so memory stays flat
(the module's own memory stays at 83 MB over 600 walking frames). Perry's phone nearly ran out of
memory with the first version, which uploaded new textures and re-ran the full 1080p shading every
display frame.

For phones (Perry asked for at least 30 frames a second there), three more steps:

- **Structured shader code.** axs's GLSL now reads the jumps of each definition back as `if` /
  `else`, `for (;;)` with `break`, instead of one jump table in a loop, which graphics cards'
  compilers handle far better; a definition whose jumps don't fit keeps the table (none in the
  game). In the software renderer that alone made a frame 1.8x faster.
- **Cheaper shadows.** Each listed box is read once per pixel and the point is turned into its axes
  once for both lights and the occlusion; tiles of 450 mm bring the shadow tests to about 6 per
  pixel.
- **The screen's own pixels.** The card draws as many pixels as the screen shows of the canvas, at
  most 1920x1080 (`ui_gpu(w, h)`): a phone held sideways shows about 1080 pixels across, a third of
  full 1080p's pixels. Stroke edges follow the real pixel size, so lines stay smooth.

The debug panel (`web/wasm/stats.mjs`, shown with `?stats=1`) showed on Perry's phone
(Adreno 730) that walking ran at 23.5 frames a second with 26 ms of CPU work per frame, so the CPU
side came next (11.3 ms to 4.0 ms per walking frame in node):

- **Shadow lists kept.** The box lists hang only on the boxes and the lights' places, not on the
  camera, so gpu_scene finds them for every tile of every box face once, keyed by those values, and
  later frames only point at them.
- **The camera's turn once.** The view's cosines and sines are worked out once per frame
  (`VCam`) instead of four times per corner, and a polygon wholly inside a clip plane is not rebuilt.
- **The overlay only when it changes.** The game clears and redraws what lies on top (crosshair,
  touch controls, subtitle, note) only when that changes, and names its version in state slot 29, so the host skips
  the 8 MB copy to the card.

With the CPU at 6-7 ms on the phone, the card set the pace (27 frames a second). Two steps for it
(SwiftShader at 1232 x 693: 555 ms to 395 ms a frame):

- **Each pixel shaded once.** The pixel function may leave pixels (the ghost), and then cards shade
  every polygon's pixels before the depth test, hidden ones too. The host now draws the depths
  first, then shades only the nearest polygon's pixels; see-through polygons (marked + 1024 in
  their corner count) come last.
- **Hatching layers that are not in cost nothing.** A layer with no opacity returns at once.

Without WebGL2 the page (`web/wasm/app.html`, `?gpu=0` forces it) never calls `ui_gpu` and the game
draws its progressive CPU frames as before.

## Outdoors, the clock and the sun

Perry asked for an outside area and a day with a moving sun, so that doing things takes time and
moves the sun.

- **The clock.** A day runs from 07:00 to 23:00; each task spends minutes (as before), walking spends
  none. The season sets sunrise, sunset and how high the sun climbs (spring 06:10-20:20, summer
  05:20-21:40, autumn 07:00-18:50, winter 08:20-16:50). The sun rises in the east, stands in the
  south at midday and sets in the west; dawn and dusk take 40 minutes each way. The sky goes from
  pale to near black, and the ambient light with it, so night is dense cross-hatching lit only by
  the stove.
- **Outdoors.** `procrastinate.cabin.outside()`: a 30 m clearing (one ground box 3 cm below the
  floor), the forest's edge in stands of different heights, a stepped board roof, twelve pines,
  a woodpile, a chopping block and stepping stones from the door. The door stands open; the south
  wall has a doorway. The validation program checks that everything outdoors stands on something,
  that the door leads out along the stones, that the clearing goes round the cabin and that no tree
  crowds it.
- **Light outdoors.** A face whose middle lies outside the room's box is outdoors: it gets the sun
  (its direction and strength, with shadows) and no stove, window or room-corner darkening; indoor
  faces get the stove and the window, whose light now follows the sun (bright when it stands in the
  south). The sun's shadows come from the sun shadow map (see below); small boxes cast all shadows.
- **Keeping it fast.** One face record per face (a polygon's face word is the record + 262144 x its
  tile), tiles of 1.5 m outdoors and none at all on a face no box can shade, boxes outside the view
  left out before anything else, and through the doorway only what the doorway shows (`portal` in
  gpu_scene). The shadow lists are worked out once per sun position (about 0.1 s in node when a
  task moves the clock). Node, per frame: 3.8 ms indoors, about 8.5 ms outdoors. The app buffer
  grew to 196,608 words (`words=196608` in the page).

## Woodcutting

Perry asked for firewood as a chain of actions, not as tasks on the note: fell a tree, cut it into
logs, and split each log on the chopping block twice. Only the quarter pieces fit in the stove.

- **Felling** (40 minutes). Each of the twelve pines can be felled once. It falls a set way and
  leaves a stump; its trunk lies on the ground. Only one trunk lies at a time: cut it up and carry
  it off before felling the next.
- **Cutting into rounds** (30 minutes). The trunk becomes four rounds lying in a row where it lay.
  Picking one up takes 3 minutes, and the arms hold one round or one half at a time.
- **Splitting** at the chopping block. Putting the piece on the block takes 2 minutes, and a split
  takes 5. A round splits into two halves and a half into two quarters, which fall beside the
  block. Carry a half back to the block to split it again.
- **Firewood.** Quarters are picked up three at a time. They go into the stove, or into the
  woodbox (it holds 12). The stove and the woodbox refuse rounds and halves. The woodbox starts
  with 6 pieces and is no longer refilled overnight, so wood has to be made.
- The game draws the pines, stumps, trunk, rounds and pieces itself (`woodlot()`; they change
  with play), from `procrastinate.cabin` positions (`stump`, `trunk`, `round_at`, `on_block`,
  `half_at`, `quarter_at`). The state lives in app words 60-67. The validation program checks that
  no tree falls onto the cabin, and that every tree, round, the block and both wood piles can be
  walked up to.

## Round shapes

Perry asked why the trees weren't round. Boxes were the only shape, so a box can now be round
instead: its `round` field is arc + 8 × axis. The arc is 1 for a whole cylinder, 2 for a half and
3 for a quarter. The axis is 0 for standing (along y) and 1 for lying along the box's own x. The
box's half sizes still bound the whole cylinder.

- **Faces.** `round_faces` draws the curved side as 12 faces a turn (6 for a half, 3 for a
  quarter), plus the flat faces of a split piece. The two ends are polygons: a face can now carry
  `poly`, its corners in (u, v), and an end is never cut into tiles.
- **Ink.** The curved side inks only its ends (face record word 36: 0 all edges, 1 across u only,
  2 none), so it reads round and not faceted. The outline is the inverted hull, as for a box.
- **Shadows** use the round box's bounding box.
- **In the game:** pine trunks, stumps, the felled trunk, the rounds, halves and quarters, the
  chopping block, the woodpile and the woodbox's pieces.
- **Speed.** Round faces need no square roots, and the face table's per-box starts are worked out
  by arithmetic. A box that lies wholly on the other side of the walls is now dropped before its
  faces are made, unless the doorway shows it (`through`). Node, per frame: about 2.4 ms indoors
  (3.0 before) and about 8.9 ms outdoors (8.5).

## Cone shadows and varied trees

Perry asked for richer shadows and trees that are not all the same.

- **Tapered round shapes.** `round` now also holds a taper: `+ 16 × taper` narrows the top end by
  taper/64 of its radius, and 64 makes a cone to a point. A tapered side is a trapezoid face (a
  `poly` inside its rectangle), leaning by the apothem so the sides meet at the tip. It reaches a
  hair past its neighbours, so no crack shows. Arc 4 (8 sides) and arc 5 (6 sides) are cheaper
  whole shapes for crowns and far trees. A cone has no top end.
- **True shadows for round shapes.** The GPU box table has 10 words per box: the shape and the
  material kind follow the turn. For a round box, `gcyl` cuts the light's segment to the slab of
  the shape's length, then tests the point nearest the axis against the radius at that height.
  This needs no square roots and no sampling, so round trunks cast round shadows and cones cast
  cone shadows.
- **Foliage.** Material kind 4 is hatched like kind 0, but its shadow lets light through in flecks,
  which the place where the ray meets the crown decides. Kind 5 is far scenery: it casts no shadow
  and takes none.
- **Trees.** `procrastinate.cabin.tree(t)` gives each tree a kind from where it stands:
  - a spruce: tall and narrow, with five overlapping cones to near the ground;
  - a pine: a long red-brown trunk and a flat, uneven crown high up;
  - a young fir: short and dense.
  Each tier varies in width, turn and offset. There are now 18 trees, and the forest's edge is two
  rows of spruces of different heights, which replace the flat walls.
- **Cost.** In node: 3.2 ms per frame indoors, about 4.5 ms looking at the trees, and about 12.5 ms
  looking at the cabin from outside, where the tiles of its walls dominate. The shadow lists are
  built again when the sun moves, which now takes about 0.2 s. SwiftShader draws a view full of
  trees in 346 ms against 308 ms before.

## The sun shadow map

Perry saw shadows cut off and flicker at their ends, and asked for a dynamic shadow map with soft
edges. Nothing is baked: the map is drawn again from the current sun and the current objects.

- **Why they were cut.** The sun's shadow test followed the light only 10 m from each point, so a
  long morning or evening shadow stopped short, and a tree's shadow could end in a hard line.
- **The map.** `sun_map` (render.axc) looks along the sun from far away. Its square covers every
  caster (walls, trunks, crowns, logs) seen from the sun, plus a margin, in 320 x 320 texels
  (about 10 cm each near the cabin). Each texel holds how far towards the sun the nearest blocker
  lies, in 1024 steps between the nearest and furthest caster, three texels to a buffer word
  (34,150 words). Each caster's own shape fills it: boxes by their slabs, round shapes by the
  nearest point to the axis, cones by their taper, crowns with holes like their flecks.
- **When it is drawn.** With the shadow lists, whenever the sun or the objects change (a task moves
  the clock, a log is moved). That takes about 0.3 s in node; every other frame reuses it.
- **Soft edges.** `gsunlit` reads the map on the GPU: 5 taps find how far away the blocker is, then
  9 taps on a circle whose size grows with that distance give the share of sun. A shadow is sharp
  at a trunk's foot and fades out towards its end, as a real sun's does, and the hatching turns the
  share into fewer strokes instead of a hard step.
- **Exact.** The map is whole numbers like everything else, so the GPU and the CPU draw the same
  colours (gpu-check: equal at every probe, morning, afternoon, indoors, at the chopping block).
- **Cost.** In node: about 3.4 ms indoors, 7 ms looking at the trees and 12-14 ms looking at the
  cabin from outside. SwiftShader draws the tree view in 438 ms against 346 ms before.
- **Shadows are hatching, not grey.** (Perry, 12-19.) The wash and the colour see the light as if
  no sun shadow fell; only the hatching sees the shadow. In the sun's shadow the sky's light is
  weaker too (up to almost two thirds, as strong as the sun is), so shadows show as dense
  crosshatching even on a weak-sun day. The forest's edge (kind 5) now casts into the map as well.
- **Trees, second pass.** Every tier is a cone to a point, and each is narrower than the one below
  where they meet (`shrink`), so each tier's skirt shows like a branch layer. The pines' crowns
  are narrow and pointed instead of flat, which read as mushrooms.

## Animation

Perry asked for things to move to where an action leaves them instead of jumping there: the tree
falls, the split pieces fly off the block.

- **The rule.** An action still sets its end state at once (the game's rules never wait). For a
  moment after it, the game draws what the action moved on its way there: state words 68 (what
  moves), 69 (since, ms) and 70 (its detail). While something moves, every frame is drawn.
- **Leaning boxes.** `round` takes `+ 2048 x tilt`: after its yaw, the box's up axis leans towards
  its own x axis by tilt (4096ths of a turn). `axes(b)` gives the three axes, and faces, bounds and
  the sun map's ray tests all use them. A leaning box is never a shadow-list caster.
- **Moving boxes.** `gpu_scene` takes them apart from the still ones (`movers`). They are drawn
  like the rest but change neither the box lists nor the map's key, so the shadow map is not
  built again while they move. `move_stamp` draws them into the sun's map on top: it keeps the
  words they cover (at most `undo_words()`), puts them back on the next frame and draws them at
  their new places. A felled tree lying on the ground stays a moving box, so it costs nothing to
  rebuild either.
- **The moves.**
  - The tree falls about its foot in 2.3 s: slowly at first, faster and faster, with a small
    bounce where it lands on its branches (`fall_angle`, `leant`).
  - The trunk falls apart into rounds that drop.
  - The piece in your arms swings onto the block.
  - A split round's two halves (or a half's two quarters) are thrown off the block and fly,
    tumble and come to rest by physics (see "Weather, night, reflections and physics").
- **Cost.** In node, about 2 ms more per frame while something moves; nothing while it lies still.
- **Contact, so nothing floats.** (Perry: "the tree should not float, check collisions
  accurately".) `axiom.game.render` has an exact contact test for shapes: `touch(a, b)` (bounds
  first, then points on each surface (`surface`) tested inside the other (`holds_point`)), with
  `bounds` and `lowest`. Boxes, cylinders, cones and leaning shapes all work.
  - When a tree is felled, the game predicts its fall before it plays it (`rest_angle`): it leans
    the tree about the hinge on top of the stump in steps of 1/64 turn, then halves the step down
    to 1/1024, until the tree touches the ground or anything standing near (other trees, stumps,
    the cabin, the forest's edge). Past a quarter turn the butt stays on the stump and the top
    goes on down, so a pine with a high crown lies sloping to the ground instead of floating.
  - Of a cone of branches only its stiff core (two fifths of its width) stops things, as the
    outer branches bend.
  - The woodcutter fells the tree the way it leans (its `fall`) unless something is in the way
    before it lies down; then they pick the way with the most room (`aim_fall`; state word 72).
    The rounds lie along that way.
  - The prediction takes 15-60 ms in node, once, when the tree is felled.
- **Branches on the ground.** A cone of branches that would go into the ground is squashed flat
  against it, down to its stiff core (`squash`): round shapes may have an oval section (the two
  radii of `round_faces`), and the sun map and the contact test follow the oval.
- **Cutting where you aim.** (Perry: "cut only a section at a time, wherever I click".) Aiming at
  the lying trunk shows a thin ring where the cut would go: the point of the trunk's axis nearest
  the line of sight (`aimed_s`). Acting cuts there (10 minutes); the first cut drops the trunk flat
  on the ground beyond the stump. State: word 74 the number of cuts (at most 8), 75.. their places
  (mm from the butt, in order), 83 the sections already carried off (a bit each).
  - A section of 70 cm or less can be carried to the block as a round (3 minutes); a longer one
    needs another cut.
  - The top keeps its branches. Once the rest is carried off and the top has 1.5 m of trunk or
    less, it can be dragged away (15 minutes), which finishes the tree.

## Crosshair and phone controls

(Perry: "add controls for a phone too and a crosshair".) The game draws both itself, in the
overlay, as part of `hud()` in `procrastinate.axc`; the host page adds nothing.

- **Crosshair.** Four short ink strokes with a gap in the middle of the screen, on a paper-coloured
  halo so they read on dark hatching and on the bright window alike. When the line of sight is on
  something you can use, the strokes grow longer and turn orange.
- **Phone controls.** They appear after the first touch (state slot 20), so a mouse and keyboard
  player never sees them.
  - The left third of the screen is a move stick: the ring appears where the thumb goes down and a
    knob follows the thumb (up to the ring's edge). At rest a faint ring sits bottom left as a hint.
  - Dragging anywhere else looks around.
  - A tap anywhere acts on what the crosshair points at. A ring and dot bottom right mark the
    act button; they turn orange when there is something to act on.
- The overlay key includes the touch slots, so the controls redraw only while a thumb moves, and
  the knob moves in steps of 40 frame pixels so a drag sends the overlay to the card a few times,
  not on every finger move.
- What you carry is held low at the waist, below the crosshair. It and the cut ring follow the view,
  so they are drawn as movers: in the scene they changed the shadow lists' key every frame, which
  rebuilt the lists and the sun map each frame (about 300 ms on the CPU, the drop in frame rate
  Perry saw while carrying).

## Glass

(Perry: "make the window work like a real window: support for transparent textures".) The window
is a hole in the south wall (the wall is four boxes round the opening) with a pane of glass in it,
its cross bars running through the wall's depth. From inside you see the clearing and the trees
through it; from outside, the room.

- **Transparent colours.** A pixel function may answer 0xTTRRGGBB on a see-through polygon: T from
  1 to 127 is its transparency, opacity (255 - 2T)/255; T = 0 is opaque, -1 still leaves the pixel.
  axs writes the alpha into the GLSL, and `gpu.mjs` blends the see-through polygons over the solid
  ones (drawn after them, with the depth test). `gpu-check` reads the probe back with its alpha.
- **Material kind 6, glass** (`axiom.game.render`): a faint cool tint (opacity 14%) and pairs of
  thin diagonal glints (69%), the way an ink drawing shows a pane. It casts no shadow. The CPU path
  draws it as a sparse screen of pixels.
- **Portals.** `gpu_scene` takes any number of openings, five numbers each; the outdoors is culled
  against the screen box round all of them, so it shows through the window as well as the door.
  Looking at the cabin from outside costs about 14 ms a frame in node (11.5 before), the room now
  showing through the window.

## The garden

(Perry: "we need a garden and seed planting and growing, it takes 4 days to grow a plant".) West of
the stepping stones stands a raised bed (boards round a soil bed 2.8 x 0.8 m) with four plots in a
row, and a sack of seeds at its east end (`cabin.garden`, `plot`, `dug`, `plant`).

- **Actions.** Take seeds from the sack (2 minutes; four fit in the pocket). Aim at a plot: dig it
  (30 minutes, hands empty), sow a seed (5 minutes), and once it is ripe harvest it (10 minutes);
  the plot stays dug and can be sown again. Lines for digging and sowing, a harvest, no seeds and
  "not ripe yet" (word categories 13 to 16).
- **Growing.** A plant grows a stage each night: sown on day d it is a heap of soil that day, a
  sprout on d + 1, then more and larger leaves leaning up round a head that swells, and a ripe
  cabbage on the fourth morning (d + 4). Leaves are flat oval discs (round boxes with two radii)
  tilted up; the head is two stacked round frustums.
- **Winter.** (Perry: seasons are four days; "in winter on the 4th day they are dead", "but also on
  the first day".) Whatever stands in the garden when winter comes dies on winter's first day and
  stays dead; a seed sown in winter dies on its fourth day instead of ripening. A dead plant is
  brown, its leaves fallen flat and its head sunk in (`cabin.dead_plant`); clearing it takes 5
  minutes (word category 17) and leaves the plot dug.
- **Colour.** The garden is the fourth bloom source: it takes colour as its plants grow (and keeps
  some once anything was harvested there).
- State: words 84..87 the plots (0 unworked, 1 dug, 100 + d sown on day d), 88 cabbages harvested,
  89 seeds in the pocket. The validation checks the bed and sack stand on the ground, every plot
  and the sack can be reached, the clearing still goes round, and a plant has more parts each day.

## Seasons

A season is four days: `season(day) = (day - 1) % 16 // 4`, 0 spring, 1 summer, 2 fall, 3
winter. The game starts on day 1, spring. Every look that changes with the season is chosen in
`mats_now` from the current day, so nothing is stored per season.

- **Debug bar.** The season names sit at the top centre on a paper strip; the current one is
  orange. A tap on a name (or the keys 1 to 4) jumps to the first day of that season in the
  current year (`set_season`). The tap is caught before it acts on the world.
- **Bare trees.** In fall and winter the needle materials become material kind 7, bare
  branches: a see-through net of twigs (`twigs(u, v)`), without the hull outline. It still
  casts, but lets 5 of 7 shadow flecks through (`open_of`), so the ground under a bare tree is
  only lightly hatched. The forest edge becomes kind 8: the same twigs, casting nothing.
- **Ground.** Its material (green in spring and summer, brown in fall) only shows through bloom;
  in winter it is under snow.
- **Snow.** Winter snow is 12 cm deep (`snow_depth()`). On the ground it is four slabs round the
  cabin's walls (`cabin.snow_ground`), with ink -1 so they read as one surface (a box with ink
  below 0 has no ink edges). Low things such as the stepping stones sink into it.
  Snow is brighter than the paper (tone 1600): a material with tone over 1024 is drawn on its own
  lightness (white) with a grey watercolour wash laid in world x and z (broad wet-in-wet pools,
  blotches, grain, pigment at the edges), so it reads as snow; open snow takes almost no
  hatching and shadows on it stand
  out; low winter sun alone would otherwise hatch the whole field and make it shimmer.
  `render.snow_caps(boxes, mats, depth, mat, roof)` (given the season's materials) puts a layer only
  on surfaces that face up and are open to the sky: on top of every level box (a slab 12 mm
  wider than the top), on standing round boxes (the top end, narrowed as the shape tapers) and
  along the top of lying logs (a ridge). Tilted boxes, see-through, bare or glowing materials, and
  everything under the roof footprint (`cabin.roof()`) get none. The caps are ordinary boxes in
  the scene, so they cast shadows, are lit by the sun and are cut by the shadow map like
  everything else.

### Snow meeting things, and the winter light

- **Drifts and frost.** The scene's word 41 is the snow's top (`Light.snow`, none when it is very
  low). Outdoors, any face that is not snow is painted as snow below a drift line that swells
  and dips along the ground (`lump`) with a ragged top (`rag`), and above it frost creeps up in
  patches that thin out over 26 cm. Its hatching is cut to a quarter there.
- **Winter light.** When there is snow, outdoor faces that are not snow take their tone at 3/4:
  the eye is set for the bright snow, so the cabin and the trees read darker against it.
- **Soft snow.** Snow boxes have no ink at all (ink -1 on the ground, -2 on things); snow on
  things (ink -2, ink-edge mode 5) shades softly towards its edges instead, so it reads rounded.
  Snow takes a quarter of the box-list occlusion and its shadow hatching a quarter lighter.

### Strokes at a low angle

`gtam` spaces strokes by the pixel's footprint. Seen at a low angle a pixel covers more of the
face along the view, so the footprint is grown by (1 + 1/cos)/2 of the view angle (cos from the
face normal and the camera, scene words 42..44; at least 1/6): without it the strokes on ground
seen far off crowd past the pixels and shimmer in rings.

### Fall leaves, the pond and spring

- **Fallen leaves** are drawn, not modelled: `gleaf` puts a pointed leaf (one of three greys,
  with its rim and middle vein in ink) in some of the 17 cm cells of two offset grids, on
  any face that looks up. Scene word 45 (`Light.leaves`) says how many outdoors (fall: 140, then
  30 more each day); word 46 (`Light.leaves_in`) indoors, on the floor only, thickest by the door
  and gone 2.6 m in. Indoors it is state word 90 times 80: each fall night the wind blows leaves in
  under the door (word 90 up to 3), and sweeping them (action 18, by the door, 10 minutes) clears
  them. Self-talk category 18.
- **The pond** (`cabin.pond(r)`, north-east of the cabin): a round bed of mud, water over it out to
  radius r and a ring of stones. Full in spring (1.56 m), low in summer (0.95 m, the mud shows),
  between in fall; in winter `cabin.pond_ice` lays ice level with the snow. Water is a material
  over tone 1024 whose colour is bluer than red: it is drawn on its own lightness in grey and shows
  wandering ripple lines.
- **No colour.** (Perry, 12-20.) Like the rest of the game, snow, ice, water, leaves and buds are
  white and grey on the paper. A material's colour only shows through bloom.
- **Spring**: the trees come back into leaf. The first two days of spring the crowns are bare
  branches with buds (a green material on kind 7 draws grey bud dots), the forest's edge too; from the
  third day young light leaves.

## Light without ink, water and things that move (12-21)

Perry asked for god rays as "negative hatching", water depth and caustics, more animated textures
and a debug switch that shows everything in colour.

- **God rays** (`grays` in `render.axc`). The pixel steps along its sight line, 10 steps over at
  most 8 m from the eye, and looks each step up in the sun's shadow map (one tap). Lit air between
  the eye and the surface takes hatching strokes away: a shaft is a band with fewer strokes, fixed
  in the world because it comes from the map, never a lighter tint. Indoors every lit step counts
  (the room is dark and only the window and the door let the sun in); outdoors only lit steps on a
  line that also passes through shadow count (shafts under the crowns), else open sunny ground
  would lose its strokes everywhere. Nothing is stored: it follows the sun and the boxes as they
  are. Scene word 47 bit 1 turns it on (the game always does).
- **Water depth.** Material kind 9 is water: see-through, more so where it is shallow. The pond's
  depth is a bowl worked out in the pixel (`gdepth`): scene words 48..53 hold its middle, the bed's
  radius R (1.7 m), the water's radius r (by season), the depth D in the middle when full (1.1 m)
  and the water's height; depth = D (r^2 - d^2) / R^2, so low water is shallower everywhere. The
  water's opacity goes from about 15% at the rim to 80% in the middle, and the bed under water
  takes more hatching the deeper it lies. Under winter's ice there is no water (r = 0). The bed's
  geometry is still flat: the depth is in the shading.
- **Caustics** (`gcaustic`): a net of bright lines where two slowly drifting noise fields meet. On
  a sunlit bed under water they take strokes away (negative hatching, weaker the deeper), and the
  water above is clearer along them, so the lines show through.
- **Things that move by themselves**: fire is now material kind 10 (`fire`: glowing as kind 3,
  with flame tongues rising through it and dark gaps), the stove's light flickers (`gflick`, all
  surfaces it lights), the pond's ripples travel and their glints drift, and the caustics move.
  They read the clock `gclock()`: state slot 27, ms within the hour. **No new CPU frames are
  needed:** when a scene has fire or water in view, `gpu_scene` sets bit 24 of its background
  word, and the host (`gpu.mjs`) draws the same scene again about 30 times a second, writing the
  clock into slot 27 first. The CPU only builds a frame when something changes, as before.
  `setClock(f)` on the host fixes the clock (for checks).
- **Colour debug view.** "Colour" after the seasons in the top bar (or key 5) toggles state slot
  26, which the game passes as scene word 47 bit 0: every face is drawn in its material's colour,
  lit by the same lights and shadows, with no hatching, wash, bloom, rays or other effects
  (`shade_flat`). For debugging only; the game's look stays grey on paper.

Checked: gpu-check equal (CPU against the card) indoors with the window shaft, at the pond with a
clock, at the burning stove, in the colour view and the default view; the 30 checks and the 52
performance cases pass.

## Weather, night, reflections and physics (12-21)

Perry's list of what the engine still lacked for the game, after the save/load work (PR 243).

- **Weather in the air.** The day's weather card gives rain, snowfall, wind and fog (scene words
  60..62 and 64). The pixel draws them over the lit colour (`gair`, `gweather`): rain as slanted
  strokes and snow as flakes in five rings of distance (1.3 to 10 m), each ring a grid of cells in
  the view with one streak or flake per cell that falls with the clock, so it costs a few lookups
  and no particles. Wind bends the rain and sways the strokes of the tree crowns and bare twigs
  (`gsway`); fog fades towards paper with distance; rain draws rings on the pond (`gring`).
  Weather makes the scene "animated" (bit 24), so the card draws it again about 30 times a second.
- **The sky** is one more face (material kind 11, far behind everything, emitted last): it carries
  the weather, and at night the stars and the moon (`gnight`).
- **Night.** The moon rises with a phase that follows the day and lights the clearing (its
  direction replaces the sun's, at half strength), so moonlight has shadows from the same sun map.
  Indoors an oil lamp stands on the table (action: light it or blow it out, 1 minute, state word
  96); lit, it is a point light like the stove (`window_now` passes it as the second light), with
  a flame of material kind 10.
- **Reflections on water** (`gmirror`): a water pixel follows its mirrored sight line and tests it
  against the sky (stars, moon), and against up to 28 nearby boxes that stand above the water
  (picked by distance rings round the pond; scene words 65..79). The reflection is stronger at a
  low angle (Fresnel) and wobbles with the ripples.
- **Rigid-body physics** (`axiom.game.physics`). Perry: "a real rigid-body physics simulation"
  instead of predicting where things end up. A body has a place (its centre of mass), speed, a turn
  (rotation matrix, 2^20) and a spin, hull points in its own frame and a shape (box, half or
  quarter cylinder). It meets the ground and still solids: boxes and standing cylinders. A step is
  4 ms: gravity; every hull point inside something, and every corner or edge point of a solid
  inside the body's shape, is a contact (direction out, depth); impulses stop closing contacts
  (bouncing fast hits back a quarter), then friction takes out sliding; the deepest contact pushes
  the body out; place and turn move on, the turn is made orthonormal again; spin dies down while
  touching; a body calm for 12 steps rests. All whole numbers, so the same throw always lands the
  same way and a replayed save finds every piece where it lay. `turn_of` and `angles_of` convert
  between a matrix and the renderer's yaw, tilt and roll.
- **Split pieces use it.** Splitting throws the two pieces off the block (outwards and tipping
  over); the game runs both to rest against the block, the ground and the pieces already lying
  there, and keeps where each rests (state words 360.., two words a piece) and its flight every
  60 ms (408.., 460..; word 359 how long). The flight is drawn from those poses, its turn blended
  as a matrix. Pieces lie where they fell, on each other too, and the next one to take is the last
  that landed. About 30 ms in node, once, when splitting.
- **Roll.** A box's `round` takes `+ 8388608 x roll` after its tilt: a turn about its own (leant)
  x axis. With yaw, tilt and roll any turn can be drawn. Leaning boxes now cast into the sun's map
  (it draws any turned box), so resting pieces have shadows.

Checked: the physics tests (16: drops, a tumble onto a face, a throw that gains no energy, resting
on a box and on a stump, angles back and forth, the same result twice); gpu-check equal with rain,
snow, at the pond (reflections), at night with the lamp and the stars, and at the split pieces.

## The river, the bridge and the town (12-25)

Perry's design: "Repairing the bridge unlocks the abandoned town across the river. Alternatively,
players can procrastinate the repair and simply walk across the frozen river in Winter." The town
has houses, a church, parked cars and a tractor, none of which work; you can sleep in any bed there.

- **Where.** A gap in the forest's south edge (x -2500..-900, `cabin.path_x0/x1`) leads through
  the woods into a valley: the river (z -24000..-21000) and, beyond it, the town along a road at
  z -31000. All of it is data in `games/modules/procrastinate/town.axc` (`procrastinate.town`).
- **Two zones.** South of z -15600 (the middle of the forest's edge) the game draws the valley
  instead of the clearing (`valley` in `procrastinate.axc`); both share the south edge's trees and
  the path through the gap, so nothing jumps where they meet. Each zone's scene stays small, and
  the sun's shadow map covers only what is drawn, so it keeps its detail. Crossing builds the
  shadow lists once.
- **The river.** The valley's ground is thick, so its edges are the banks: 40 cm of earth down to
  the water (see-through, kind 9) and a bed below. In winter ice lies on it and it can be crossed
  anywhere (`town.walkable(x, z, placed, frozen)`).
- **The bridge.** Two beams, 21 planks, five missing over the deepest water. Planks lie in a stack
  on each bank (five each): take one (2 minutes, both arms; state word 64 = 3), look at the gap
  (a white ghost shows where it goes) and lay it (10 minutes). State: 97 planks laid, 98/99 taken
  from the north and south stack. With all five back the deck can be walked across; until then
  only the ice takes you over. Sleeping in the town in winter and waking to the thaw leaves you on
  that side until you mend the bridge from there (its own stack) or the river freezes again.
- **The town.** Four houses (plaster walls with an open doorway towards the road, windows, a
  stepped roof and chimney; inside a made bed, a table and a chair), a stone church with its door
  shut and a spire, two cars and a tractor. Snow lies on everything outside in winter but not in
  the houses, and no rain or snow falls inside them (`town.in_house`).
- **Sleeping in town** (action on a town bed): as in the cabin you need to have eaten; the town's
  beds keep their thick quilts, so a winter night there needs no fire. You wake beside that bed and
  the day's note lies on the house's table (state word 100: 0 the cabin, 1.. the house).
- **Checked** by 12 more checks in `validate_test.axc`: the path is open from the clearing to the
  bridge, the broken bridge (and four of five planks) cannot be crossed, the mended one can from
  bank to bank, the river stops you elsewhere, the ice can be crossed anywhere, every bed, stack
  and note can be walked up to, you wake on your feet, nothing floats or sinks, every doorway
  leads in, and inside a house is sheltered.

## Performance tests

The game times itself, in EXONOMS (`bench()` in `procrastinate.axc`), wherever it runs. Key B, or
`?bench=1` on the page (for a phone), saves the game, runs 52 cases and puts the game back, then
shows the table (green within budget, red over it; a tap closes it). The same lines go to the
output, ending `bench: P passed, F failed`.

- **Engine methods** (20): the cabin's boxes, the whole scene (spring, and winter with its snow
  caps), the season's materials, the light, aiming, movers, a step of walking, bloom, the overlay,
  the note, the day's card, 1024 samples of sound, letters, the renderer's tables, the GPU scene
  when the sun has moved and when nothing has, and a whole CPU picture.
- **Frames** (10): turning in each place (indoors, outdoors, among the trees, the garden, the pond)
  across the seasons, while a tree falls and while carrying a round.
- **Actions** (22): every action, from a fixed state that lets it happen: the action and the first
  frame after it. An action that is refused fails the case, since it would time the wrong path.

Each case is set up untimed, run once untimed, then run 1 to 20 times and averaged
(`native_us`). Results stay in state words 199.. (count; then per case mean us, budget us,
refused). Budgets are in microseconds on node on a desktop (a phone is about 3 to 4 times
slower); they hold today's times with room for noise, so a change that makes something slower fails.
CI (`.github/workflows/procrastinate.yml`) builds the game and runs the checks and
`node web/wasm/bench.mjs procrastinate.wasm`: that host only presses B and passes the output and the
verdict on.

What the first run found, and what changed: the first frame after any action spent 230 to 490 ms
finding every face's shadow lists again, because the lists' key held the sun (every action spends
minutes, so the sun moves) and any moved box. The lists no longer hang on the sun (its shadows come
from the map): the map has its own key and is drawn again alone (sun moved: 348 ms to about 65 ms);
outdoor faces look for their boxes only in 2 m strips along x near them, and the map works per texel
in whole numbers without lists (a moved box: about 240 ms to about 110 ms). The lists and the map are
word for word what they were.

**Only near what moved** (Perry, 12-21). After the lists the cache keeps who was there: each box's
identity (place, size, turn, shape) and number of faces, each caster's identity and bounding box.
On a change the boxes are matched by identity (most stay in order); a face of a box that is still
there keeps its lists from last time, with the casters renumbered, unless a caster that came, went
or moved lies within 32 cm of it or between it and a lamp. The shadow map does the same: after the
undo words it keeps each map caster's identity and the texels it covers; when the sun and the map's
frame are unchanged, only the texels a changed caster covered or covers are cleared and every caster
over them drawn again there (moving boxes are taken out first and stamped again after). Leaves let
light through the map by a pattern set by the box's place (`map_seed`), not by its place in the
list, so a tree's pattern no longer changes when something else comes or goes. Lamps or room
changed, two casters alike, or more than 60 changes (a new season): everything again. Checked word
for word against a full rebuild (taking a book, the woodbox, the tin, felling, digging, while a tree
falls). A moved box: about 130 ms to about 30 ms on node. What an action still costs is the sun:
an action spends minutes, the sun moves, and the whole map is drawn again (about 45 ms on node).


**One polygon a face** (12-21). A face whose box lists are split into tiles used to go to the card
as one polygon per tile, and looking across the clearing in winter filled the scene's 33,401 words:
about 200 far faces were left out. Now every face is one polygon and the pixel finds its tile from
u and v (`tile_of`, the same half-open spans as `cache_lists`). The widest winter view needs about
28,700 words (1,200 faces), and frames got faster (winter outdoors 23 to 18 ms on node).

## Platform additions

- `ui_key(key, action, repeat, modifiers)` now also works on the web target (axs allows four-parameter
  entries); the browser host sends the shared key identities plus letters A–Z as 65–90.
- `ui_audio(n, at)`: optional entry; the host asks for n samples at app-buffer words at..at+n-1 and
  plays them. Only the browser host (`web/wasm/app.html`) calls it so far.
