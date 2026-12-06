"""Run inside Blender with --background --factory-startup --python this_file."""
import json
import sys
from pathlib import Path

import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[1]
config = Path(bpy.utils.user_resource('CONFIG')).resolve()
assert config.is_relative_to(ROOT / 'tests'), 'Tests must use an isolated BLENDER_USER_CONFIG directory'
sys.path.insert(0, str(ROOT))
addon_utils.enable('custom_pie_menu', default_set=True)
import custom_pie_menu as cpm


def check(condition, message):
    assert condition, message
    print('PASS:', message, flush=True)


cpm.initialize()
prefs = cpm.preferences()
check(prefs is not None and len(prefs.menus) == 2, 'registration and example menus')
check(all(i.icon == 'NONE' or cpm.icon_id(i.icon) == i.icon
          for m in prefs.menus for i in m.items), 'all example icons exist in this Blender version')
check(len(cpm._keymaps) == 1, 'default shortcut installed')
first = prefs.menus[0]
first_id = first.uid
first.hotkey_enabled = False
check(len(cpm._keymaps) == 0, 'disabling a shortcut removes it')
first.hotkey_enabled = True
first.key = 'F6'
check(len(cpm._keymaps) == 1 and cpm._keymaps[0][1].type == 'F6', 'shortcut rebuild does not duplicate bindings')
first.key = 'NOT_A_KEY'
check(len(cpm._keymaps) == 0, 'invalid shortcut is ignored safely')
first.key = 'Q'

prefs.active_menu = 0
check(bpy.ops.cpm.menu_edit(action='DUPLICATE') == {'FINISHED'}, 'duplicate menu')
copy = cpm.selected_menu()
check(copy.uid != first_id and not copy.hotkey_enabled, 'duplicate gets new ID and no conflicting shortcut')
check(set(i.uid for i in first.items).isdisjoint(i.uid for i in copy.items), 'duplicate buttons get new IDs')
check(bpy.ops.cpm.menu_edit(action='REMOVE') == {'FINISHED'}, 'remove menu')
check(len(prefs.menus) == 2, 'menu removal preserves other menus')

prefs.active_menu = 0
first = prefs.menus[0]
first.edit_direction = 'SE'
bpy.ops.cpm.item_edit(action='ADD')
item = cpm.selected_item(first)
check(item.direction == 'SE', 'new button uses wheel selection')
item.name = 'Integration script'
item.kind = 'SCRIPT'
item.script = "context.scene['cpm_test'] = 42\nbpy.ops.mesh.primitive_cube_add(size=3)\n"
item_id = item.uid
check(bpy.ops.cpm.validate_button() == {'FINISHED'}, 'script syntax validation')
count = len(bpy.data.objects)
check(bpy.ops.cpm.run_script(menu_id=first_id, item_id=item_id) == {'FINISHED'}, 'execute custom script')
check(bpy.context.scene['cpm_test'] == 42 and len(bpy.data.objects) == count + 1,
      'script receives Blender context and changes the scene')
item.script = 'def invalid(:'
try:
    result = bpy.ops.cpm.validate_button()
except RuntimeError:
    result = {'CANCELLED'}
check(result == {'CANCELLED'}, 'invalid script is reported without execution')
item.script = 'context.scene["persisted"] = True\n'
item.enabled = False
try:
    result = bpy.ops.cpm.run_script(menu_id=first_id, item_id=item_id)
except RuntimeError:
    result = {'CANCELLED'}
check(result == {'CANCELLED'}, 'disabled scripts cannot execute')
item.enabled = True

# Operators are validated without execution, using real Blender property types.
item.kind = 'OPERATOR'
item.operator_id = 'bpy.ops.mesh.primitive_cube_add'
item.properties_json = '{"size": 2.5, "location": [1, 2, 3]}'
check(bpy.ops.cpm.validate_button() == {'FINISHED'}, 'native operator and vector properties validated')
identifier, op, kwargs = cpm.operator_properties(item)
op('EXEC_DEFAULT', **kwargs)
check(tuple(bpy.context.object.location) == (1, 2, 3), 'native operator properties execute correctly')
item.properties_json = '{"made_up_property": 1}'
try:
    cpm.operator_properties(item)
except ValueError:
    pass
else:
    raise AssertionError('Invalid properties should be rejected')
check(True, 'unknown operator property is rejected')
item.operator_id = '__import__("os").system'
try:
    cpm.operator_properties(item)
except ValueError:
    pass
else:
    raise AssertionError('Operator IDs must not be evaluated')
check(True, 'operator IDs are parsed without eval')
item.operator_id = 'mesh.primitive_cube_add'
item.properties_json = '{}'
item.kind = 'SCRIPT'

# Native enum flags use sets, while JSON exports remain portable arrays.
item.kind = 'OPERATOR'
item.operator_id = 'object.modifier_add'
item.properties_json = '{"type": "BEVEL"}'
check(bpy.ops.cpm.validate_button() == {'FINISHED'}, 'operator enum properties validated')
item.kind = 'SCRIPT'

# Text drafts are applied to preferences rather than depending on .blend texts.
text = cpm.script_text(item, first)
check(text.as_string() == item.script, 'script editor draft starts with saved script')
text.write('# draft\n')
check(cpm.script_text(item, first) == text and text.as_string() != item.script,
      'reopening a script preserves unapplied draft edits')
area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
with bpy.context.temp_override(area=area):
    check(bpy.ops.cpm.edit_script() == {'FINISHED'}, 'script editor opens a native Text Editor')
check(area.type == 'TEXT_EDITOR' and area.spaces.active.text == text, 'script draft is selected in Text Editor')
text.clear()
text.write('context.scene["persisted"] = True\n')
with bpy.context.temp_override(area=area):
    check(bpy.ops.cpm.apply_script() == {'FINISHED'}, 'Text Editor applies code to the correct button')
check(item.script == text.as_string(), 'applied script is stored in preferences')
area.type = 'VIEW_3D'

# Include submenu references and ensure imported IDs are remapped together.
outdir = ROOT / 'tests' / 'output' / (str(bpy.app.version[0]) + '.' + str(bpy.app.version[1]))
outdir.mkdir(parents=True, exist_ok=True)
export = outdir / 'menus.json'
check(bpy.ops.cpm.export_menus(filepath=str(export)) == {'FINISHED'}, 'JSON export')
document = json.loads(export.read_text(encoding='utf-8'))
cpm.validate_document(document)
old_ids = {m.uid for m in prefs.menus}
check(bpy.ops.cpm.import_menus(filepath=str(export)) == {'FINISHED'}, 'JSON import')
check(len(prefs.menus) == 4, 'import appends without replacing existing menus')
imported = list(prefs.menus)[2:]
check(not old_ids.intersection(m.uid for m in imported), 'import gets fresh menu IDs')
check(all(not m.hotkey_enabled for m in imported), 'import disables conflicting shortcuts')
sub = next(i for i in imported[0].items if i.kind == 'SUBMENU')
check(sub.submenu_id == imported[1].uid, 'import remaps internal submenu references')

bad = outdir / 'bad.json'
document['menus'][0]['scale'] = 'bad'
bad.write_text(json.dumps(document), encoding='utf-8')
try:
    result = bpy.ops.cpm.import_menus(filepath=str(bad))
except RuntimeError:
    result = {'CANCELLED'}
check(result == {'CANCELLED'} and len(prefs.menus) == 4, 'invalid import leaves menus unchanged')

# Confirm duplication remaps a self-referencing submenu as well.
prefs.active_menu = 0
self_button = cpm.add_button(prefs.menus[0], 'Self', 'S', kind='SUBMENU', submenu_id=first_id)
bpy.ops.cpm.menu_edit(action='DUPLICATE')
duplicate = cpm.selected_menu()
check(next(i for i in duplicate.items if i.name == 'Self').submenu_id == duplicate.uid,
      'duplicate remaps self references')
bpy.ops.cpm.menu_edit(action='REMOVE')

# Actual popup interaction is covered separately by a foreground UI check.
check(cpm.icon_id('VERTEXSEL') == 'VERTEXSEL' and cpm.icon_id('MISSING_ICON') == 'NONE',
      'icon IDs fall back safely across Blender versions')
prefs.menus[0].name = 'Persistence test'
check(bpy.ops.cpm.save_configuration() == {'FINISHED'}, 'save preferences to isolated test profile')

addon_utils.disable('custom_pie_menu', default_set=False)
check(not cpm._keymaps, 'disable cleans up shortcuts')
addon_utils.enable('custom_pie_menu', default_set=False)
cpm.initialize()
check(cpm.preferences().menus[0].name == 'Persistence test', 'disable and enable preserve preferences')
check(len(cpm._keymaps) == 1, 're-enable restores shortcuts once')
print('ALL INTEGRATION CHECKS PASSED:', bpy.app.version_string, flush=True)
