import bpy, sys
bpy.ops.wm.open_mainfile(filepath='/home/claude/blender/anim/nimfon17_level1.blend')
sc = bpy.context.scene
sc.render.filepath = '/home/claude/blender/anim/frames/f_'
sc.render.image_settings.file_format = 'PNG'
sc.render.use_overwrite = False; sc.render.use_placeholder = True
bpy.ops.render.render(animation=True)
print('DONE')
