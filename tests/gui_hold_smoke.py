"""Exercise real rendered wheels and actual script dispatch in a disposable GUI window.

Run after gui_preview.py from Blender's Python Console. Timers supply release
events to the production modal method, since no physical key needs to be held
by an automation helper. No user preferences are saved.
"""
import json
import traceback
from pathlib import Path
from types import SimpleNamespace

import bpy
import custom_pie_menu as cpm
from custom_pie_menu import styled

folder = cpm.assets.data_directory()
assert (Path(__file__).resolve().parents[1] / 'tests' / 'gui_profile').resolve() in folder.resolve().parents
area = bpy.context.area
area.type = 'VIEW_3D'
region = next(r for r in area.regions if r.type == 'WINDOW')
window = bpy.context.window
prefs = cpm.preferences()
menu = prefs.menus.add()
menu.uid, menu.name = cpm.new_id(), 'Hold smoke test'
cpm.ensure_sectors(menu)
item = cpm.add_button(menu, 'Release test', 'W', kind='SCRIPT',
                      script="context.scene['cpm_hold_result'] = context.scene.get('cpm_hold_result', 0) + 1\n")
bpy.context.scene['cpm_hold_result'] = 0
results = []
phase = 0
wheel = None


def step():
    global phase, wheel
    try:
        with bpy.context.temp_override(window=window, area=area, region=region):
            if phase in (0, 2, 4):
                menu.palette = 'BLOCKS' if phase == 2 else 'THEME'
                assert bpy.ops.cpm.styled_menu('INVOKE_DEFAULT', menu_id=menu.uid, hold_key='F8') == {'RUNNING_MODAL'}
                wheel = styled._instances[-1]
                phase += 1
                return 0.4
            assert not wheel.draw_error, wheel.draw_error
            assert wheel.handler is not None
            target = wheel.groups[0]['buttons'][0]['rect']
            x, y = target[0] + target[2] / 2, target[1] + target[3] / 2
            if phase == 5:
                x, y = wheel.center
            event = SimpleNamespace(type='F8', value='RELEASE',
                                    mouse_x=region.x + x, mouse_y=region.y + y)
            outcome = wheel.modal(bpy.context, event)
            assert outcome == ({'CANCELLED'} if phase == 5 else {'FINISHED'})
            assert wheel.closed and wheel.handler is None
            assert bpy.context.scene['cpm_hold_result'] == (1 if phase == 1 else 2)
            results.append({'palette': menu.palette, 'empty_release': phase == 5, 'passed': True})
            phase += 1
            if phase < 6:
                return 0.2
            (folder / 'hold-smoke-result.json').write_text(json.dumps({'passed': True, 'checks': results}), encoding='utf-8')
            prefs.menus.remove(len(prefs.menus) - 1)
            cpm.changed()
            print('GUI HOLD SMOKE PASSED: actual draw + release + script dispatch in both appearances')
    except Exception:
        styled.close_all()
        (folder / 'hold-smoke-result.json').write_text(json.dumps({'passed': False, 'error': traceback.format_exc()}), encoding='utf-8')
        traceback.print_exc()
    return None


bpy.app.timers.register(step, first_interval=0.3)
