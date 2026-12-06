"""New visual settings, portable icons, button capture and layout behavior."""
import base64
import json
import sys
from pathlib import Path
import bpy
import addon_utils

ROOT = Path(__file__).resolve().parents[1]
assert Path(bpy.utils.user_resource('CONFIG')).resolve().is_relative_to(ROOT / 'tests')
sys.path.insert(0, str(ROOT))
addon_utils.enable('custom_pie_menu', default_set=True)
import custom_pie_menu as cpm
from custom_pie_menu import assets, styled
from custom_pie_menu.wheel_layout import build_groups, fit_groups, hit_test
cpm.initialize()
prefs = cpm.preferences()
menu = prefs.menus[0]
assert prefs.schema_version == cpm.SCHEMA_VERSION
assert len(menu.sectors) == 8
assert 'renderer' not in cpm.serialize_menu(menu)
west = cpm.sector_settings(menu, 'W')
east = cpm.sector_settings(menu, 'E')
west.distance, west.color, west.opacity = 157, (0.12, 0.5, 0.7), 0.35
assert east.distance == 90 and east.opacity > 0.9
print('PASS: independent appearance for all eight sectors')

# The original image can disappear; the embedded payload remains sufficient.
button = menu.items[0]
source = assets.ASSETS / 'arrow_NE.png'
result = bpy.ops.cpm.import_icon(filepath=str(source), menu_id=menu.uid, item_id=button.uid)
assert result == {'FINISHED'}
assert assets.decode_png(button.custom_icon).startswith(assets.PNG_SIGNATURE)
managed = assets.icon_path(button.custom_icon)
assert managed.exists() and managed.parent.name == 'icons'
managed.unlink()
assert assets.icon_path(button.custom_icon).exists()
print('PASS: custom icons are normalized, embedded and restored from preferences')

document = {'format': 'custom_pie_menu', 'version': 2, 'menus': [cpm.serialize_menu(m) for m in prefs.menus]}
cpm.validate_document(document)
old_uid = menu.uid
cpm.append_menus(prefs, document['menus'])
copy = prefs.menus[2]
assert copy.uid != old_uid
copy_west = cpm.sector_settings(copy, 'W')
assert copy_west.distance == 157 and abs(copy_west.opacity - 0.35) < 0.0001
assert copy.items[0].custom_icon == button.custom_icon
assert copy.palette == menu.palette
print('PASS: duplication/export/import preserve visuals and embedded images')

legacy = json.loads(json.dumps(document))
legacy['version'] = 1
for m in legacy['menus']:
    m.pop('sectors')
    m['renderer'] = 'NATIVE'  # pre-1.4 exports: native menus import with theme colors
    for item in m['items']:
        item.pop('custom_icon')
        item.pop('custom_icon_name')
cpm.append_menus(prefs, cpm.validate_document(legacy))
assert len(prefs.menus[-1].sectors) == 8
assert all(m.palette == 'THEME' for m in prefs.menus[-len(legacy['menus']):])
print('PASS: old JSON exports import with new style defaults')

bad = json.loads(json.dumps(document))
bad['menus'][0]['sectors'][0]['opacity'] = 2
try:
    cpm.validate_document(bad)
except ValueError:
    pass
else:
    raise AssertionError('Invalid opacity accepted')
try:
    assets.decode_png(base64.b64encode(b'not png').decode())
except ValueError:
    pass
else:
    raise AssertionError('Invalid icon accepted')
print('PASS: invalid styles and embedded icons rejected')

# Build actual Blender OperatorProperties, matching context.button_operator's type.
kc = bpy.context.window_manager.keyconfigs.addon
km = kc.keymaps.new(name='CPM capture test', space_type='EMPTY')
kmi = km.keymap_items.new('mesh.primitive_cube_add', 'NONE', 'PRESS')
kmi.properties.size = 3.5
kmi.properties.location = (1, 2, 3)
identifier, label, arguments = cpm.capture_button_operator(kmi.properties)
assert identifier == 'mesh.primitive_cube_add'
assert json.loads(arguments)['size'] == 3.5
result = bpy.ops.cpm.add_from_button(operator_id=identifier, properties_json=arguments,
                                   button_label=label, target_menu=old_uid, direction='NE')
assert result == {'FINISHED'}
new_button = cpm.selected_item(cpm.selected_menu())
assert new_button.direction == 'NE'
identifier, op, kwargs = cpm.operator_properties(new_button)
op('EXEC_DEFAULT', **kwargs)
assert tuple(bpy.context.object.location) == (1, 2, 3)
assert abs(bpy.context.object.dimensions.x - 3.5) < 0.0001
km.keymap_items.remove(kmi)
kc.keymaps.remove(km)
print('PASS: right-click capture retains operator ID, values and vector arguments')

# Pure layout: changing only W must leave E fixed, and hitboxes follow W.
sample = {'uid': 'button', 'name': 'Command', 'kind': 'OPERATOR', 'inline': False,
          'has_icon': True, 'icon_only': False, 'enabled': True}
sectors = [{'direction': d, 'distance': r, 'opacity': 1, 'items': [{**sample, 'uid': d}]}
           for d, r in [('W', 100), ('E', 100)]]
groups = build_groups(sectors, (500, 400), 1, 1, True, lambda s: len(s) * 7)
east_rect = groups[1]['rect']
west_rect = groups[0]['rect']
sectors[0]['distance'] = 200
shifted = build_groups(sectors, (500, 400), 1, 1, True, lambda s: len(s) * 7)
assert shifted[1]['rect'] == east_rect
assert shifted[0]['rect'][0] == west_rect[0] - 100
b = shifted[0]['buttons'][0]
assert hit_test(shifted, (b['rect'][0] + 5, b['rect'][1] + 5))['uid'] == 'W'
center, fit = fit_groups(shifted, (500, 400), 250, 160)
assert fit < 1
for group in shifted:
    x, y, w, h = group['rect']
    assert x >= 11.999 and y >= 11.999 and x + w <= 238.001 and y + h <= 148.001
print('PASS: sector distance, matching hitboxes and whole-wheel screen fitting')

prefs.active_menu = 0
menu = prefs.menus[0]
menu.edit_direction = 'W'
assert bpy.ops.cpm.reset_sector() == {'FINISHED'}
assert west.distance == 90 and west.opacity > 0.9
assert bpy.ops.cpm.save_configuration() == {'FINISHED'}
snapshot = assets.data_directory() / 'configuration.json'
assert snapshot.exists()
saved = json.loads(snapshot.read_text(encoding='utf-8'))
assert saved['version'] == 3 and saved['menus'][0]['items'][0]['custom_icon']
print('PASS: reset and persistent JSON snapshot include embedded icons')
addon_utils.disable('custom_pie_menu', default_set=False)
assert styled.close_all not in bpy.app.handlers.load_pre
assert not cpm._keymaps
print('ALL VISUAL UPDATE CHECKS PASSED', bpy.app.version_string)
