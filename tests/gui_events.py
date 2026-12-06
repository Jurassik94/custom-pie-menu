"""Real input events: hold the shortcut, hover a button, release; check what Blender shows.

Needs simulated input and a disposable profile (BLENDER_USER_CONFIG under tests/):
blender --enable-event-simulate --window-geometry 0 0 1500 950 <scene.blend> --python tests/gui_events.py
Checks registration (Adjust Last Operation panel), undo, the F9 popup, invoke dialogs and
reports, as a native menu button would give them. Screenshots go to tests/output/events/.
"""
import sys
import traceback
from pathlib import Path

import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'tests' / 'output' / 'events'
OUT.mkdir(parents=True, exist_ok=True)
assert Path(bpy.utils.user_resource('CONFIG')).resolve().is_relative_to(ROOT / 'tests')
bpy.context.preferences.use_preferences_save = False
sys.path.insert(0, str(ROOT))
addon_utils.enable('custom_pie_menu', default_set=True)
import custom_pie_menu as cpm
from custom_pie_menu import styled

calls = []


class CPMTEST_OT_dialog(bpy.types.Operator):
    bl_idname = 'cpmtest.dialog'
    bl_label = 'Test Dialog'
    bl_options = {'REGISTER', 'UNDO'}
    amount: bpy.props.FloatProperty(name='Amount', default=1)

    def invoke(self, context, event):
        calls.append('dialog invoke')
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        return {'FINISHED'}


class CPMTEST_OT_report(bpy.types.Operator):
    bl_idname = 'cpmtest.report'
    bl_label = 'Test Report'
    bl_options = {'REGISTER', 'UNDO'}
    amount: bpy.props.FloatProperty(name='Amount', default=1)

    def execute(self, context):
        self.report({'WARNING'}, 'Test report from the pie')
        return {'FINISHED'}


for cls in (CPMTEST_OT_dialog, CPMTEST_OT_report):
    bpy.utils.register_class(cls)
cpm.initialize()
prefs = cpm.preferences()
for other in prefs.menus:
    other.hotkey_enabled = False
menu = prefs.menus.add()
menu.uid, menu.name = cpm.new_id(), 'Events'
cpm.ensure_sectors(menu)
menu.key, menu.ctrl, menu.shift, menu.alt = 'F8', False, False, False
menu.hotkey_enabled = True
window = bpy.context.window
area = max((a for a in window.screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height)
region = next(r for r in area.regions if r.type == 'WINDOW')
center = (region.x + region.width // 2, region.y + region.height // 2)
failures = []
SCENARIOS = [
    ('cube', dict(operator='mesh.primitive_cube_add')),
    ('adjust', dict(operator='mesh.primitive_cube_add', operator_context='ADJUST')),
    ('report', dict(operator='cpmtest.report')),
    ('script', dict(kind='SCRIPT', script='bpy.ops.mesh.primitive_cube_add(location=(3, 0, 0))\n')),
    ('dialog', dict(operator='cpmtest.dialog')),
]


def check(condition, message):
    print('EVENT', 'PASS' if condition else 'FAIL', message)
    if not condition:
        failures.append(message)


def hud():
    return next((r for r in area.regions if r.type == 'HUD'), None)


def scenario_steps(name, options):
    def prepare():
        while menu.items:
            menu.items.remove(0)
        settings = dict(options)
        operator = settings.pop('operator', '')
        cpm.add_button(menu, name.title(), 'E', operator, **settings)
        state['objects'] = len(bpy.data.objects)
        window.event_simulate(type='MOUSEMOVE', value='NOTHING', x=center[0], y=center[1])

    def press():
        window.event_simulate(type='F8', value='PRESS', x=center[0], y=center[1])

    def hover():
        wheel = styled._instances[-1]
        x, y, w, h = wheel.groups[0]['buttons'][0]['rect']
        state['target'] = (int(region.x + x + w / 2), int(region.y + y + h / 2))
        window.event_simulate(type='MOUSEMOVE', value='NOTHING', x=state['target'][0], y=state['target'][1])

    def release():
        window.event_simulate(type='F8', value='RELEASE', x=state['target'][0], y=state['target'][1])

    def inspect():
        with bpy.context.temp_override(window=window, area=area):
            bpy.ops.screen.screenshot(filepath=str(OUT / (name + '.png')))
        last = [o.bl_idname for o in bpy.context.window_manager.operators][-1:]
        panel = hud()
        if name in {'cube', 'adjust'}:
            check(last == ['MESH_OT_primitive_cube_add'], name + ': operator registered like a menu button')
            check(panel is not None and panel.width > 1, name + ': Adjust Last Operation panel shown')
            check(len(bpy.data.objects) == state['objects'] + 1, name + ': command ran once')
        if name == 'cube':
            with bpy.context.temp_override(window=window, area=area, region=region):
                bpy.ops.ed.undo()
            check(len(bpy.data.objects) == state['objects'], 'cube: Ctrl+Z undoes the pie command')
        if name == 'report':
            check(last == ['CPMTEST_OT_report'], 'report: operator registered')
        if name == 'script':
            check(last == ['CPM_OT_run_script'] and len(bpy.data.objects) == state['objects'] + 1,
                  'script: one undoable step for the whole script')
        if name == 'dialog':
            check(calls == ['dialog invoke'], 'dialog: Interactive mode runs invoke (dialog opens)')

    def close_popups():
        # Esc closes the F9 popup or dialog before the next scenario.
        window.event_simulate(type='ESC', value='PRESS', x=center[0], y=center[1])
        window.event_simulate(type='ESC', value='RELEASE', x=center[0], y=center[1])

    return [prepare, press, hover, release, None, inspect, close_popups, None]


state = {}
steps = [step for name, options in SCENARIOS for step in scenario_steps(name, options)]


def run():
    try:
        if steps:
            step = steps.pop(0)
            if step:
                step()
            return 0.4
        print('GUI EVENTS DONE', 'FAILED: ' + ', '.join(failures) if failures else 'all checks passed')
    except Exception:
        traceback.print_exc()
        print('GUI EVENTS DONE', 'FAILED: exception')
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(run, first_interval=1.5)
