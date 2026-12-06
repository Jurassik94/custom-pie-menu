"""Install 1.1.1 over 1.1.0 in a temporary profile, retaining all menu data."""
import json
from pathlib import Path
import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[1]
assert Path(bpy.utils.user_resource('CONFIG')).resolve().is_relative_to(ROOT / 'tests')
assert Path(bpy.utils.user_resource('SCRIPTS')).resolve().is_relative_to(ROOT / 'tests')
bpy.ops.preferences.addon_install(filepath=str(ROOT / 'CustomPieMenu-1.1.0.zip'))
addon_utils.enable('custom_pie_menu', default_set=True)
import custom_pie_menu as cpm
assert cpm.bl_info['version'] == (1, 1, 0)
cpm.initialize()
prefs = cpm.preferences()
menu = prefs.menus[0]
menu.name = 'Existing 1.1 menu'
menu.key = 'F7'
cpm.sector_settings(menu, 'W').distance = 177
cpm.sector_settings(menu, 'W').opacity = 0.42
item = menu.items[0]
item.custom_icon, item.custom_icon_name = cpm.assets.import_icon(cpm.assets.ASSETS / 'arrow_N.png')
next(i for i in menu.items if i.kind == 'SCRIPT').script = 'context.scene["preserved_patch"] = True\n'
before = [cpm.serialize_menu(m) for m in prefs.menus]
bpy.ops.cpm.save_configuration()
bpy.ops.preferences.addon_install(filepath=str(ROOT / 'CustomPieMenu-1.1.1.zip'))
addon_utils.enable('custom_pie_menu', default_set=True)
import custom_pie_menu as updated
assert updated.bl_info['version'] == (1, 1, 1)
updated.initialize()
prefs = updated.preferences()
assert [updated.serialize_menu(m) for m in prefs.menus] == before
assert all(kmi.properties.hold_key == kmi.type for km, kmi in updated._keymaps)
assert updated.assets.icon_path(prefs.menus[0].items[0].custom_icon).exists()
assert bpy.ops.cpm.fold_sections(expanded=False) == {'FINISHED'}
assert all(not getattr(prefs, f) for f, _, _ in updated.FOLD_SECTIONS)
bpy.ops.cpm.save_configuration()
print('PASS: 1.1.0 -> 1.1.1 preserves exact menus, icons, styling, scripts and shortcuts')
print('PASS: upgraded shortcuts use hold mode; compact-panel state saves correctly')
