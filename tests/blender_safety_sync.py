"""1.4: keyboard-only shortcuts, imported scripts start disabled, multi-process configuration sync."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import bpy
import addon_utils

ROOT = Path(__file__).resolve().parents[1]
assert Path(bpy.utils.user_resource('CONFIG')).resolve().is_relative_to(ROOT / 'tests')
sys.path.insert(0, str(ROOT))
addon_utils.enable('custom_pie_menu', default_set=True)
import custom_pie_menu as cpm
cpm.initialize()
prefs = cpm.preferences()
menu = prefs.menus[0]

# --- Shortcuts: keyboard keys only -------------------------------------------------
for key in ('LEFTMOUSE', 'RIGHTMOUSE', 'MIDDLEMOUSE', 'BUTTON4MOUSE', 'WHEELUPMOUSE', 'TRACKPADPAN',
            'MOUSEMOVE', 'LEFT_CTRL', 'OSKEY', 'NONE', 'TIMER', 'NDOF_BUTTON_1', 'NO_SUCH_KEY'):
    assert not cpm.shortcut_key_allowed(key), key
for key in ('Q', 'F8', 'ONE', 'SPACE', 'TAB', 'ACCENT_GRAVE', 'NUMPAD_5', 'PERIOD', 'PAGE_UP'):
    assert cpm.shortcut_key_allowed(key), key
menu.hotkey_enabled, menu.key, menu.ctrl, menu.shift = True, 'LEFTMOUSE', False, False
assert not cpm._keymaps, 'a mouse button must never be bound'
assert any('keyboard key' in issue for issue in cpm.binding_issues(menu, bpy.context))
print('PASS: mouse buttons, wheel and modifiers cannot become pie shortcuts')

reports = []
recorder = SimpleNamespace(menu_id=menu.uid, report=lambda kind, text: reports.append(text),
                           cancel=lambda context: None)
menu.key = 'Q'


def event(kind, value='PRESS', **mods):
    return SimpleNamespace(type=kind, value=value, ctrl=mods.get('ctrl', False), shift=mods.get('shift', False),
                           alt=False, oskey=False)


modal = cpm.CPM_OT_record_key.modal
assert modal(recorder, bpy.context, event('MOUSEMOVE', 'NOTHING')) == {'PASS_THROUGH'}
assert modal(recorder, bpy.context, event('WHEELUPMOUSE')) == {'PASS_THROUGH'}
assert modal(recorder, bpy.context, event('LEFT_SHIFT')) == {'RUNNING_MODAL'}
assert modal(recorder, bpy.context, event('LEFTMOUSE', ctrl=True)) == {'CANCELLED'}
assert menu.key == 'Q' and reports, 'a click cancels recording and keeps the old key'
assert modal(recorder, bpy.context, event('F7', shift=True)) == {'FINISHED'}
assert (menu.key, menu.shift, menu.ctrl) == ('F7', True, False)
assert len(cpm._keymaps) == 1 and cpm._keymaps[0][1].type == 'F7'
print('PASS: recording ignores pointer motion, cancels on click and records keys')

# --- Imported Python scripts are turned off until reviewed -------------------------------
document = {'format': 'custom_pie_menu', 'version': cpm.DOCUMENT_VERSION,
            'menus': [cpm.serialize_menu(m) for m in prefs.menus]}
scripts = sum(1 for m in prefs.menus for i in m.items if i.kind == 'SCRIPT' and i.enabled)
assert scripts, 'the example menus contain a script button'
path = cpm.assets.data_directory() / 'import-test.json'
path.write_text(json.dumps(document), encoding='utf-8')
count = len(prefs.menus)
assert bpy.ops.cpm.import_menus(filepath=str(path)) == {'FINISHED'}
imported = prefs.menus[count:]
assert all(not i.enabled for m in imported for i in m.items if i.kind == 'SCRIPT')
assert all(i.enabled for m in imported for i in m.items if i.kind != 'SCRIPT')
assert all(i.enabled for m in prefs.menus[:count] for i in m.items if i.kind == 'SCRIPT')
while len(prefs.menus) > count:
    prefs.menus.remove(len(prefs.menus) - 1)
prefs.active_menu = 0
copy_count = len(prefs.menus)
assert bpy.ops.cpm.menu_edit(action='DUPLICATE') == {'FINISHED'}
assert all(i.enabled for i in prefs.menus[copy_count].items if i.kind == 'SCRIPT'), 'own copies stay enabled'
prefs.menus.remove(copy_count)
prefs.active_menu = 0
print('PASS: imported script buttons start disabled; duplicates of own menus do not')

# --- Several Blender processes ---------------------------------------------------------------
config = cpm.configuration_path()
assert cpm.assets.data_directory() == cpm.assets.legacy_directory(), 'legacy install keeps the 1.3 folder'
assert bpy.ops.cpm.save_configuration() == {'FINISHED'}
mine = prefs.config_stamp
assert mine and json.loads(config.read_text(encoding='utf-8'))['stamp'] == mine
assert not cpm.saved_elsewhere()

# Another process saves different menus.
other = json.loads(config.read_text(encoding='utf-8'))
other['menus'][0]['name'] = 'Saved by the other Blender'
other['stamp'] = cpm.new_stamp()
config.write_text(json.dumps(other), encoding='utf-8')
assert cpm.saved_elsewhere(), 'a newer save by another process is noticed'
uid = menu.uid
assert bpy.ops.cpm.load_saved() == {'FINISHED'}
assert prefs.menus[0].name == 'Saved by the other Blender' and prefs.menus[0].uid == uid
assert prefs.menus[0].hotkey_enabled and len(cpm._keymaps) == 1, 'loading keeps IDs and shortcuts'
assert not cpm.saved_elsewhere() and prefs.config_stamp == other['stamp']
assert list(cpm.assets.data_directory().glob('before-reload-*.json')), 'the replaced menus were backed up'
print('PASS: a save by another Blender is detected and can be loaded with IDs and shortcuts')

# Startup after a process that never saved its menus overwrote userpref.blend.
prefs.menus[0].name = 'Stale copy auto-saved on quit'
prefs.config_stamp = '20000101T000000.000000-old'
cpm.sync_on_startup(prefs)
assert prefs.menus[0].name == 'Saved by the other Blender' and cpm._notice
print('PASS: stale preferences are restored from the last Save Configuration')

# Unsaved edits of the only running Blender are kept (stamps match).
prefs.menus[0].name = 'Edited, auto-saved, not via Save Configuration'
cpm.sync_on_startup(prefs)
assert prefs.menus[0].name == 'Edited, auto-saved, not via Save Configuration'
print('PASS: a single Blender keeps edits that were not saved with Save Configuration')

# Fresh preferences (reset, or the first start as an extension) come back from the file.
names = [m['name'] for m in json.loads(config.read_text(encoding='utf-8'))['menus']]
prefs.menus.clear()
prefs.initialized = False
prefs.config_stamp = ''
cpm.initialize()
assert [m.name for m in prefs.menus] == names and prefs.initialized
print('PASS: empty preferences are restored from configuration.json instead of example menus')

# The editor draws the notice and the "saved by another Blender" banner without errors.
from unittest.mock import MagicMock
other = json.loads(config.read_text(encoding='utf-8'))
other['stamp'] = cpm.new_stamp()
config.write_text(json.dumps(other), encoding='utf-8')
cpm._notice = 'test notice'
assert cpm.saved_elsewhere()
layout = MagicMock()
cpm.draw_editor(layout, bpy.context)
labels = [c.kwargs.get('text') for c in layout.mock_calls if c.kwargs.get('text')]
assert 'Another Blender saved menus' in labels and 'test notice' in labels, labels
icons = {i.identifier for i in bpy.types.UILayout.bl_rna.functions['label'].parameters['icon'].enum_items}
used = {c.kwargs['icon'] for c in layout.mock_calls if isinstance(c.kwargs.get('icon'), str)}
assert used <= icons, 'icons missing in this Blender: ' + str(used - icons)
assert bpy.ops.cpm.dismiss_notice(what='STAMP') == {'FINISHED'}
assert bpy.ops.cpm.dismiss_notice(what='NOTICE') == {'FINISHED'}
layout = MagicMock()
cpm.draw_editor(layout, bpy.context)
labels = [c.kwargs.get('text') for c in layout.mock_calls if c.kwargs.get('text')]
assert 'Another Blender saved menus' not in labels and 'test notice' not in labels
print('PASS: editor shows and dismisses the restore notice and the other-Blender banner')

addon_utils.disable('custom_pie_menu', default_set=False)
print('ALL SAFETY / SYNC CHECKS PASSED:', bpy.app.version_string)
