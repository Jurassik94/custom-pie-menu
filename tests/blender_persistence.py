"""Run in a second process using the profile from blender_integration.py."""
import sys
from pathlib import Path
import bpy
import addon_utils

root = Path(__file__).resolve().parents[1]
assert Path(bpy.utils.user_resource('CONFIG')).resolve().is_relative_to(root / 'tests')
sys.path.insert(0, str(root))
addon_utils.enable('custom_pie_menu', default_set=False)
import custom_pie_menu as cpm
cpm.initialize()
prefs = cpm.preferences()
assert len(prefs.menus) == 4
assert prefs.menus[0].name == 'Persistence test'
assert len(cpm._keymaps) == 1
assert any(i.script == 'context.scene["persisted"] = True\n'
           for i in prefs.menus[0].items if i.kind == 'SCRIPT')
print('PASS: menus, scripts and shortcut survive a full Blender restart', bpy.app.version_string)
