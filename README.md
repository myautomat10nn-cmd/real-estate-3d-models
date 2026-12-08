# Nimfon 17 — 3D models and renders

Blender scenes built from the architect's floor plans (the site lives in
[real-estate-3d](https://github.com/myautomat10nn-cmd/real-estate-3d); its `src/data/blueprint.json`
is the single source of geometry).

## Level 1 apartment (`blender/level1`)

- `nimfon17_level1.blend` — the furnished Level 1 flat (textures packed, opens in Blender 4.2+ / 5.x).
- `build_l1.py` — rebuilds that scene from `blueprint.json`: walls and door openings, glazing, balconies with the
  timber-look fronts from the site photo, the garden trees as drawn, furniture laid out as on the furnished plan
  sheet, daylight, and a camera move per room.
- `render_anim.py` + `assemble.sh` — render the walkthrough frames with Cycles and join them into an mp4
  (dissolves between rooms, motion-interpolated to 30 fps).

```bash
pip install bpy            # or run inside Blender: blender -b -P build_l1.py -- ...
NIMFON_SITE=../real-estate-3d python build_l1.py --samples 32 --res 1280 720 --stills 31,91
```

Rule for every model here: nothing that isn't in the drawings or the site photo. Furniture is the only
addition (the flats are unfurnished). Finishes are indicative until matched to the site footage.
