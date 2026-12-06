"""Create a saved v1.0 profile using the preserved release archive."""
import json
from pathlib import Path
import bpy
import addon_utils

root = Path(__file__).resolve().parents[1]
config = Path(bpy.utils.user_resource('CONFIG')).resolve()
assert config.is_relative_to(root / 'tests' / 'upgrade_profiles')
assert bpy.ops.preferences.addon_install(filepath=str(root / 'CustomPieMenu-1.0.0.zip')) == {'FINISHED'}
addon_utils.enable('custom_pie_menu', default_set=True)
import custom_pie_menu as cpm
assert cpm.bl_info['version'] == (1, 0, 0)
cpm.initialize()
prefs = cpm.preferences()
prefs.menus[0].name = 'Мои сохранённые команды'
prefs.menus[0].key = 'F9'
prefs.menus[0].alt = True
script = next(i for i in prefs.menus[0].items if i.kind == 'SCRIPT')
script.script = 'context.scene["upgrade_preserved"] = "Привет"\n'
bpy.ops.cpm.menu_edit(action='ADD')
extra = cpm.selected_menu()
extra.name = 'Моё третье меню'
extra.uid = 'test-custom-persistent-menu-id'
cpm.add_button(extra, 'Cube size 3', 'N', 'mesh.primitive_cube_add', {'size': 3})
expected = [cpm.serialize_menu(menu) for menu in prefs.menus]
(config / 'expected_v1.json').write_text(json.dumps(expected, ensure_ascii=False), encoding='utf-8')
bpy.ops.wm.save_userpref()
print('PASS: prepared saved version 1.0 profile with custom menus, script and shortcut')
