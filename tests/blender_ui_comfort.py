"""Editor comfort features: unsaved marker, argument fields, script drafts applied on save,
sidebar subpanels, the wheel preview and the recording state of the Record button."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[1]
assert Path(bpy.utils.user_resource('CONFIG')).resolve().is_relative_to(ROOT / 'tests')
sys.path.insert(0, str(ROOT))
addon_utils.enable('custom_pie_menu', default_set=True)
import custom_pie_menu as cpm

cpm.initialize()
prefs = cpm.preferences()
ICONS = {i.identifier for i in bpy.types.UILayout.bl_rna.functions['label'].parameters['icon'].enum_items}


def drawn(draw):
    layout = MagicMock()
    draw(layout)
    texts = [c.kwargs.get('text') for c in layout.mock_calls if c.kwargs.get('text')]
    used = {c.kwargs['icon'] for c in layout.mock_calls if isinstance(c.kwargs.get('icon'), str)}
    assert used <= ICONS, 'icons missing in this Blender: ' + str(used - ICONS)
    return texts


# Unsaved marker: loading is not an edit, editing is, Save Configuration clears it.
assert not cpm._unsaved
assert 'Save Configuration' in drawn(lambda l: cpm.draw_toolbar(l, bpy.context))
menu = prefs.menus[prefs.active_menu]
menu.name = menu.name + ' edited'
assert cpm._unsaved
texts = drawn(lambda l: cpm.draw_toolbar(l, bpy.context))
assert 'Save Configuration *' in texts and 'Unsaved changes' in texts, texts
assert bpy.ops.cpm.save_configuration('EXEC_DEFAULT') == {'FINISHED'}
assert not cpm._unsaved
prefs.show_appearance = not prefs.show_appearance
assert not cpm._unsaved, 'folding a section is not a change of the menus'
print('PASS: unsaved changes are marked on Save Configuration until saved')

# Edit Arguments: real operator fields, stored back as JSON with only the changed values.
item = cpm.add_button(menu, 'Cube', 'S', 'mesh.primitive_cube_add', {'size': 2.0})
kmi = cpm.scratch_properties('mesh.primitive_cube_add', json.loads(item.properties_json))
assert abs(kmi.properties.size - 2.0) < 1e-6
kmi.properties.location = (1, 2, 3)
kmi.properties.align = 'VIEW'
before = len(bpy.context.window_manager.keyconfigs.addon.keymaps)
assert bpy.ops.cpm.edit_arguments('EXEC_DEFAULT', menu_id=menu.uid, item_id=item.uid) == {'FINISHED'}
stored = json.loads(item.properties_json)
assert stored == {'size': 2.0, 'location': [1.0, 2.0, 3.0], 'align': 'VIEW'}, stored
assert cpm._scratch is None and len(bpy.context.window_manager.keyconfigs.addon.keymaps) == before - 1
identifier, _, props = cpm.operator_properties(item)
assert props['align'] == 'VIEW'
assert cpm.arguments_summary(item).startswith('size=2.0')
item.properties_json = '{"size": '
assert cpm.arguments_summary(item) == 'Invalid JSON'
item.properties_json = '{}'
assert cpm.arguments_summary(item) == 'Defaults'
# A wrong argument does not leave a keymap behind (invoke drops it the same way).
try:
    cpm.scratch_properties('mesh.primitive_cube_add', {'size': 'big'})
    raise AssertionError('a wrong value must be refused')
except TypeError:
    cpm.drop_scratch()
assert cpm._scratch is None and len(bpy.context.window_manager.keyconfigs.addon.keymaps) == before - 1
print('PASS: command arguments are edited as fields and stored as JSON')

# Script drafts from the Text Editor are applied by Save Configuration.
script = cpm.add_button(menu, 'Script', 'E', kind='SCRIPT')
script.script = 'print("old")\n'
menu.active_item = list(menu.items).index(script)
text = cpm.script_text(script, menu)
text.from_string('print("new")\n')
assert cpm.pending_drafts(bpy.context) == 1
assert 'Save Configuration *' in drawn(lambda l: cpm.draw_toolbar(l, bpy.context))
assert bpy.ops.cpm.save_configuration('EXEC_DEFAULT') == {'FINISHED'}
assert script.script == 'print("new")\n' and cpm.pending_drafts(bpy.context) == 0
saved = json.loads(cpm.configuration_path().read_text(encoding='utf-8'))
assert any(i['script'] == 'print("new")\n' for m in saved['menus'] for i in m['items'])
text.from_string('print(\n')
bpy.ops.cpm.save_configuration('EXEC_DEFAULT')
assert script.script == 'print("new")\n', 'a draft with a syntax error must not be applied'
# The button changed elsewhere after the draft was opened: the draft does not overwrite it.
text.from_string('print("draft")\n')
script.script = 'print("imported")\n'
applied, problems = cpm.apply_script_drafts(bpy.context)
assert applied == 0 and problems and script.script == 'print("imported")\n', problems
# An untouched draft follows the button when it is opened again.
text.from_string(text['cpm_base'])
assert cpm.script_text(script, menu).as_string().rstrip('\n') == 'print("imported")'
print('PASS: Save Configuration applies edited script drafts, never broken or stale ones')

# Sidebar: one subpanel per section, nested button sections, polls follow the selection.
names = [cls.bl_idname for cls in cpm.SECTION_PANELS]
assert names[0] == 'CPM_PT_menus' and 'CPM_PT_button_action' in names
assert all(hasattr(bpy.types, name) for name in names), 'every section panel is registered'
panels = {cls.bl_idname: cls for cls in cpm.SECTION_PANELS}
assert panels['CPM_PT_button_icons'].bl_parent_id == 'CPM_PT_button_settings'
assert panels['CPM_PT_shortcut'].bl_parent_id == 'CPM_PT_editor'
assert 'DEFAULT_CLOSED' in panels['CPM_PT_shortcut'].bl_options
assert all(cls.poll(bpy.context) for cls in cpm.SECTION_PANELS)
for kind in ('OPERATOR', 'SCRIPT', 'SUBMENU', 'FLYOUT', 'SEPARATOR'):
    script.kind = kind
    for cls in (cpm.CPM_PT_editor,) + cpm.SECTION_PANELS:
        texts = drawn(lambda l: cls.draw(SimpleNamespace(layout=l), bpy.context))
        if hasattr(cls, 'draw_header_preset'):
            drawn(lambda l: cls.draw_header_preset(SimpleNamespace(layout=l), bpy.context))
    texts = drawn(lambda l: cpm.draw_editor(l, bpy.context))
script.kind = 'SCRIPT'
action = drawn(lambda l: panels['CPM_PT_button_action'].draw(SimpleNamespace(layout=l), bpy.context))
assert 'Save Configuration copies Text Editor edits here' in action
menu.active_item = list(menu.items).index(item)
action = drawn(lambda l: panels['CPM_PT_button_action'].draw(SimpleNamespace(layout=l), bpy.context))
assert 'Edit…' in action, action
prefs.active_menu = len(prefs.menus)
assert panels['CPM_PT_menus'].poll(bpy.context) and not panels['CPM_PT_shortcut'].poll(bpy.context)
drawn(lambda l: cpm.draw_editor(l, bpy.context))
prefs.active_menu = list(prefs.menus).index(menu)
print('PASS: sidebar sections are subpanels and draw every button kind')

# Wheel preview: each direction shows its first button and how many more it has.
assert cpm.preview_text(menu, 'S').startswith(menu.items[[i.direction for i in menu.items].index('S')].name)
empty = next(d for d in cpm.TREE_ORDER if not cpm.direction_tree(menu, d)) if any(
    not cpm.direction_tree(menu, d) for d in cpm.TREE_ORDER) else None
if empty:
    assert cpm.preview_text(menu, empty) == '·'
count = sum(1 for _, depth in cpm.direction_tree(menu, 'S') if not depth)
assert count < 2 or cpm.preview_text(menu, 'S').endswith('+' + str(count - 1))
print('PASS: the wheel preview names the first button of each direction')

# Record button reads "Press keys…" while this menu's shortcut is being recorded.
cpm._recording = menu.uid
texts = drawn(lambda l: cpm.draw_shortcut(l, bpy.context, prefs, menu, None))
assert 'Press keys… (Esc cancels)' in texts, texts
cpm._recording = ''
assert 'Record' in drawn(lambda l: cpm.draw_shortcut(l, bpy.context, prefs, menu, None))
print('PASS: the Record button shows that it waits for keys')

addon_utils.disable('custom_pie_menu', default_set=False)
assert not hasattr(bpy.types, 'CPM_PT_menus')
print('ALL UI COMFORT CHECKS PASSED:', bpy.app.version_string)
