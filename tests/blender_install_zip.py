"""Validate installation from the delivered ZIP inside an isolated Blender profile."""
from pathlib import Path
import bpy
import addon_utils

root = Path(__file__).resolve().parents[1]
scripts = Path(bpy.utils.user_resource('SCRIPTS')).resolve()
assert scripts.is_relative_to(root / 'tests'), 'Installation test requires an isolated script directory'
result = bpy.ops.preferences.addon_install(filepath=str(root / 'CustomPieMenu-1.1.1.zip'))
assert result == {'FINISHED'}
addon_utils.enable('custom_pie_menu', default_set=True)
import custom_pie_menu as cpm
assert Path(cpm.__file__).resolve().is_relative_to(scripts)
cpm.initialize()
assert len(cpm.preferences().menus) == 2
assert len(cpm._keymaps) == 1
assert cpm.icon_id('EMPTY_ARROWS') == 'EMPTY_ARROWS'
print('PASS: delivered ZIP installs and enables:', bpy.app.version_string)
