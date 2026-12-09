"""
Nimfon 17, Level 1 apartment (E1, 88 m2): Blender scene built from the traced floor plans
(src/data/blueprint.json, plan 'first') plus the facade details from the site photo.
Furniture is added (allowed by the client: the real flat is unfurnished); its layout follows
the furniture drawn on the 'PLAN FURNITURE - FIRST FLOOR' sheet.

Plan coords: x east, z south (metres, origin = NW corner). Blender: X = x, Y = -z, Z = up.

Run:  python3 build_l1.py [--frames N] [--still] [--samples S] [--res W H] [--out DIR]
"""
import bpy, bmesh, json, math, sys, os
from mathutils import Vector, Matrix

ARGS = sys.argv[1:]
def arg(name, default, n=1, cast=str):
    if name in ARGS:
        i = ARGS.index(name)
        v = ARGS[i + 1:i + 1 + n]
        return [cast(x) for x in v] if n > 1 else cast(v[0])
    return default

# the site repo (real-estate-3d) holds blueprint.json and the textures; set NIMFON_SITE or keep it beside this repo
ROOT = os.environ.get('NIMFON_SITE') or next((p for p in (os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'real-estate-3d'), '/home/claude/quillon') if os.path.exists(os.path.join(p, 'src/data/blueprint.json'))), '/home/claude/quillon')
BP = json.load(open(f'{ROOT}/src/data/blueprint.json'))
PLAN = BP['plans']['first']
SLAB = BP['slabThickness']
BASE = 3.0 + SLAB            # level 1 finished floor (ground floor is 3.0 m)
H = PLAN['height'] - SLAB     # clear height 2.7
WT = 0.12                     # interior wall
ET = 0.25                     # exterior wall

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

# ---------------------------------------------------------------- materials
def mat(name, color, rough=0.6, metal=0.0, emit=None, emit_str=0.0, alpha=1.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    p = m.node_tree.nodes['Principled BSDF']
    p.inputs['Base Color'].default_value = (*color, 1)
    p.inputs['Roughness'].default_value = rough
    p.inputs['Metallic'].default_value = metal
    if emit:
        p.inputs['Emission Color'].default_value = (*emit, 1)
        p.inputs['Emission Strength'].default_value = emit_str
    return m

def srgb(h):
    h = h.lstrip('#')
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple((x / 12.92) if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c)

def tex_mat(name, img, scale=1.0, rough_img=None, bump_img=None, tint=None):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    p = nt.nodes['Principled BSDF']
    tc = nt.nodes.new('ShaderNodeNewGeometry')
    mp = nt.nodes.new('ShaderNodeMapping')
    mp.inputs['Scale'].default_value = (scale, scale, scale)
    nt.links.new(tc.outputs['Position'], mp.inputs['Vector'])
    t = nt.nodes.new('ShaderNodeTexImage')
    t.image = bpy.data.images.load(img)
    t.projection = 'BOX'
    t.projection_blend = 0.2
    nt.links.new(mp.outputs['Vector'], t.inputs['Vector'])
    if tint:
        mix = nt.nodes.new('ShaderNodeMix'); mix.data_type = 'RGBA'; mix.blend_type = 'MULTIPLY'
        mix.inputs['Factor'].default_value = 1.0
        nt.links.new(t.outputs['Color'], mix.inputs['A']); mix.inputs['B'].default_value = (*tint, 1)
        nt.links.new(mix.outputs['Result'], p.inputs['Base Color'])
    else:
        nt.links.new(t.outputs['Color'], p.inputs['Base Color'])
    if rough_img:
        r = nt.nodes.new('ShaderNodeTexImage'); r.image = bpy.data.images.load(rough_img); r.image.colorspace_settings.name = 'Non-Color'
        r.projection = 'BOX'
        nt.links.new(mp.outputs['Vector'], r.inputs['Vector'])
        nt.links.new(r.outputs['Color'], p.inputs['Roughness'])
    if bump_img:
        b = nt.nodes.new('ShaderNodeTexImage'); b.image = bpy.data.images.load(bump_img); b.image.colorspace_settings.name = 'Non-Color'
        b.projection = 'BOX'
        bn = nt.nodes.new('ShaderNodeBump'); bn.inputs['Strength'].default_value = 0.15
        nt.links.new(mp.outputs['Vector'], b.inputs['Vector'])
        nt.links.new(b.outputs['Color'], bn.inputs['Height'])
        nt.links.new(bn.outputs['Normal'], p.inputs['Normal'])
    return m

def glass_mat():
    # thin architectural glazing: mostly transparent, with fresnel reflections
    m = bpy.data.materials.new('Glass')
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    tr = nt.nodes.new('ShaderNodeBsdfTransparent'); tr.inputs['Color'].default_value = (0.92, 0.96, 0.97, 1)
    gl = nt.nodes.new('ShaderNodeBsdfGlossy'); gl.inputs['Roughness'].default_value = 0.0
    fr = nt.nodes.new('ShaderNodeFresnel'); fr.inputs['IOR'].default_value = 1.5
    mx = nt.nodes.new('ShaderNodeMixShader')
    # back faces of the pane would show total internal reflection (a dark circle): reflect on front faces only
    geo = nt.nodes.new('ShaderNodeNewGeometry')
    inv = nt.nodes.new('ShaderNodeMath'); inv.operation = 'SUBTRACT'; inv.inputs[0].default_value = 1.0
    nt.links.new(geo.outputs['Backfacing'], inv.inputs[1])
    mul = nt.nodes.new('ShaderNodeMath'); mul.operation = 'MULTIPLY'
    nt.links.new(fr.outputs['Fac'], mul.inputs[0]); nt.links.new(inv.outputs['Value'], mul.inputs[1])
    nt.links.new(mul.outputs['Value'], mx.inputs['Fac'])
    nt.links.new(tr.outputs['BSDF'], mx.inputs[1])
    nt.links.new(gl.outputs['BSDF'], mx.inputs[2])
    nt.links.new(mx.outputs['Shader'], out.inputs['Surface'])
    return m

def noise_mat(name, c1, c2, scale=6.0, rough=0.5):
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; p = nt.nodes['Principled BSDF']
    n = nt.nodes.new('ShaderNodeTexNoise'); n.inputs['Scale'].default_value = scale; n.inputs['Detail'].default_value = 8
    g = nt.nodes.new('ShaderNodeNewGeometry'); nt.links.new(g.outputs['Position'], n.inputs['Vector'])
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].color = (*c1, 1); ramp.color_ramp.elements[1].color = (*c2, 1)
    nt.links.new(n.outputs['Fac'], ramp.inputs['Fac']); nt.links.new(ramp.outputs['Color'], p.inputs['Base Color'])
    p.inputs['Roughness'].default_value = rough
    return m

def tile_mat(name, c1, c2, grout, w, h, rough=0.3):
    """Large-format porcelain: brick pattern in world space, slight tone variation per tile."""
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; p = nt.nodes['Principled BSDF']
    g = nt.nodes.new('ShaderNodeNewGeometry')
    mp = nt.nodes.new('ShaderNodeMapping'); mp.inputs['Scale'].default_value = (1.0 / w, 1.0 / h, 1.0)
    nt.links.new(g.outputs['Position'], mp.inputs['Vector'])
    br = nt.nodes.new('ShaderNodeTexBrick'); br.offset = 0.5; br.squash = 1.0
    br.inputs['Scale'].default_value = 1.0; br.inputs['Brick Width'].default_value = 1.0; br.inputs['Row Height'].default_value = 1.0
    br.inputs['Mortar Size'].default_value = 0.003 / min(w, h); br.inputs['Mortar Smooth'].default_value = 0.2
    br.inputs['Color1'].default_value = (*c1, 1); br.inputs['Color2'].default_value = (*c2, 1); br.inputs['Mortar'].default_value = (*grout, 1)
    nt.links.new(mp.outputs['Vector'], br.inputs['Vector'])
    n = nt.nodes.new('ShaderNodeTexNoise'); n.inputs['Scale'].default_value = 3.0; n.inputs['Detail'].default_value = 6
    nt.links.new(g.outputs['Position'], n.inputs['Vector'])
    mix = nt.nodes.new('ShaderNodeMix'); mix.data_type = 'RGBA'; mix.blend_type = 'OVERLAY'; mix.inputs['Factor'].default_value = 0.12
    nt.links.new(br.outputs['Color'], mix.inputs['A']); nt.links.new(n.outputs['Color'], mix.inputs['B'])
    nt.links.new(mix.outputs['Result'], p.inputs['Base Color'])
    rr = nt.nodes.new('ShaderNodeMapRange'); rr.inputs['To Min'].default_value = rough; rr.inputs['To Max'].default_value = 0.8
    nt.links.new(br.outputs['Fac'], rr.inputs['Value']); nt.links.new(rr.outputs['Result'], p.inputs['Roughness'])
    bump = nt.nodes.new('ShaderNodeBump'); bump.inputs['Strength'].default_value = 0.3; bump.invert = True
    nt.links.new(br.outputs['Fac'], bump.inputs['Height']); nt.links.new(bump.outputs['Normal'], p.inputs['Normal'])
    return m

M = {
    'greige': tile_mat('Greige porcelain 60x120', srgb('#9a9083'), srgb('#948a7d'), srgb('#82796d'), 1.2, 0.6, 0.28),
    'bathtile': tile_mat('Grey porcelain 60x120 (indicative)', srgb('#8d8d8b'), srgb('#878785'), srgb('#7a7a78'), 0.6, 1.2, 0.3),
    'baltile': tile_mat('Balcony tile', srgb('#9c9a96'), srgb('#96948f'), srgb('#85837e'), 0.6, 0.6, 0.6),
    'doorwood': mat('Light oak veneer (doors)', srgb('#c3a274'), 0.45),
    'asphalt': noise_mat('Asphalt', srgb('#4a4a4b'), srgb('#555556'), 30, 0.9),
    'block': mat('Neighbouring block render', srgb('#e8e5df'), 0.85),
    'blockglass': mat('Neighbour glazing', srgb('#3a4148'), 0.1, 0.3),
    'oak': tex_mat('Oak', f'{ROOT}/public/tex/hardwood2_diffuse.jpg', 0.8, f'{ROOT}/public/tex/hardwood2_roughness.jpg', f'{ROOT}/public/tex/hardwood2_bump.jpg', tint=(1.0, 0.86, 0.7)),
    'tile': noise_mat('Stone tile', srgb('#d8d3ca'), srgb('#c7c1b6'), 3.0, 0.35),
    'wall': mat('Plaster', srgb('#f1eee8'), 0.92),
    'ceiling': mat('Ceiling', srgb('#f7f6f3'), 0.95),
    'ext': mat('Charcoal render', srgb('#2b2d30'), 0.85),
    'white': mat('White render', srgb('#f4f2ee'), 0.8),
    'slab': mat('Slab edge', srgb('#55575b'), 0.8),
    'frame': mat('Black aluminium', srgb('#151617'), 0.35, 0.6),
    'glass': glass_mat(),
    'timber': mat('Timber-look cladding', srgb('#8f6440'), 0.55),
    'linen': noise_mat('Linen', srgb('#cfc6b8'), srgb('#c3b9aa'), 120, 0.95),
    'sage': noise_mat('Sage fabric', srgb('#6f7d72'), srgb('#647166'), 140, 0.95),
    'cream': noise_mat('Cream fabric', srgb('#e9e3d8'), srgb('#ddd6c9'), 140, 0.95),
    'walnut': mat('Walnut', srgb('#5a3d29'), 0.45),
    'oakfurn': mat('Oak furniture', srgb('#b08a62'), 0.5),
    'black': mat('Black metal', srgb('#1c1c1c'), 0.4, 0.8),
    'brass': mat('Brushed brass', srgb('#b79a5b'), 0.3, 1.0),
    'stone': mat('Travertine', srgb('#d9cdb8'), 0.35),
    'ceramic': mat('Ceramic', srgb('#f6f5f2'), 0.15),
    'kitchen': mat('Matte warm white', srgb('#ebe7e0'), 0.55),
    'rug': noise_mat('Wool rug', srgb('#d6cbb8'), srgb('#c8bca6'), 60, 1.0),
    'mirror': mat('Mirror', (0.9, 0.9, 0.9), 0.02, 1.0),
    'lampshade': mat('Lampshade', srgb('#f3ead9'), 0.9, emit=srgb('#ffd7a3'), emit_str=6.0),
    'leaf': noise_mat('Leaves', srgb('#3f5a35'), srgb('#56713f'), 12, 0.7),
    'pot': mat('Terracotta', srgb('#a8826a'), 0.8),
    'grass': tex_mat('Grass', f'{ROOT}/public/tex/grass.jpg', 0.5),
    'olive': mat('Olive leaf', srgb('#6a7652'), 0.55),
    'leafdark': mat('Indoor leaf', srgb('#3d5a33'), 0.45),
    'earth': noise_mat('Distant ground', srgb('#a39b8d'), srgb('#8f887b'), 0.05, 0.9),
    'paving': noise_mat('Paving', srgb('#b9b1a3'), srgb('#a9a194'), 4, 0.8),
    'tv': mat('TV', (0.01, 0.01, 0.012), 0.15),
    'chrome': mat('Chrome', (0.85, 0.85, 0.86), 0.1, 1.0),
    'steel': mat('Brushed stainless', srgb('#b4b6b8'), 0.3, 1.0),
    'headfab': noise_mat('Upholstery', srgb('#a89f93'), srgb('#9d9488'), 160, 0.95),
    'sheet': noise_mat('Cotton sheet', srgb('#f1ede6'), srgb('#e6e1d8'), 220, 0.9),
    'shutter': mat('Shutter box', srgb('#2b2c2e'), 0.5, 0.3),
    'radiator': mat('Black radiator', srgb('#1b1b1c'), 0.35, 0.2),
    'soffit': mat('Balcony soffit', srgb('#e9e7e2'), 0.85),
    'soil': noise_mat('Soil', srgb('#3a2c22'), srgb('#2c2119'), 20, 1.0),
}

# ---------------------------------------------------------------- geometry helpers
def P(x, z, y=0.0):
    return Vector((x, -z, BASE + y))

def box(name, x0, x1, z0, z1, y0, y1, m, bevel=0.0, parent=None):
    """Axis-aligned box from plan extents (x, z) and heights above the level-1 floor."""
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bm.to_mesh(me); bm.free()
    ob = bpy.data.objects.new(name, me)
    ob.location = Vector(((x0 + x1) / 2, -(z0 + z1) / 2, BASE + (y0 + y1) / 2))
    ob.scale = (abs(x1 - x0), abs(z1 - z0), abs(y1 - y0))
    ob.data.materials.append(M[m] if isinstance(m, str) else m)
    scene.collection.objects.link(ob)
    if bevel > 0:
        bpy.context.view_layer.objects.active = ob
        ob.select_set(True)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        md = ob.modifiers.new('bevel', 'BEVEL'); md.width = bevel; md.segments = 3; md.limit_method = 'ANGLE'
        ob.select_set(False)
        for f in ob.data.polygons: f.use_smooth = True
    return ob

def cyl(name, x, z, r, y0, y1, m, verts=32):
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=r, depth=y1 - y0, location=P(x, z, (y0 + y1) / 2))
    ob = bpy.context.active_object; ob.name = name
    ob.data.materials.append(M[m]); bpy.ops.object.shade_smooth()
    return ob

def sphere(name, x, z, y, r, m, sz=(1, 1, 1)):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r, location=P(x, z, y), segments=24, ring_count=12)
    ob = bpy.context.active_object; ob.name = name; ob.scale = sz
    ob.data.materials.append(M[m]); bpy.ops.object.shade_smooth()
    return ob

def wall(x0, z0, x1, z1, doors=(), t=WT, m='wall', h=H, leaves=True, side=-1, hinge=0):
    """Wall along a plan line with door openings (centre along the wall, width). Lintel above 2.1 m."""
    horiz = abs(z1 - z0) < 1e-6
    a, b = (x0, x1) if horiz else (z0, z1)
    if a > b: a, b = b, a
    cuts = sorted((c - w / 2, c + w / 2) for c, w in doors)
    s = a - t / 2
    segs = []
    for c0, c1 in cuts:
        segs.append((s, c0, 0, h)); segs.append((c0, c1, 2.1, h)); s = c1
    segs.append((s, b + t / 2, 0, h))
    for c0, c1 in cuts:
        cw, ft = 0.06, t + 0.03
        if horiz:
            for a_, b_ in ((c0 - cw, c0), (c1, c1 + cw)): box('door_frame', a_, b_, z0 - ft / 2, z0 + ft / 2, 0, 2.1 + cw, 'doorwood')
            box('door_frame', c0, c1, z0 - ft / 2, z0 + ft / 2, 2.1, 2.1 + cw, 'doorwood')
            if leaves:
                hx = c0 if hinge == 0 else c1 - 0.04
                zz = (z0 - t / 2 - (c1 - c0), z0 - t / 2) if side < 0 else (z0 + t / 2, z0 + t / 2 + (c1 - c0))
                box('door_leaf', hx, hx + 0.04, zz[0], zz[1], 0.01, 2.08, 'doorwood')
        else:
            for a_, b_ in ((c0 - cw, c0), (c1, c1 + cw)): box('door_frame', x0 - ft / 2, x0 + ft / 2, a_, b_, 0, 2.1 + cw, 'doorwood')
            box('door_frame', x0 - ft / 2, x0 + ft / 2, c0, c1, 2.1, 2.1 + cw, 'doorwood')
            if leaves:
                hz = c0 if hinge == 0 else c1 - 0.04
                xx = (x0 - t / 2 - (c1 - c0), x0 - t / 2) if side < 0 else (x0 + t / 2, x0 + t / 2 + (c1 - c0))
                box('door_leaf', xx[0], xx[1], hz, hz + 0.04, 0.01, 2.08, 'doorwood')
    for s0, s1, y0, y1 in segs:
        if s1 - s0 < 0.01: continue
        if horiz: box('wall', s0, s1, z0 - t / 2, z0 + t / 2, y0, y1, m)
        else: box('wall', x0 - t / 2, x0 + t / 2, s0, s1, y0, y1, m)

# ---------------------------------------------------------------- structure
rooms = PLAN['units'][0]['rooms']
for r in rooms:
    x0, z0, x1, z1 = r['rect']
    floor_m = 'greige'  # same large greige porcelain throughout, as filmed
    box(f"floor_{r['type']}", x0, x1, z0, z1, -0.02, 0.0, floor_m)
# slab under everything + ceiling over the flat
fx = [p[0] for p in PLAN['footprint']]; fz = [p[1] for p in PLAN['footprint']]
box('slab', min(fx), max(fx), min(fz), max(fz), -SLAB, -0.02, 'slab')
box('ceiling', min(fx), max(fx), min(fz), max(fz), H, H + SLAB, 'ceiling')
for c in PLAN['core']:
    box('core', c[0], c[2], c[1], c[3], 0, H, 'wall')

# interior walls and doors, read off the first-floor plan sheet (PDF page 3, 1/100)
wall(4.69, 0.12, 4.69, 3.46, doors=[(2.9, 0.8)], hinge=1)                 # room 1 | hall (door into room 1)
wall(0.12, 3.46, 5.66, 3.46, doors=[(5.1, 0.8)], side=1, hinge=1)         # room 1 | bedroom 2, bedroom 2 door from the hall
wall(4.69, 2.31, 6.81, 2.31, doors=[(5.1, 0.8)])                          # bath | hall (door into the bath)
wall(5.66, 3.46, 5.66, 6.85)                                               # bedroom 2 | living
wall(5.66, 3.98, 6.81, 3.98, doors=[(6.2, 0.86)], hinge=1)                # hall | living
wall(6.81, 4.04, 10.39, 4.04, doors=[(9.6, 1.0)], leaves=False)           # stair landing | living (front door)
wall(10.39, 4.04, 12.7, 4.04, doors=[(10.95, 0.75)])                      # wc | living
wall(10.39, 2.77, 10.39, 4.04); wall(10.39, 2.77, 12.59, 2.77); wall(12.7, 1.45, 12.7, 4.04)
wall(12.7, 1.45, 15.24, 1.45)                                              # kitchen | lightwell
box('hall_bulkhead', 4.69, 6.81, 2.31, 3.98, 2.42, H, 'ceiling')           # dropped gypsum ceiling in the hall, as filmed

# exterior walls: solid, with the openings the plan draws (thin double lines), each a two-panel black slider
# under a roller-shutter box, as in the footage
SHEAD = 2.42
def slider(horiz, c, o0, o1):
    L = o1 - o0; fr = 0.06; pw = L / 2 + 0.03
    def B(name, a0, a1, d0, d1, y0, y1, m):
        if horiz: box(name, a0, a1, c + d0, c + d1, y0, y1, m)
        else: box(name, c + d0, c + d1, a0, a1, y0, y1, m)
    for (a0, a1, y0, y1) in [(o0, o1, SHEAD - fr, SHEAD), (o0, o1, 0, 0.03), (o0, o0 + fr, 0, SHEAD), (o1 - fr, o1, 0, SHEAD)]:
        B('frame', a0, a1, -0.07, 0.07, y0, y1, 'frame')
    for k, (p0, d) in enumerate([(o0 + fr, -0.025), (o1 - fr - pw, 0.025)]):
        p1 = p0 + pw - (fr if k == 0 else -fr) * 0 
        B('glass', p0 + 0.04, p1 - 0.04, d - 0.008, d + 0.008, 0.07, SHEAD - fr - 0.04, 'glass')
        for (a0, a1, y0, y1) in [(p0, p0 + 0.045, 0.03, SHEAD - fr), (p1 - 0.045, p1, 0.03, SHEAD - fr), (p0, p1, 0.03, 0.075), (p0, p1, SHEAD - fr - 0.045, SHEAD - fr)]:
            B('frame', a0, a1, d - 0.02, d + 0.02, y0, y1, 'frame')
    B('shutter_box', o0 - 0.05, o1 + 0.05, -ET / 2 + 0.02, ET / 2 + 0.04, SHEAD, H, 'shutter')

def ext_wall(horiz, c, a, b, openings=()):
    s0 = a - ET / 2
    for o0, o1 in sorted(openings):
        if horiz: box('ext', s0, o0, c - ET / 2, c + ET / 2, 0, H, 'wall')
        else: box('ext', c - ET / 2, c + ET / 2, s0, o0, 0, H, 'wall')
        slider(horiz, c, o0, o1); s0 = o1
    if horiz: box('ext', s0, b + ET / 2, c - ET / 2, c + ET / 2, 0, H, 'wall')
    else: box('ext', c - ET / 2, c + ET / 2, s0, b + ET / 2, 0, H, 'wall')

ext_wall(True, 0.0, 0.0, 15.36)                                         # north: solid
ext_wall(False, 15.36, 0.0, 7.27)                                       # east: solid
ext_wall(True, 7.27, 6.35, 15.36, [(7.22, 10.68), (12.53, 14.55)])      # living/dining onto the 13 m2 balcony
ext_wall(False, 6.35, 6.85, 7.27)
ext_wall(True, 6.85, 0.0, 6.35, [(4.27, 5.62)])                         # bedroom 2 onto the 3 m2 balcony
ext_wall(False, 0.0, 0.0, 6.85, [(0.64, 3.0), (3.64, 6.64)])            # both bedrooms onto the 15 m2 west balcony

# black panel radiators, low on solid walls (as filmed)
for (x0, x1, z0, z1) in [(3.0, 4.0, 0.13, 0.2), (5.55, 5.6, 5.3, 6.3), (7.4, 8.6, 4.1, 4.17), (15.17, 15.24, 4.2, 5.0), (0.13, 0.2, 7.0, 7.0)][:4]:
    box('radiator', x0, x1, z0, z1, 0.15, 0.75, 'radiator', 0.005)

# balconies as drawn on the plan: thin lines = frameless glass balustrade, thick lines = solid walls
SOFFIT = {0: 'soffit', 1: 'ext', 2: 'ext'}   # west soffit white (footage IMG_3717), south ones charcoal (IMG_3719)
for i, r in enumerate(PLAN['balconies']):
    x0, z0, x1, z1 = r
    box('balcony', x0, x1, z0, z1, -SLAB, 0.0, 'slab')
    box('balcony_deck', x0, x1, z0, z1, -0.01, 0.0, 'baltile')
    box('soffit', x0, x1, z0, z1, H, H + SLAB, SOFFIT[i])
def rail(x0, z0, x1, z1):
    if abs(z1 - z0) < 1e-6: box('rail', x0, x1, z0 - 0.01, z0 + 0.01, 0.0, 1.05, 'glass'); box('rail_shoe', x0, x1, z0 - 0.03, z0 + 0.03, 0.0, 0.06, 'frame')
    else: box('rail', x0 - 0.01, x0 + 0.01, z0, z1, 0.0, 1.05, 'glass'); box('rail_shoe', x0 - 0.03, x0 + 0.03, z0, z1, 0.0, 0.06, 'frame')
# west balcony (15 m2): glass on the west edge, closed by the building wall at the north end, planter at the south end
rail(-1.96, 0.12, -1.96, 6.87)
box('balc_wall_n', -2.0, 0.0, -0.12, 0.12, 0.0, H, 'ext')
# small balcony (3 m2) off bedroom 2: glass on the west and south edges, solid wall on its east side
rail(4.27, 6.85, 4.27, 8.43); rail(4.27, 8.43, 6.29, 8.43)
# south balcony (13 m2): glass along the south edge, solid side walls at both ends (thick on the plan)
box('balc_wall_w', 6.29, 6.52, 6.85, 8.89, 0.0, H, 'ext')
box('balc_wall_e', 14.55, 14.78, 7.27, 8.89, 0.0, H, 'ext')
rail(6.52, 8.89, 14.55, 8.89)
box('fascia_w', -1.96 - 0.12, -1.96, 0.12, 6.85, -SLAB, 0.75, 'timber')
# planter at the south end of the west balcony, drawn on the plan and seen in the footage
box('planter', -1.97, 1.1, 6.87, 7.5, -SLAB, 0.62, 'white', 0.01)
box('planter_soil', -1.9, 1.03, 6.94, 7.43, 0.55, 0.6, 'soil')


# outside: the garden as drawn on the ground-floor sheet, seen from the windows
def ground(name, x0, x1, z0, z1, m):
    me = bpy.data.meshes.new(name); bm = bmesh.new()
    for v in [(x0, -z0, 0), (x1, -z0, 0), (x1, -z1, 0), (x0, -z1, 0)]: bm.verts.new(v)
    bm.faces.new(bm.verts); bm.to_mesh(me); bm.free()
    ob = bpy.data.objects.new(name, me); ob.data.materials.append(M[m]); scene.collection.objects.link(ob)
ground('far', -3000, 3000, -3000, 3000, 'earth')
ground('street', -80, 90, -40, 60, 'paving')
bpy.data.objects['street'].location.z = 0.005
ground('road', -80, 90, 19.8, 26.8, 'asphalt'); bpy.data.objects['road'].location.z = 0.01
def block(x0, x1, z0, z1, floors, seed):
    rnd = random.Random(seed); fh = 3.1
    for k in range(floors):
        y = k * fh
        box('nb_slab', x0 - 1.2, x1 + 1.2, z0 - 1.6, z1, y + fh - 0.25 - BASE, y + fh - BASE, 'block') if k < floors - 1 else None
        box('nb_wall', x0, x1, z0, z1, y - BASE, y + fh - BASE, 'block')
        for wx in range(int((x1 - x0) // 3.2)):
            gx = x0 + 0.6 + wx * 3.2
            box('nb_win', gx, gx + 2.2, z0 - 0.02, z0, y + 0.1 - BASE, y + 2.4 - BASE, 'blockglass')
        box('nb_rail', x0 - 1.2, x1 + 1.2, z0 - 1.62, z0 - 1.58, y + fh - BASE, y + fh + 0.9 - BASE, 'glass') if k < floors - 1 else None
    box('nb_parapet', x0, x1, z0, z1, floors * fh - BASE, floors * fh + 0.9 - BASE, 'block')
import random

plot = BP['site']['plot']
me = bpy.data.meshes.new('garden'); bm = bmesh.new()
vs = [bm.verts.new((x, -z, 0.01)) for x, z in plot]; bm.faces.new(vs); bm.to_mesh(me); bm.free()
g = bpy.data.objects.new('garden', me); g.data.materials.append(M['grass']); scene.collection.objects.link(g)
trees = [(-4.6, 9.1), (-2.3, 8.8), (-0.5, 9.3), (-3.1, 10.9), (0.6, 11.1), (-4.6, 12.4), (-2.4, 12.6), (-0.4, 12.7), (2.0, 12.8), (4.5, 12.9), (7.0, 13.0), (9.35, 13.2), (11.05, 14.5), (11.05, 15.9), (11.05, 17.9), (15.1, 9.2), (15.1, 11.0), (15.1, 12.8), (15.1, 14.3), (15.1, 16.3), (15.1, 18.0)]
import random
def foliage(loc, r, sz, count, mname, w, l, seed):
    """A crown of individual leaves scattered through an ellipsoid (denser towards the outside)."""
    rnd = random.Random(seed)
    me = bpy.data.meshes.new('crown'); bm = bmesh.new()
    for _ in range(count):
        while True:
            v = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-1, 1)))
            if 0.35 < v.length <= 1.0: break
        c = Vector((v.x * r * sz[0], v.y * r * sz[1], v.z * r * sz[2]))
        q = Vector((rnd.gauss(0, 1), rnd.gauss(0, 1), rnd.gauss(0, 1))).to_track_quat('Z', 'Y')
        s_ = rnd.uniform(0.7, 1.3)
        pts = [(-w / 2, 0, 0), (0, l / 2, w * 0.15), (w / 2, 0, 0), (0, -l / 2, w * 0.1)]
        vs = [bm.verts.new(c + q @ Vector((px * s_, py * s_, pz * s_))) for px, py, pz in pts]
        bm.faces.new(vs)
    bm.to_mesh(me); bm.free()
    ob = bpy.data.objects.new('crown', me); ob.location = loc; ob.data.materials.append(M[mname])
    scene.collection.objects.link(ob)
    return ob

for i, (x, z) in enumerate(trees):
    h = 2.0 + 0.4 * math.sin(i * 2.1)
    bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=0.1, depth=h, location=(x, -z, h / 2))
    bpy.context.active_object.data.materials.append(M['walnut'])
    for k in range(3):
        a = k * 2.1 + i
        foliage((x + 0.5 * math.cos(a), -z + 0.5 * math.sin(a), h + 0.25 * math.sin(a * 2)), 0.8, (1, 1, 0.7), 2600, 'olive', 0.03, 0.09, i * 7 + k)

for j, x in enumerate([-1.6, -0.6, 0.4]):
    foliage((x, -7.18, BASE + 0.85), 0.35, (1.3, 0.7, 0.7), 260, 'leafdark', 0.05, 0.12, 900 + j)
# the real view: frames from the site footage on large planes beyond the street (west and south)
def plate(img, cx, cz, yaw_deg, width, y0):
    im = bpy.data.images.load(img); ar = im.size[1] / im.size[0]
    m = bpy.data.materials.new('plate_' + os.path.basename(img)); m.use_nodes = True
    nt = m.node_tree; nt.nodes.clear()
    o = nt.nodes.new('ShaderNodeOutputMaterial'); e = nt.nodes.new('ShaderNodeEmission'); t = nt.nodes.new('ShaderNodeTexImage'); t.image = im
    e.inputs['Strength'].default_value = 1.0
    nt.links.new(t.outputs['Color'], e.inputs['Color']); nt.links.new(e.outputs['Emission'], o.inputs['Surface'])
    bpy.ops.mesh.primitive_plane_add(size=1, location=(cx, -cz, y0 + width * ar / 2))
    p = bpy.context.active_object; p.scale = (width, width * ar, 1)
    p.rotation_euler = (math.radians(90), 0, math.radians(yaw_deg)); p.data.materials.append(m)
    p.visible_shadow = False; p.visible_diffuse = False; p.visible_glossy = True
    return p
PLATES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'plates')
# real 3D surroundings seen in the footage: white 3-4 storey blocks with balconies, street trees, parked vans, a hill
M['winlit'] = mat('Lit window', srgb('#ffd9a0'), 0.3, emit=srgb('#ffc880'), emit_str=3.0)
M['van'] = mat('Parked van', srgb('#e6e8ea'), 0.4)
def wrap_group(fn, pivot, deg):
    before = set(scene.objects); fn()
    new = [o for o in scene.objects if o not in before]
    em = bpy.data.objects.new('grp', None); scene.collection.objects.link(em); em.location = (pivot[0], -pivot[1], 0)
    bpy.context.view_layer.update()
    for o in new:
        o.parent = em
        o.matrix_parent_inverse = em.matrix_world.inverted()
    em.rotation_euler = (0, 0, math.radians(deg))
def street_row(specs, seed):
    rnd = random.Random(seed)
    for (x0, x1, z0, z1, fl) in specs:
        block(x0, x1, z0, z1, fl, seed + int(x0))
        for k in range(fl):
            for wx in range(int((x1 - x0) // 3.2)):
                if rnd.random() < 0.08:
                    gx = x0 + 0.6 + wx * 3.2
                    box('nb_lit', gx + 0.1, gx + 2.1, z0 - 0.03, z0 - 0.01, k * 3.1 + 0.2 - BASE, k * 3.1 + 2.3 - BASE, 'winlit')
        for tx in [x0 + 2, (x0 + x1) / 2, x1 - 2]:
            h = 3.2
            bpy.ops.mesh.primitive_cylinder_add(vertices=6, radius=0.12, depth=h, location=(tx, -(z0 - 6.5), h / 2))
            bpy.context.active_object.data.materials.append(M['walnut'])
            foliage((tx, -(z0 - 6.5), h + 1.3), 2.2, (1, 1, 0.8), 1600, 'olive', 0.09, 0.26, int(tx * 10) + seed)
street_row([(-45, -22, 50, 62, 3), (-8, 12, 54, 66, 4), (34, 52, 50, 62, 3), (70, 95, 54, 66, 4)], 11)
def west_row():
    street_row([(-10, 12, 50, 62, 3), (34, 56, 54, 66, 4), (-50, -25, 52, 64, 3), (76, 100, 52, 64, 4)], 23)
wrap_group(west_row, (0, 0), -90)
ground('west_road', -27.5, -20.0, -80, 90, 'asphalt'); bpy.data.objects['west_road'].location.z = 0.01
for (vx, vz, ax) in [(10.0, 22.2, 0), (-1.0, 21.8, 0), (-24.2, 4.0, 1), (-24.0, 15.0, 1)]:
    lx, lz = (5.2, 2.0) if not ax else (2.0, 5.2)
    box('van', vx, vx + lx, vz, vz + lz, 0.35 - BASE, 2.3 - BASE, 'van', 0.15)
    box('van_glass', vx + 0.1, vx + lx - 0.1, vz + 0.05, vz + lz - 0.05, 1.5 - BASE, 1.9 - BASE, 'blockglass')
hm = mat('Hill haze', srgb('#4d5a6e'), 1.0)
hme = bpy.data.meshes.new('hill'); hb = bmesh.new()
N = 60; top = []
for i in range(N + 1):
    ang = math.radians(-40 + 150 * i / N)
    prof = 190 + 55 * math.sin(i * 0.37) + 35 * math.sin(i * 0.91 + 1) + (130 * math.sin((i - 30) / 22 * math.pi) if 30 < i < 52 else 0)
    R = 1500
    x = 8 + R * math.cos(ang); z = 8 + R * math.sin(ang)
    top.append((hb.verts.new((x, -z, prof)), hb.verts.new((x, -z, -5))))
for i in range(N):
    hb.faces.new((top[i][1], top[i + 1][1], top[i + 1][0], top[i][0]))
hb.to_mesh(hme); hb.free()
ho = bpy.data.objects.new('hill', hme); ho.data.materials.append(hm); scene.collection.objects.link(ho)
ho.visible_shadow = False

# ---------------------------------------------------------------- furniture (as on the furnished sheet)
def sofa(x0, x1, zback, zfront, m='sage'):
    d = zfront - zback; s = 1 if d > 0 else -1; d = abs(d)
    zb, zf = (zback, zfront) if s > 0 else (zfront, zback)
    box('sofa_base', x0, x1, zb, zf, 0.08, 0.42, m, 0.04)
    back = (zback, zback + 0.22 * s)
    box('sofa_back', x0, x1, min(back), max(back), 0.08, 0.82, m, 0.06)
    for ax in (x0, x1 - 0.2):
        box('sofa_arm', ax, ax + 0.2, zb, zf, 0.08, 0.62, m, 0.05)
    n = 3
    for k in range(n):
        a = x0 + 0.2 + k * (x1 - x0 - 0.4) / n
        b = a + (x1 - x0 - 0.4) / n - 0.02
        cz = (zback + 0.22 * s, zfront)
        box('cushion', a, b, min(cz), max(cz), 0.42, 0.56, m, 0.06)
    for ax in (x0 + 0.1, x1 - 0.1):
        for zz in (zb + 0.08, zf - 0.08):
            box('leg', ax - 0.02, ax + 0.02, zz - 0.02, zz + 0.02, 0, 0.08, 'black')

def armchair(cx, cz, face, m='cream'):
    # face = +1 seat looks south, -1 north
    box('chair_seat', cx - 0.4, cx + 0.4, cz - 0.4, cz + 0.4, 0.1, 0.45, m, 0.05)
    bz = cz - 0.4 * face
    box('chair_back', cx - 0.4, cx + 0.4, min(bz, bz + 0.18 * face), max(bz, bz + 0.18 * face), 0.1, 0.85, m, 0.06)
    for ax in (cx - 0.4, cx + 0.28):
        box('chair_arm', ax, ax + 0.12, cz - 0.4, cz + 0.4, 0.1, 0.62, m, 0.04)

def table(x0, x1, z0, z1, h, top='oakfurn', leg='black', t=0.04):
    box('table_top', x0, x1, z0, z1, h - t, h, top, 0.01)
    for ax in (x0 + 0.06, x1 - 0.09):
        for zz in (z0 + 0.06, z1 - 0.09):
            box('table_leg', ax, ax + 0.03, zz, zz + 0.03, 0, h - t, leg)

def dining_chair(cx, cz, face):
    box('dchair_seat', cx - 0.22, cx + 0.22, cz - 0.22, cz + 0.22, 0.44, 0.48, 'walnut', 0.01)
    bz = cz - 0.2 * face
    box('dchair_back', cx - 0.22, cx + 0.22, min(bz, bz - 0.03 * face), max(bz, bz - 0.03 * face), 0.48, 0.85, 'walnut', 0.01)
    for ax in (cx - 0.2, cx + 0.18):
        for zz in (cz - 0.2, cz + 0.18):
            box('dchair_leg', ax, ax + 0.02, zz, zz + 0.02, 0, 0.44, 'black')

def dining_chair_x(cx, cz, face):
    box('dchair_seat', cx - 0.22, cx + 0.22, cz - 0.22, cz + 0.22, 0.44, 0.48, 'walnut', 0.01)
    bx = cx - 0.2 * face
    box('dchair_back', min(bx, bx - 0.03 * face), max(bx, bx - 0.03 * face), cz - 0.22, cz + 0.22, 0.48, 0.85, 'walnut', 0.01)
    for ax in (cx - 0.2, cx + 0.18):
        for zz in (cz - 0.2, cz + 0.18):
            box('dchair_leg', ax, ax + 0.02, zz, zz + 0.02, 0, 0.44, 'black')

WRINKLE = bpy.data.textures.new('wrinkle', 'CLOUDS'); WRINKLE.noise_scale = 0.28; WRINKLE.noise_depth = 2
def soft(name, x0, x1, z0, z1, y0, y1, m, bevel=0.05, subs=2, wrinkle=0.0, rot=0.0):
    """Upholstered / padded volume: bevelled box, subdivided, optionally with soft wrinkles."""
    ob = box(name, x0, x1, z0, z1, y0, y1, m)
    bpy.context.view_layer.objects.active = ob; ob.select_set(True)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True); ob.select_set(False)
    md = ob.modifiers.new('bev', 'BEVEL'); md.width = bevel; md.segments = 5; md.limit_method = 'NONE'
    sm = ob.modifiers.new('sub', 'SUBSURF'); sm.levels = subs; sm.render_levels = subs + 1
    if wrinkle:
        d = ob.modifiers.new('wr', 'DISPLACE'); d.texture = WRINKLE; d.texture_coords = 'GLOBAL'; d.strength = wrinkle; d.mid_level = 0.5
    for f in ob.data.polygons: f.use_smooth = True
    if rot: ob.rotation_euler.z = rot
    return ob

def lathe(name, pts, x, z, y, m, subs=1, steps=56, scale=1.0):
    """Turned object (basin, bowl): profile points (radius, height) spun around the vertical axis."""
    me = bpy.data.meshes.new(name); bm = bmesh.new()
    vs = [bm.verts.new((r * scale, 0, h * scale)) for r, h in pts]
    es = [bm.edges.new((vs[i], vs[i + 1])) for i in range(len(vs) - 1)]
    bmesh.ops.spin(bm, geom=vs + es, cent=(0, 0, 0), axis=(0, 0, 1), angle=2 * math.pi, steps=steps, use_merge=True)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me); bm.free()
    ob = bpy.data.objects.new(name, me); ob.location = P(x, z, y); ob.data.materials.append(M[m]); scene.collection.objects.link(ob)
    for f in me.polygons: f.use_smooth = True
    if subs: ob.modifiers.new('sub', 'SUBSURF').levels = subs
    return ob

def tube(name, pts_xyz, r, m):
    """Pipe along a smooth path (taps). Points are plan-space (x, z, height)."""
    cu = bpy.data.curves.new(name, 'CURVE'); cu.dimensions = '3D'; cu.bevel_depth = r; cu.bevel_resolution = 4; cu.resolution_u = 12
    sp = cu.splines.new('BEZIER'); sp.bezier_points.add(len(pts_xyz) - 1)
    for bp, (x, z, h) in zip(sp.bezier_points, pts_xyz):
        v = P(x, z, h); bp.co = v; bp.handle_left_type = bp.handle_right_type = 'AUTO'
    ob = bpy.data.objects.new(name, cu); ob.data.materials.append(M[m]); scene.collection.objects.link(ob)
    return ob

def bed(cx, zhead, w, l, face=1, m='linen'):
    """Platform bed with upholstered headboard, padded mattress, duvet with soft wrinkles, folded sheet and pillows."""
    zf = zhead + l * face
    zb, ze = min(zhead, zf), max(zhead, zf)
    soft('bed_frame', cx - w / 2, cx + w / 2, zb + 0.03, ze, 0.10, 0.30, 'oakfurn', 0.03, 1)
    box('bed_foot_shadow', cx - w / 2 + 0.06, cx + w / 2 - 0.06, zb + 0.09, ze - 0.06, 0.0, 0.1, 'black')
    hz = (zhead, zhead - 0.09 * face)
    soft('headboard', cx - w / 2 - 0.06, cx + w / 2 + 0.06, min(hz), max(hz), 0.25, 1.05, 'headfab', 0.035, 2)
    soft('mattress', cx - w / 2 + 0.015, cx + w / 2 - 0.015, zb + 0.05, ze - 0.02, 0.30, 0.52, 'sheet', 0.06, 2)
    dz = (zhead + 0.62 * face, zf + 0.03 * face)
    soft('duvet', cx - w / 2 - 0.05, cx + w / 2 + 0.05, min(dz), max(dz), 0.40, 0.64, m, 0.07, 3, wrinkle=0.022)
    fz = (zhead + 0.50 * face, zhead + 0.72 * face)
    soft('sheet_fold', cx - w / 2 - 0.045, cx + w / 2 + 0.045, min(fz), max(fz), 0.48, 0.66, 'sheet', 0.05, 2, wrinkle=0.012)
    n = 2 if w > 1.2 else 1
    pw = (w - 0.14) / n
    for k in range(n):
        a = cx - w / 2 + 0.07 + k * pw
        pz = (zhead + 0.07 * face, zhead + 0.50 * face)
        soft('pillow', a + 0.02, a + pw - 0.02, min(pz), max(pz), 0.52, 0.72, 'cream', 0.07, 3, wrinkle=0.014, rot=math.radians(2 if k else -2))

def lamp(x, z, y=0.6):
    cyl('lamp_base', x, z, 0.08, y, y + 0.25, 'ceramic')
    cyl('lamp_shade', x, z, 0.16, y + 0.25, y + 0.5, 'lampshade')

def plant(x, z, h=1.3):
    cyl('pot', x, z, 0.22, 0, 0.4, 'pot')
    cyl('soil', x, z, 0.2, 0.36, 0.38, 'walnut')
    for k in range(3):
        a = k * 2.1
        cyl('stem', x + 0.05 * math.cos(a), z + 0.05 * math.sin(a), 0.012, 0.38, 0.4 + h * (0.7 + 0.1 * k), 'walnut', 8)
    foliage(P(x, z, 0.4 + h * 0.75), 0.38, (1, 1, 1.4), 170, 'leafdark', 0.11, 0.24, 3)

# living (sofa back to the balcony glazing, armchairs either side, low table), as drawn
ASSETS = os.environ.get('NIMFON_ASSETS') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets')
def glb(name, cx, cz, yaw, width=None, height=None):
    """Import a glTF model (Khronos sample assets, CC-BY/CC0), fit it to a width or height, stand it on the floor."""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=f'{ASSETS}/{name}.glb')
    new = [o for o in bpy.data.objects if o not in before]
    root = bpy.data.objects.new(name, None); scene.collection.objects.link(root)
    for o in new:
        if o.parent is None: o.parent = root
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in new if o.type == 'MESH' for c in o.bound_box]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    k = (width / (mx.x - mn.x)) if width else (height / (mx.z - mn.z)) if height else 1.0
    for o in new:
        if o.parent is root: o.location -= Vector(((mn.x + mx.x) / 2, (mn.y + mx.y) / 2, mn.z))
    root.scale = (k, k, k); root.rotation_euler = (0, 0, math.radians(yaw)); root.location = P(cx, cz, 0.0)
    return root

# living, as drawn: sofa with its back to the balcony glazing, an armchair either side of a low table, TV on the core wall
box('rug', 6.9, 9.9, 4.85, 6.55, 0.0, 0.012, 'rug')
sofa(7.25, 9.1, 7.08, 6.2)  # straight 3-seat sofa where the plan draws it
for _c in (glb('SheenChair', 6.55, 5.55, 90, width=0.8), glb('SheenChair', 9.8, 5.55, -90, width=0.8)):
    for o in _c.children_recursive:
        if o.type == 'MESH' and o.data.materials and 'fabric' in (o.data.materials[0].name.lower() + 'fabric'):
            for i, m_ in enumerate(o.data.materials):
                if m_ and ('wood' not in m_.name.lower() and 'leg' not in m_.name.lower() and 'metal' not in m_.name.lower()): o.data.materials[i] = M['cream']
table(7.6, 8.7, 5.25, 5.85, 0.38, top='walnut', leg='walnut')
box('tv_unit', 7.2, 9.3, 4.12, 4.5, 0.0, 0.5, 'walnut', 0.01)
box('tv', 7.6, 8.9, 4.15, 4.2, 0.95, 1.7, 'tv')
# (no pot plant: not on the plan, and it clipped the wall)
# dining (6 seats) + sideboard on the east wall, kitchen open to it
table(11.95, 13.75, 5.37, 6.24, 0.75)
for x in (12.3, 12.85, 13.4):
    dining_chair(x, 5.12, 1); dining_chair(x, 6.49, -1)
dining_chair_x(11.7, 5.8, 1); dining_chair_x(14.0, 5.8, -1)
box('sideboard', 14.75, 15.2, 5.0, 6.9, 0.0, 0.8, 'walnut', 0.01)
for x in (12.55, 13.15):
    cyl('pendant_cord', x, 5.8, 0.006, 1.6, H, 'black', 8)
    cyl('pendant', x, 5.8, 0.18, 1.45, 1.6, 'lampshade')
# kitchen: L counter on the north and east walls, wall units, sink + hob
box('counter_n', 12.8, 15.2, 1.5, 2.1, 0.0, 0.88, 'kitchen', 0.005)
box('counter_e', 14.6, 15.2, 2.1, 3.9, 0.0, 0.88, 'kitchen', 0.005)
box('worktop_n', 12.78, 15.22, 1.48, 2.12, 0.88, 0.92, 'stone')
wt_e = box('worktop_e', 14.58, 15.22, 2.1, 3.92, 0.88, 0.92, 'stone')
box('upper_n', 12.8, 15.2, 1.5, 1.85, 1.5, 2.3, 'kitchen', 0.005)
# single-bowl undermount sink (plan: east run, 45 x 50 cm), gooseneck mixer at the back
cut = box('sink_cut', 14.70, 15.12, 2.42, 2.88, 0.84, 0.95, 'black')
bm_ = wt_e.modifiers.new('sinkhole', 'BOOLEAN'); bm_.operation = 'DIFFERENCE'; bm_.object = cut; bm_.solver = 'EXACT'
cut.hide_render = True; cut.display_type = 'WIRE'
bowl = box('sink_bowl', 14.69, 15.13, 2.41, 2.89, 0.50, 0.885, 'steel')
bowl.data.polygons[0].select = False
import bmesh as _bm
_b = _bm.new(); _b.from_mesh(bowl.data); _b.faces.ensure_lookup_table()
top = max(_b.faces, key=lambda f: f.calc_center_median().z); _bm.ops.delete(_b, geom=[top], context='FACES_ONLY'); _b.to_mesh(bowl.data); _b.free()
so_ = bowl.modifiers.new('wall', 'SOLIDIFY'); so_.thickness = 0.012; so_.offset = 1
bv_ = bowl.modifiers.new('bev', 'BEVEL'); bv_.width = 0.02; bv_.segments = 3
box('sink_rim', 14.675, 15.145, 2.395, 2.905, 0.885, 0.893, 'steel', 0.004)
cyl('drain', 14.91, 2.65, 0.03, 0.502, 0.506, 'black', 24)
tube('tap_kitchen', [(15.13, 2.65, 0.89), (15.13, 2.65, 1.10), (15.09, 2.65, 1.26), (14.99, 2.65, 1.27), (14.93, 2.65, 1.14)], 0.011, 'chrome')
cyl('tap_base', 15.13, 2.65, 0.022, 0.89, 0.93, 'chrome', 24)
# bedroom 1: double bed head on the north wall, wardrobe on the east wall
bed(1.8, 0.22, 1.6, 2.05, 1)
for x in (0.65, 2.95):
    box('nightstand', x - 0.22, x + 0.22, 0.25, 0.65, 0.0, 0.5, 'walnut', 0.01); lamp(x, 0.45, 0.5)
box('wardrobe1', 4.0, 4.6, 0.25, 2.4, 0.0, 2.4, 'kitchen', 0.005)
box('rug1', 0.9, 2.7, 1.2, 3.0, 0.0, 0.012, 'rug')
# bedroom 2: two single beds, heads on the south wall, wardrobe along the north wall
bed(1.75, 6.75, 0.9, 2.0, -1, 'sage'); bed(3.65, 6.75, 0.9, 2.0, -1, 'sage')
box('nightstand2', 2.48, 2.92, 6.3, 6.7, 0.0, 0.5, 'walnut', 0.01); lamp(2.7, 6.5, 0.5)
box('wardrobe2', 0.3, 4.6, 3.55, 4.15, 0.0, 2.4, 'kitchen', 0.005)
# bath: vanity + mirror, shower with glass screen, wc
box('vanity', 4.85, 5.85, 0.2, 0.7, 0.45, 0.85, 'walnut', 0.01)
VESSEL = [(0.0, 0.0), (0.07, 0.0), (0.13, 0.03), (0.19, 0.09), (0.215, 0.15), (0.212, 0.158), (0.20, 0.158), (0.19, 0.14), (0.15, 0.07), (0.07, 0.045), (0.0, 0.045)]
lathe('vessel_basin', VESSEL, 5.35, 0.46, 0.85, 'ceramic', 2)
tube('tap_bath', [(5.35, 0.18, 1.00), (5.35, 0.24, 1.00), (5.35, 0.36, 1.00), (5.35, 0.42, 0.96)], 0.012, 'chrome')
box('tap_plate', 5.31, 5.39, 0.18, 0.2, 0.96, 1.04, 'chrome', 0.004)
box('mirror', 4.95, 5.75, 0.17, 0.19, 1.1, 1.9, 'mirror')
box('shower_tray', 5.95, 6.75, 0.15, 1.15, 0.0, 0.04, 'stone')
box('shower_glass', 5.93, 5.95, 0.15, 1.15, 0.04, 2.1, 'glass')
box('wc', 6.25, 6.75, 1.4, 1.9, 0.0, 0.42, 'ceramic', 0.08)
box('bath_wall_tile', 4.75, 6.75, 0.15, 0.17, 0.0, 2.4, 'bathtile')
box('shower_wall_tile', 6.73, 6.75, 0.15, 2.25, 0.0, 2.4, 'bathtile')
# wc room
box('wc2', 11.8, 12.3, 2.85, 3.35, 0.0, 0.42, 'ceramic', 0.08)
box('basin2_shelf', 10.45, 10.95, 2.85, 3.3, 0.76, 0.80, 'ceramic', 0.01)
lathe('vessel_basin2', VESSEL, 10.70, 3.08, 0.80, 'ceramic', 2, scale=0.8)
tube('tap_wc', [(10.70, 2.80, 1.00), (10.70, 2.86, 1.00), (10.70, 2.97, 1.00), (10.70, 3.02, 0.96)], 0.011, 'chrome')

# ---------------------------------------------------------------- light
world = bpy.data.worlds.new('World'); scene.world = world
world.use_nodes = True
nt = world.node_tree; bg = nt.nodes['Background']
sky = nt.nodes.new('ShaderNodeTexSky')
try:
    sky.sky_type = 'NISHITA'
except Exception:
    pass
# blue hour, as in the footage: sun just below the western horizon, interior downlights on
for k, v in (('sun_elevation', math.radians(-1.5)), ('sun_rotation', math.radians(250)), ('altitude', 50.0), ('air_density', 1.2), ('dust_density', 1.0)):
    if hasattr(sky, k): setattr(sky, k, v)
if hasattr(sky, 'sun_disc'): sky.sun_disc = False
nt.links.new(sky.outputs['Color'], bg.inputs['Color'])
bg.inputs['Strength'].default_value = arg('--sky', 6.0, cast=float)
DL = mat('Downlight', (1, 1, 1), 0.3, emit=(1.0, 0.78, 0.55), emit_str=40.0)
def downlight(x, z, y=H, w=60):
    l = bpy.data.lights.new('downlight', 'SPOT'); l.energy = w; l.color = (1.0, 0.8, 0.6)
    l.spot_size = math.radians(110); l.spot_blend = 0.6; l.shadow_soft_size = 0.04
    o = bpy.data.objects.new('downlight', l); o.location = P(x, z, y - 0.03); scene.collection.objects.link(o)
    bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=0.045, depth=0.01, location=P(x, z, y - 0.004))
    bpy.context.active_object.data.materials.append(DL)
def grid(x0, x1, z0, z1, step=1.5, y=H, w=60):
    nx = max(1, round((x1 - x0) / step)); nz = max(1, round((z1 - z0) / step))
    for i in range(nx):
        for j in range(nz):
            downlight(x0 + (i + 0.5) * (x1 - x0) / nx, z0 + (j + 0.5) * (z1 - z0) / nz, y, w)
grid(0.12, 4.69, 0.12, 3.46); grid(0.12, 5.66, 3.46, 6.85)
grid(4.69, 6.81, 0.12, 2.31, 1.2, w=40); grid(4.69, 6.81, 2.31, 3.98, 1.0, 2.42, 40)
grid(5.66, 12.0, 4.04, 7.27, 1.6); grid(12.7, 15.24, 1.45, 4.04, 1.3); grid(10.39, 12.59, 2.77, 4.04, 2.0, w=30)
for r in PLAN['balconies']:
    x0, z0, x1, z1 = r
    grid(x0, x1, z0, z1, 2.2, H, 30)
# faint bounce so corners are not black
for r in rooms:
    x0, z0, x1, z1 = r['rect']
    if (x1 - x0) * (z1 - z0) < 1.5: continue
    l = bpy.data.lights.new('fill', 'AREA'); l.shape = 'RECTANGLE'; l.size = (x1 - x0) * 0.8; l.size_y = (z1 - z0) * 0.8
    l.energy = 1.2 * (x1 - x0) * (z1 - z0); l.color = (1.0, 0.85, 0.7)
    o = bpy.data.objects.new('fill', l); o.location = P((x0 + x1) / 2, (z0 + z1) / 2, 0.05); o.rotation_euler = (math.pi, 0, 0); scene.collection.objects.link(o)
    o.visible_camera = False

# ---------------------------------------------------------------- camera: one slow move per room, joined with dissolves later
SHOTS = [  # start pos, end pos, start look, end look (plan x, z); eye height 1.6 m
    ((10.1, 4.45), (9.2, 4.6), (8.6, 7.3), (6.6, 7.0)),       # living room from the front door
    ((6.2, 4.8), (7.2, 5.0), (14.5, 6.2), (14.6, 3.2)),       # across the living room to dining and kitchen
    ((11.0, 6.9), (11.7, 6.6), (14.8, 2.3), (14.6, 3.1)),     # dining and kitchen
    ((9.0, 5.7), (9.0, 6.85), (9.7, 14.0), (8.3, 14.0)),      # out through the slider to the south balcony
    ((4.4, 3.2), (4.1, 2.95), (0.0, 2.2), (0.2, 0.9)),        # bedroom 1, towards the west slider
    ((5.1, 3.1), (5.1, 2.7), (5.2, 0.2), (5.7, 0.3)),        # bathroom from its door
    ((4.9, 3.95), (4.5, 4.45), (0.4, 6.3), (0.3, 5.2)),        # bedroom 2
]
FPS = arg('--fps', 12, cast=int)
SHOT_S = arg('--shot-seconds', 5.0, cast=float)
N = int(round(FPS * SHOT_S))
frames_total = N * len(SHOTS) - 1
cam_d = bpy.data.cameras.new('Camera'); cam_d.lens = 20; cam_d.sensor_width = 36; cam_d.clip_start = 0.05; cam_d.clip_end = 10000
cam_d.dof.use_dof = True; cam_d.dof.aperture_fstop = 4.0; cam_d.dof.focus_object = None
cam_d.lens = 22
cam = bpy.data.objects.new('Camera', cam_d); scene.collection.objects.link(cam); scene.camera = cam
target = bpy.data.objects.new('Target', None); scene.collection.objects.link(target)
cam_d.dof.focus_object = target
tc = cam.constraints.new('TRACK_TO'); tc.target = target; tc.track_axis = 'TRACK_NEGATIVE_Z'; tc.up_axis = 'UP_Y'
def lerp(a, b, t): return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
for k, (p0, p1, q0, q1) in enumerate(SHOTS):
    for j in range(N):
        t = j / (N - 1); t = t * t * (3 - 2 * t)
        p = lerp(p0, p1, t); q = lerp(q0, q1, t)
        f = k * N + j + 1
        cam.location = P(p[0], p[1], 1.6); cam.keyframe_insert('location', frame=f)
        target.location = P(q[0], q[1], 1.4); target.keyframe_insert('location', frame=f)
for ob in (cam, target):
    for fc in ob.animation_data.action.fcurves if hasattr(ob.animation_data.action, 'fcurves') else []:
        for kp in fc.keyframe_points: kp.interpolation = 'CONSTANT'

# ---------------------------------------------------------------- render settings
scene.render.engine = 'CYCLES'
scene.cycles.device = 'CPU'
scene.cycles.samples = arg('--samples', 48, cast=int)
scene.cycles.use_denoising = True
scene.cycles.denoiser = 'OPENIMAGEDENOISE'
scene.cycles.max_bounces = 6; scene.cycles.diffuse_bounces = 3; scene.cycles.glossy_bounces = 2; scene.cycles.transparent_max_bounces = 8
scene.cycles.caustics_reflective = False; scene.cycles.caustics_refractive = False
scene.cycles.blur_glossy = 1.0
scene.render.use_persistent_data = True
res = arg('--res', [1280, 720], 2, int)
scene.render.resolution_x, scene.render.resolution_y = res
scene.render.resolution_percentage = 100
scene.render.fps = FPS
try:
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.look = 'AgX - Medium High Contrast'
except Exception:
    scene.view_settings.view_transform = 'Filmic'
scene.view_settings.exposure = arg('--exposure', -0.4, cast=float)
scene.frame_start = 1
scene.frame_end = frames_total + 1
scene.render.use_overwrite = False; scene.render.use_placeholder = True
out = arg('--out', '/home/claude/blender/out')
os.makedirs(out, exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=f'{out}/nimfon17_level1.blend')
print('FRAMES', frames_total + 1)

stills = arg('--stills', '')
if stills:
    for f in [int(v) for v in stills.split(',')]:
        scene.frame_set(f)
        scene.render.filepath = f'{out}/still_{f:04d}.png'
        bpy.ops.render.render(write_still=True)
