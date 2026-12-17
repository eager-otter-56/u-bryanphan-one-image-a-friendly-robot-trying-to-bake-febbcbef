# Ta-Da! (One Image: A Friendly Robot Trying to Bake Bread)

A pure-stdlib procedural illustration of a tiny, flour-dusted kitchen robot
proudly hoisting a hilariously lopsided sourdough loaf — the loaf is bigger
than the robot, bulging on one side and flopping down on the other, while the
robot beams up at it with starry eyes, blush, a tilted chef hat and flour
puffs bursting around its hands.

## Approach

- `main.py` is a self-contained supersampling rasteriser (2x) written from
  scratch: scanline polygon fill, ellipses, thick capsules, cubic-bezier
  outlines, alpha blending and layered soft blobs for shadows/glow/flour.
  A 2x2 box filter downsamples to 1024x1024 for clean anti-aliased edges.
- The PNG is written by hand with `zlib` + `struct` (IHDR/IDAT/IEND).
  No third-party libraries, no assets, no network; fully deterministic
  (speckles/dust use a fixed-seed LCG).
- Composition is built for thumbnail readability: one clear comic idea
  (tiny robot, giant wonky loaf held overhead), a warm arched kitchen halo
  staging the silhouette, teal-vs-golden complementary palette, dark warm
  outlines, and only two small counter props (flour sack, rolling pin).

## Run

```
python3 main.py            # writes /output/entry.png
MAKEFUN_OUTPUT_DIR=out python3 main.py
python3 main.py --output out
```

Output: `entry.png`, 1024x1024 PNG, well under 1 MiB.
