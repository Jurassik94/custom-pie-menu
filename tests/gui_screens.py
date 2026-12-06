"""Render the real wheel and editor in a disposable GUI window and save screenshots.

Run: set BLENDER_USER_CONFIG to an empty folder under tests/, then
blender --factory-startup --window-geometry 0 0 1500 950 --python tests/gui_screens.py
Screenshots go to tests/output/screens/. No user preferences are saved.
"""
import sys
import traceback
from pathlib import Path

import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'tests' / 'output' / 'screens'
OUT.mkdir(parents=True, exist_ok=True)
assert Path(bpy.utils.user_resource('CONFIG')).resolve().is_relative_to(ROOT / 'tests')
bpy.context.preferences.use_preferences_save = False
sys.path.insert(0, str(ROOT))
addon_utils.enable('custom_pie_menu', default_set=True)
import custom_pie_menu as cpm
from custom_pie_menu import styled

cpm.initialize()
prefs = cpm.preferences()
menu = prefs.menus[0]
window = bpy.context.window
area = max((a for a in window.screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height)
region = next(r for r in area.regions if r.type == 'WINDOW')
steps = []


def step(function):
    steps.append(function)
    return function


def override():
    return bpy.context.temp_override(window=window, area=area, region=region)


def shot(name):
    with bpy.context.temp_override(window=window, area=area):
        bpy.ops.screen.screenshot(filepath=str(OUT / (name + '.png')))
    print('SCREEN', OUT / (name + '.png'))


failures = []


def check_fill(name, wheel, button_name, expected):
    """The screenshot pixel inside a pie button must match the theme color exactly."""
    button = next(b for g in wheel.groups for b in g['buttons'] if b['name'] == button_name)
    x, y, w, h = button['rect']
    image = bpy.data.images.load(str(OUT / (name + '.png')))
    px, py = int(wheel.region.x + x + w - 4), int(wheel.region.y + y + h / 2)
    offset = (py * image.size[0] + px) * 4
    found = [round(c * 255) for c in image.pixels[offset:offset + 3]]
    bpy.data.images.remove(image)
    wanted = [round(c * 255) for c in expected[:3]]
    ok = all(abs(a - b) <= 3 for a, b in zip(found, wanted))
    print('CHECK', 'PASS' if ok else 'FAIL', name, button_name, 'found', found, 'theme', wanted)
    if not ok:
        failures.append(name)


def open_wheel(palette='THEME', boxed=False):
    menu.palette, menu.boxed = palette, boxed
    with override():
        assert bpy.ops.cpm.styled_menu('INVOKE_DEFAULT', menu_id=menu.uid, hold_key='') == {'RUNNING_MODAL'}
    wheel = styled._instances[-1]
    wheel.origin = (region.width * 0.45, region.height * 0.5)
    wheel.load_menu(menu.uid)
    return wheel


def hover(wheel, name, level=0):
    buttons = wheel.flyouts[level - 1]['buttons'] if level else [b for g in wheel.groups for b in g['buttons']]
    button = next(b for b in buttons if b['name'] == name)
    x, y, w, h = button['rect']
    wheel.update_hover((x + w * 0.6, y + h / 2))
    area.tag_redraw()


@step
def setup():
    with override():
        bpy.ops.object.mode_set(mode='EDIT')
    area.spaces.active.show_region_ui = True
    ui = next(r for r in area.regions if r.type == 'UI')
    try:
        ui.active_panel_category = 'Custom Pie'
    except (AttributeError, TypeError):
        pass
    prefs.show_appearance = True


@step
def theme_wheel():
    hover(open_wheel(), 'UV')


@step
def theme_shot():
    shot('wheel_theme_uv')
    check_fill('wheel_theme_uv', styled._instances[-1], 'Frame selected', styled.theme_palette()['button'])


@step
def nested():
    wheel = styled._instances[-1]
    hover(wheel, 'Smart UV Project', 1)


@step
def nested_shot():
    shot('wheel_theme_uv_item')
    styled.close_all()


@step
def blocks_wheel():
    for direction, color in (('W', (0.03, 0.15, 0.32)), ('SE', (0.25, 0.055, 0.12))):
        cpm.sector_settings(menu, direction).color = color
    hover(open_wheel('BLOCKS', boxed=True), 'UV')


@step
def blocks_shot():
    shot('wheel_blocks_uv')
    styled.close_all()


@step
def scaled_wheel():
    bpy.context.preferences.view.ui_scale = 1.5
    menu.palette = 'THEME'


@step
def scaled_open():
    hover(open_wheel(), 'UV')


@step
def scaled_shot():
    shot('wheel_theme_scale150')
    styled.close_all()
    bpy.context.preferences.view.ui_scale = 1.0


@step
def editor():
    menu.active_item = next(n for n, i in enumerate(menu.items) if i.name == 'Smart UV Project')
    menu.edit_direction = 'SE'
    menu.folded = {'N', 'NW', 'W', 'SW'}
    for field in ('show_menus', 'show_shortcut', 'show_directions', 'show_appearance', 'show_button_icons'):
        setattr(prefs, field, False)
    area.type = 'PREFERENCES'
    bpy.context.preferences.active_section = 'ADDONS'
    bpy.context.window_manager.addon_search = 'Custom Pie'
    try:
        with bpy.context.temp_override(window=window, area=area):
            bpy.ops.preferences.addon_expand(module='custom_pie_menu')
    except Exception:
        traceback.print_exc()
    area.tag_redraw()


@step
def editor_shot():
    shot('editor_tree')


@step
def editor_scroll():
    region_p = next(r for r in area.regions if r.type == 'WINDOW')
    with bpy.context.temp_override(window=window, area=area, region=region_p):
        for _ in range(12):
            bpy.ops.view2d.scroll_down()


@step
def editor_scrolled_shot():
    shot('editor_tree_settings')
    menu.moving = next(i.uid for i in menu.items if i.name == 'Unwrap')
    area.tag_redraw()


@step
def editor_moving_shot():
    shot('editor_moving')
    menu.moving = ''


@step
def text_editor():
    global region
    area.type = 'TEXT_EDITOR'
    region = next(r for r in area.regions if r.type == 'WINDOW')


@step
def text_editor_open():
    hover(open_wheel(), 'UV')


@step
def text_editor_shot():
    shot('wheel_text_editor')
    check_fill('wheel_text_editor', styled._instances[-1], 'Frame selected', styled.theme_palette()['button'])
    styled.close_all()


@step
def add_dialog():
    """Right-click capture dialog, preselecting the list being edited in the sidebar."""
    global region
    area.type = 'VIEW_3D'
    region = next(r for r in area.regions if r.type == 'WINDOW')
    menu.active_item = next(n for n, i in enumerate(menu.items) if i.name == 'Smart UV Project')
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.cpm.add_from_button('INVOKE_DEFAULT', operator_id='mesh.primitive_cube_add',
                                    properties_json='{"size": 2}', button_label='Cube')


@step
def add_dialog_shot():
    shot('add_from_button_dialog')


def run():
    try:
        if steps:
            steps.pop(0)()
            return 0.6
        print('GUI SCREENS DONE', 'FAILED: ' + ', '.join(failures) if failures else 'all color checks passed')
    except Exception:
        traceback.print_exc()
        styled.close_all()
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(run, first_interval=1.0)
