"""Regression checks for hold/release interaction and persistent editor foldouts."""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[1]
assert Path(bpy.utils.user_resource('CONFIG')).resolve().is_relative_to(ROOT / 'tests')
sys.path.insert(0, str(ROOT))
addon_utils.enable('custom_pie_menu', default_set=True)
import custom_pie_menu as cpm
from custom_pie_menu import styled
cpm.initialize()
prefs = cpm.preferences()
assert cpm.bl_info['version'] == (1, 5, 0)
assert all(kmi.properties.hold_key == kmi.type for km, kmi in cpm._keymaps)
print('PASS: shortcuts carry their own main key into the hold handler')

menu = prefs.menus[0]
before = [cpm.serialize_menu(m) for m in prefs.menus]
assert bpy.ops.cpm.fold_sections(expanded=False) == {'FINISHED'}
assert all(not getattr(prefs, field) for field, _, _ in cpm.FOLD_SECTIONS)
assert bpy.ops.cpm.fold_sections(expanded=True) == {'FINISHED'}
assert all(getattr(prefs, field) for field, _, _ in cpm.FOLD_SECTIONS)
prefs.show_appearance = False
prefs.show_shortcut = False
assert [cpm.serialize_menu(m) for m in prefs.menus] == before
print('PASS: all sections collapse/expand independently without changing menus')

# Call the real launcher with a mocked display surface, retaining real preferences.
# This verifies hotkeys in both appearances use hold handling, while native Open Pie
# retains its normal popup behavior. No GPU context is needed for this check.
display_calls = []
fake_context = SimpleNamespace(preferences=bpy.context.preferences,
                               window_manager=SimpleNamespace(popup_menu_pie=lambda *a, **k: display_calls.append(('native', k))))
fake_bpy = SimpleNamespace(context=bpy.context, data=bpy.data, ops=SimpleNamespace(cpm=SimpleNamespace(
    styled_menu=lambda *a, **k: display_calls.append(('hold', k)) or {'RUNNING_MODAL'})))
op = SimpleNamespace(menu_id=menu.uid, hold_key='Q', report=lambda *args: None)
event = SimpleNamespace(type='Q', value='PRESS')
with patch.object(cpm, 'bpy', fake_bpy):
    assert cpm.CPM_OT_open.invoke(op, fake_context, event) == {'RUNNING_MODAL'}
    assert display_calls[-1] == ('hold', {'menu_id': menu.uid, 'hold_key': 'Q'})
    op.hold_key = ''
    assert cpm.CPM_OT_open.invoke(op, fake_context, event) == {'RUNNING_MODAL'}
    assert display_calls[-1] == ('hold', {'menu_id': menu.uid, 'hold_key': ''})
assert not any(kind == 'native' for kind, _ in display_calls)
print('PASS: shortcuts and Open Pie both open the custom wheel')

area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
region = next(r for r in area.regions if r.type == 'WINDOW')


def button(uid, x=40, enabled=True, kind='OPERATOR'):
    return {'uid': uid, 'name': uid, 'rect': (x, 60, 120, 32),
            'enabled': enabled, 'kind': kind, 'submenu_id': 'child-menu', 'reason': ''}


def group(*buttons, opacity=1):
    return {'buttons': list(buttons), 'opacity': opacity}


def event_at(event_type, value='PRESS', x=80, y=76, **kwargs):
    return SimpleNamespace(type=event_type, value=value, mouse_x=region.x + x,
                           mouse_y=region.y + y, shift=False, ctrl=False, alt=False,
                           **kwargs)


class Wheel:
    """Use production event/hit-test methods; replace only GPU loading and execution."""
    modal = styled.CPM_OT_styled_menu.modal
    button_at = styled.CPM_OT_styled_menu.button_at
    pick = styled.CPM_OT_styled_menu.pick
    locate = styled.CPM_OT_styled_menu.locate
    in_flyout = styled.CPM_OT_styled_menu.in_flyout
    open_flyout = styled.CPM_OT_styled_menu.open_flyout
    set_hover = styled.CPM_OT_styled_menu.set_hover
    heading_to_list = styled.CPM_OT_styled_menu.heading_to_list
    update_hover = styled.CPM_OT_styled_menu.update_hover
    enter_submenu = styled.CPM_OT_styled_menu.enter_submenu
    by_direction = styled.CPM_OT_styled_menu.by_direction
    flyouts, children = [], {}
    safe_from = safe_until = None
    angle_select, threshold = False, 12

    def measure(self, label, scale=None):
        return len(label) * 7

    def __init__(self, groups=None, hold_key='Q'):
        self.flyouts, self.children = [], {}
        self.window, self.area, self.region = bpy.context.window, area, region
        self.space_type = type(area.spaces.active)
        self.closed, self.draw_error = False, ''
        self.hold_key = hold_key
        self.draw_scale = 1
        self.current_id = 'root-menu'
        self.stack = []
        self.groups = groups if groups is not None else [group(button('A'), button('B', 230))]
        self.hover, self.submenu_hover, self.hover_anchor = None, None, None
        self.mouse = (0, 0)
        self.center = (0, 0)
        self.executed = []

    def cleanup(self):
        self.closed = True

    def report(self, *args):
        raise AssertionError(args)

    def activate(self, target, context):
        self.executed.append(target['uid'])
        self.cleanup()
        return {'FINISHED'}

    def load_menu(self, uid):
        self.current_id = uid
        self.groups = [group(button('Child'))]
        self.flyouts = []
        self.hover, self.submenu_hover, self.hover_anchor = None, None, None


wheel = Wheel()
wheel.modal(bpy.context, event_at('MOUSEMOVE', 'NOTHING'))
assert wheel.hover['uid'] == 'A'
assert wheel.modal(bpy.context, event_at('Q', is_repeat=True)) == {'RUNNING_MODAL'}
assert not wheel.closed and not wheel.executed
for modifier in ('LEFT_CTRL', 'LEFT_SHIFT', 'LEFT_ALT'):
    assert wheel.modal(bpy.context, event_at(modifier, 'RELEASE')) == {'RUNNING_MODAL'}
assert not wheel.closed
assert wheel.modal(bpy.context, event_at('Q', 'RELEASE')) == {'FINISHED'}
assert wheel.closed and wheel.executed == ['A']
print('PASS: hover + release executes exactly once; repeat and modifier release do not commit')

wheel = Wheel()
wheel.hover = wheel.groups[0]['buttons'][0]
wheel.modal(bpy.context, event_at('Q', 'RELEASE', x=270))
assert wheel.executed == ['B']
print('PASS: release uses current pointer coordinates instead of stale hover')

for groups, x in [([group(button('A'))], 600),
                  ([group(button('Disabled', enabled=False))], 80),
                  ([group(button('Hidden'), opacity=0)], 80),
                  ([group(button('Submenu', kind='SUBMENU'))], 80)]:
    wheel = Wheel(groups)
    assert wheel.modal(bpy.context, event_at('Q', 'RELEASE', x=x)) == {'CANCELLED'}
    assert wheel.closed and not wheel.executed
print('PASS: empty/disabled/invisible/submenu release closes without running a command')

wheel = Wheel()
assert wheel.modal(bpy.context, event_at('LEFTMOUSE')) == {'RUNNING_MODAL'}
assert not wheel.executed and not wheel.closed
wheel.modal(bpy.context, event_at('Q', 'RELEASE'))
assert wheel.executed == ['A']
for cancel in ('ESC', 'RIGHTMOUSE', 'WINDOW_DEACTIVATE'):
    wheel = Wheel()
    wheel.stack = ['parent']
    assert wheel.modal(bpy.context, event_at(cancel)) == {'CANCELLED'}
    assert wheel.closed and not wheel.executed
print('PASS: hold mode commits only on release; cancel works even inside a submenu')

wheel = Wheel([group(button('Submenu', kind='SUBMENU'))])
with patch.object(styled.time, 'monotonic', side_effect=[10, 10.5]):
    wheel.modal(bpy.context, event_at('MOUSEMOVE', 'NOTHING'))
    wheel.modal(bpy.context, event_at('TIMER', 'NOTHING'))
assert wheel.current_id == 'child-menu' and wheel.stack == ['root-menu']
assert wheel.modal(bpy.context, event_at('Q', 'RELEASE')) == {'CANCELLED'}
assert not wheel.executed
wheel = Wheel([group(button('Submenu', kind='SUBMENU'))])
with patch.object(styled.time, 'monotonic', side_effect=[20, 20.5]):
    wheel.modal(bpy.context, event_at('MOUSEMOVE', 'NOTHING'))
    wheel.modal(bpy.context, event_at('TIMER', 'NOTHING'))
wheel.modal(bpy.context, event_at('MOUSEMOVE', 'NOTHING', x=100))
assert wheel.modal(bpy.context, event_at('Q', 'RELEASE', x=100)) == {'FINISHED'}
assert wheel.executed == ['Child']
print('PASS: hover opens submenus; a deliberate move arms the child for release')

wheel = Wheel(hold_key='')
wheel.modal(bpy.context, event_at('Q', 'RELEASE'))
assert not wheel.closed
assert wheel.modal(bpy.context, event_at('LEFTMOUSE')) == {'FINISHED'}
assert wheel.executed == ['A']
print('PASS: Open Pie / search keep click selection without an invocation key')

assert bpy.ops.cpm.save_configuration() == {'FINISHED'}
addon_utils.disable('custom_pie_menu', default_set=False)
addon_utils.enable('custom_pie_menu', default_set=False)
cpm.initialize()
prefs = cpm.preferences()
assert not prefs.show_appearance and not prefs.show_shortcut and prefs.show_buttons
assert len(prefs.menus) == len(before)
print('PASS: foldout state survives disable/enable while menus remain intact')
print('ALL HOLD / FOLD CHECKS PASSED:', bpy.app.version_string)
