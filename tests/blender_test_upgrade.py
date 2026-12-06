"""Install 1.1 over an enabled 1.0 and compare all previously persisted data."""
import json
from pathlib import Path
import bpy
import addon_utils

root = Path(__file__).resolve().parents[1]
config = Path(bpy.utils.user_resource('CONFIG')).resolve()
assert config.is_relative_to(root / 'tests' / 'upgrade_profiles')
expected = json.loads((config / 'expected_v1.json').read_text(encoding='utf-8'))
assert bpy.ops.preferences.addon_install(filepath=str(root / 'CustomPieMenu-1.1.0.zip')) == {'FINISHED'}
addon_utils.enable('custom_pie_menu', default_set=True)
import custom_pie_menu as cpm
assert cpm.bl_info['version'] == (1, 1, 0)
cpm.initialize()
prefs = cpm.preferences()
assert len(prefs.menus) == len(expected)
for before, after in zip(expected, prefs.menus):
    data = cpm.serialize_menu(after)
    for key, value in before.items():
        if key == 'items':
            assert len(value) == len(data[key])
            for old_item, new_item in zip(value, data[key]):
                for field, old_value in old_item.items():
                    assert new_item[field] == old_value, (field, old_value, new_item[field])
        else:
            assert data[key] == value, (key, value, data[key])
    assert len(after.sectors) == 8
assert prefs.schema_version == 2
assert list((config / 'custom_pie_menu').glob('before-1.1-*.json'))
print('PASS: installing 1.1 over 1.0 preserves every old field, ID, script, shortcut and submenu')
print('PASS: migration adds eight sector styles and creates a recovery backup')

menu = prefs.menus[0]
item = menu.items[0]
assert bpy.ops.cpm.import_icon(filepath=str(cpm.assets.ASSETS / 'arrow_N.png'), menu_id=menu.uid, item_id=item.uid) == {'FINISHED'}
encoded = item.custom_icon
cpm.sector_settings(menu, 'W').distance = 234
bpy.ops.cpm.save_configuration()
assert bpy.ops.preferences.addon_install(filepath=str(root / 'CustomPieMenu-1.1.0.zip')) == {'FINISHED'}
addon_utils.enable('custom_pie_menu', default_set=True)
import custom_pie_menu as updated
updated.initialize()
prefs = updated.preferences()
assert prefs.menus[0].items[0].custom_icon == encoded
assert updated.sector_settings(prefs.menus[0], 'W').distance == 234
assert updated.assets.icon_path(encoded).exists()
print('PASS: reinstall also preserves embedded images, managed PNG files and new styling')
