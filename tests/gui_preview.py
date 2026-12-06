"""Load source in a disposable Blender window, without saving user preferences."""
import os
import sys
from pathlib import Path
import bpy
import addon_utils

root = Path(__file__).resolve().parents[1]
profile = root / 'tests' / 'gui_profile'
profile.mkdir(exist_ok=True)
bpy.context.preferences.use_preferences_save = False
os.environ['BLENDER_USER_CONFIG'] = str(profile)
assert Path(bpy.utils.user_resource('CONFIG')).resolve() == profile.resolve()
if 'custom_pie_menu' in sys.modules:
    addon_utils.disable('custom_pie_menu', default_set=False)
for name in list(sys.modules):
    if name == 'custom_pie_menu' or name.startswith('custom_pie_menu.'):
        del sys.modules[name]
sys.path.insert(0, str(root))
addon_utils.enable('custom_pie_menu', default_set=True)
import custom_pie_menu as cpm
cpm.initialize()
prefs = cpm.preferences()
start = len(prefs.menus)
cpm.create_demo(prefs)
prefs.active_menu = start
menu = prefs.menus[start]
menu.name = 'Custom Pie 1.1'
menu.ctrl = menu.shift = menu.alt = menu.oskey = False
menu.key = 'F8'
menu.boxed = True
for direction, color, distance, alpha in [
    ('W', (0.03, 0.15, 0.32), 145, 0.95),
    ('E', (0.25, 0.055, 0.12), 110, 0.8),
    ('N', (0.045, 0.18, 0.11), 125, 1.0),
    ('S', (0.15, 0.08, 0.28), 100, 0.9),
]:
    sector = cpm.sector_settings(menu, direction)
    sector.color, sector.distance, sector.opacity = color, distance, alpha
item = next(i for i in menu.items if i.direction == 'SW')
item.custom_icon, item.custom_icon_name = cpm.assets.import_icon(cpm.assets.ASSETS / 'arrow_NE.png')
menu.edit_direction = 'W'
bpy.context.area.type = 'VIEW_3D'
bpy.context.area.spaces.active.show_region_ui = True
print('UI preview ready: F8 opens the new wheel')
