"""Install the current release over a saved 1.1.1 setup across two Blender sessions.

Run twice with isolated BLENDER_USER_CONFIG / BLENDER_USER_SCRIPTS under tests/:
CPM_PHASE=before (installs 1.1.1, customizes and saves), then CPM_PHASE=after.
Run the second phase without --factory-startup, which would ignore the saved userpref.blend.
"""
import json
import os
from pathlib import Path

import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[1]
config = Path(bpy.utils.user_resource('CONFIG')).resolve()
assert config.is_relative_to(ROOT / 'tests')
assert Path(bpy.utils.user_resource('SCRIPTS')).resolve().is_relative_to(ROOT / 'tests')
snapshot = config / 'before-upgrade-test.json'

if os.environ.get('CPM_PHASE') == 'before':
    bpy.ops.preferences.addon_install(filepath=str(ROOT / 'CustomPieMenu-1.1.1.zip'))
    addon_utils.enable('custom_pie_menu', default_set=True)
    import custom_pie_menu as cpm
    assert cpm.bl_info['version'] == (1, 1, 1)
    cpm.initialize()
    prefs = cpm.preferences()
    modeling, primitives = prefs.menus[0], prefs.menus[1]
    spacer = cpm.add_button(modeling, 'Gap', 'S', kind='SEPARATOR')
    cpm.sector_settings(primitives, 'W').color = (0.3, 0.05, 0.1)
    cpm.sector_settings(modeling, 'E').distance = 140
    snapshot.write_text(json.dumps([cpm.serialize_menu(m) for m in prefs.menus]), encoding='utf-8')
    assert bpy.ops.cpm.save_configuration() == {'FINISHED'}
    print('PASS: 1.1.1 setup saved')
else:
    import ast
    source = (ROOT / 'custom_pie_menu' / '__init__.py').read_text(encoding='utf-8')
    version = next(ast.literal_eval(n.value) for n in ast.parse(source).body if isinstance(n, ast.Assign)
                   and any(getattr(t, 'id', '') == 'bl_info' for t in n.targets))['version']
    bpy.ops.preferences.addon_install(filepath=str(ROOT / ('CustomPieMenu-' + '.'.join(map(str, version)) + '.zip')))
    addon_utils.enable('custom_pie_menu', default_set=True)
    import custom_pie_menu as cpm
    assert cpm.bl_info['version'] == version
    cpm.initialize()
    prefs = cpm.preferences()
    before = json.loads(snapshot.read_text(encoding='utf-8'))
    after = [cpm.serialize_menu(m) for m in prefs.menus]
    for old, new in zip(before, after):
        for added in ('palette', 'opacity', 'angle_select'):
            new.pop(added)
        old.pop('renderer', None)  # removed from exports in 1.4
        for item in new['items']:
            assert item.pop('parent_id') == ''
        assert old == new, 'every 1.1.1 field survives unchanged'
    assert len(before) == len(after)
    print('PASS: menus, buttons (kinds incl. spacer/script/submenu), styles and shortcuts unchanged')
    assert prefs.schema_version == cpm.SCHEMA_VERSION
    assert prefs.menus[0].palette == 'THEME' and prefs.menus[1].palette == 'BLOCKS'
    print('PASS: untouched colors follow the Blender theme; customized block colors are kept')
    assert list(config.glob('custom_pie_menu/before-1.2-*.json'))
    assert len(cpm._keymaps) == 1
    print('PASS: backup written and shortcut restored after upgrade')
    assert not any(m.angle_select for m in prefs.menus) and all(m.opacity == 1 for m in prefs.menus)
    print('ALL UPGRADE 1.1.1 ->', version, 'CHECKS PASSED:', bpy.app.version_string)
