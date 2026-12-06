"""Record README animations: drive a real Blender window with simulated input and save a
screenshot after every step; tests/make_gifs.py turns them into GIFs with a drawn cursor.

Run with a disposable profile (never the user's own), for example:
  set BLENDER_USER_CONFIG=...\\tests\\run_profiles\\record   (or BLENDER_USER_RESOURCES for a copy)
  set CPM_SCENE=add_command
  blender --enable-event-simulate --window-geometry 0 0 1440 900 tests\\scene.blend --python tests\\gui_record.py
Frames go to tests/output/record/<scene>/ with frames.json (cursor position and duration per frame).
"""
import json
import os
import sys
import traceback
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
SCENE = os.environ.get('CPM_SCENE', 'probe')
OUT = ROOT / 'tests' / 'output' / 'record' / SCENE
OUT.mkdir(parents=True, exist_ok=True)
for old in OUT.glob('*.png'):
    old.unlink()
config = Path(bpy.utils.user_resource('CONFIG')).resolve()
assert config.is_relative_to(ROOT / 'tests'), 'record only in a profile under tests/: ' + str(config)
bpy.context.preferences.use_preferences_save = False
bpy.context.preferences.view.show_splash = False

import addon_utils  # noqa: E402

if os.environ.get('CPM_DEV', '1') == '1':
    sys.path.insert(0, str(ROOT))
    addon_utils.enable('custom_pie_menu', default_set=True)
cpm = sys.modules[next(name for name in sys.modules if name == 'custom_pie_menu' or name.endswith('.custom_pie_menu'))]
from importlib import import_module  # noqa: E402
styled = import_module(cpm.__name__ + '.styled')

window = bpy.context.window
area = max((a for a in window.screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height)
region = next(r for r in area.regions if r.type == 'WINDOW')
sidebar = next(r for r in area.regions if r.type == 'UI')
frames = []
film = {'caption': '', 'keys': ''}
cursor = [region.x + region.width // 2, region.y + region.height // 2]
steps = []


# --- building blocks -------------------------------------------------------------------
def shot(ms=80, click=False):
    """Screenshot of the whole window with the current cursor position."""
    def run():
        name = '%04d.png' % len(frames)
        with bpy.context.temp_override(window=window, area=area):
            bpy.ops.screen.screenshot(filepath=str(OUT / name))
        frames.append({'file': name, 'cursor': list(cursor), 'ms': ms, 'click': click,
                       'height': window.height, 'caption': film['caption'], 'keys': film['keys']})
    steps.append(run)


def wait(ticks=1):
    for _ in range(ticks):
        steps.append(None)


def event(kind, value, **kw):
    def run():
        window.event_simulate(type=kind, value=value, x=cursor[0], y=cursor[1], **kw)
    steps.append(run)


def move(x, y=None, frames_count=8, ms=40):
    """Glide the cursor to window coordinates (origin bottom left), filming the way.
    x may be a function returning (x, y) when the step runs, for things drawn later."""
    # Moves are simulated one per tick so the UI follows (highlights, hover timers).
    state = {}

    def tick_factory(i):
        def run():
            if i == 0:
                state['path'] = []
                start = list(cursor)
                tx, ty = (x() if callable(x) else (x, y))
                for n in range(1, frames_count + 1):
                    t = n / frames_count
                    t = t * t * (3 - 2 * t)
                    state['path'].append((round(start[0] + (tx - start[0]) * t), round(start[1] + (ty - start[1]) * t)))
            px, py = state['path'][i]
            cursor[0], cursor[1] = px, py
            window.event_simulate(type='MOUSEMOVE', value='NOTHING', x=px, y=py)
        return run
    for i in range(frames_count):
        steps.append(tick_factory(i))
        shot(ms)


def click(x=None, y=None, button='LEFTMOUSE', hold=300):
    if x is not None:
        move(x, y)
    event(button, 'PRESS')
    wait(1)
    shot(120, click=True)
    event(button, 'RELEASE')
    wait(2)
    shot(hold)


def key(kind, ctrl=False, shift=False, alt=False, text=''):
    def run():
        mods = dict(ctrl=ctrl, shift=shift, alt=alt)
        if text:
            window.event_simulate(type=kind, value='PRESS', x=cursor[0], y=cursor[1], unicode=text, **mods)
        else:
            window.event_simulate(type=kind, value='PRESS', x=cursor[0], y=cursor[1], **mods)
        window.event_simulate(type=kind, value='RELEASE', x=cursor[0], y=cursor[1], **mods)
    steps.append(run)


KEYS = {' ': 'SPACE', '.': 'PERIOD', '_': 'MINUS', '(': 'NINE', ')': 'ZERO', '"': 'QUOTE', "'": 'QUOTE',
        '=': 'EQUAL', ',': 'COMMA', '\n': 'RET', '0': 'ZERO', '1': 'ONE', '2': 'TWO', '3': 'THREE',
        '4': 'FOUR', '5': 'FIVE', '6': 'SIX', '7': 'SEVEN', '8': 'EIGHT', '9': 'NINE', '#': 'THREE',
        ':': 'SEMI_COLON', '/': 'SLASH', '-': 'MINUS', '[': 'LEFT_BRACKET', ']': 'RIGHT_BRACKET'}


def type_text(text, every=2, ms=60):
    for n, char in enumerate(text):
        kind = KEYS.get(char, char.upper())
        if char == '\n':
            key('RET')
        else:
            key(kind, shift=char.isupper() or char in '_()":#', text=char)
        wait(1)
        if n % every == every - 1 or n == len(text) - 1:
            shot(ms)


def pie_button(name):
    """Window coordinates of a button of the open wheel, by label."""
    def find():
        wheel = styled._instances[-1]
        for group in list(wheel.groups) + list(wheel.flyouts):
            for button in group['buttons']:
                if button['name'] == name:
                    x, y, w, h = button['rect']
                    return round(wheel.region.x + x + w / 2), round(wheel.region.y + y + h / 2)
        raise LookupError('no pie button ' + name)
    return find


def hold(kind, ctrl=False, shift=False, alt=False, value='PRESS'):
    def run():
        window.event_simulate(type=kind, value=value, x=cursor[0], y=cursor[1], ctrl=ctrl, shift=shift, alt=alt)
    steps.append(run)


def reset_film():
    """Frames before this step (preparation) are left out of the animation."""
    steps.append(lambda: frames.clear())


def caption(text):
    def run():
        film['caption'] = text
    steps.append(run)


def keys_shown(text):
    def run():
        film['keys'] = text
    steps.append(run)


def do(function):
    steps.append(function)


def pause(ms, count=1):
    for _ in range(count):
        shot(ms)


def view3d():
    return bpy.context.temp_override(window=window, area=area, region=region)


# --- scenes ------------------------------------------------------------------------------
def sidebar_open(width=None):
    def run():
        space = area.spaces.active
        space.show_region_ui = True
    steps.append(run)
    wait(3)


def report_layout():
    def run():
        info = {'window': [window.width, window.height],
                'regions': {r.type: [r.x, r.y, r.width, r.height] for r in area.regions},
                'area': [area.x, area.y, area.width, area.height]}
        (OUT / 'layout.json').write_text(json.dumps(info, indent=1))
        print('LAYOUT', info)
    steps.append(run)


SCENES = {}
H = 900


def scene(function):
    SCENES[function.__name__] = function
    return function


def at(x, y):
    """Screenshot coordinates (origin top left, as in the PNG) to window coordinates."""
    return x, H - y


@scene
def probe():
    sidebar_open()
    report_layout()
    pause(100)


def setup_sidebar():
    """Custom Pie tab open and the sidebar widened (coordinates for a 1440 x 900 window)."""
    sidebar_open()
    click(*at(1169, 330))
    wait(2)
    move(*at(906, 450), frames_count=2)
    event('LEFTMOUSE', 'PRESS')
    wait(1)
    move(*at(760, 450), frames_count=2)
    event('LEFTMOUSE', 'RELEASE')
    wait(2)
    move(*at(420, 480), frames_count=2)
    wait(2)


def use_pie(button, key_name='Q', label='Ctrl + Shift + Q', ctrl=True, shift=True, start=(420, 480)):
    move(*at(*start))
    keys_shown(label)
    hold(key_name, ctrl=ctrl, shift=shift)
    wait(4)
    pause(500)
    move(pie_button(button), frames_count=10)
    pause(500)
    hold(key_name, ctrl=ctrl, shift=shift, value='RELEASE')
    keys_shown('')
    wait(4)
    pause(80)
    pause(1800)


@scene
def add_command():
    """Right-click a Blender menu item, add it to a pie, run it from the pie."""
    do(lambda: setattr(bpy.context.scene.cursor, 'location', (0, 3, 0)))
    setup_sidebar()
    reset_film()
    pause(600)
    caption('Right-click any Blender button > Add to Custom Pie Menu...')
    click(*at(270, 38))
    wait(3)
    move(*at(300, 61))
    wait(8)
    move(*at(450, 61), frames_count=5)
    move(*at(475, 247))
    wait(3)
    pause(300)
    click(button='RIGHTMOUSE')
    wait(4)
    move(*at(422, 328))
    pause(400)
    click()
    wait(4)
    caption('Choose the pie and the direction, then OK')
    move(*at(507, 412), frames_count=10)
    pause(1200)
    move(*at(362, 492))
    click()
    wait(2)
    key('ESC')
    wait(3)
    caption('Hold the shortcut, point at the button, release')
    use_pie('Add Monkey')


@scene
def add_command_editor():
    """Add a button in the editor, find a command, set its arguments, run it."""
    setup_sidebar()
    reset_film()
    pause(600)
    caption('Pick a direction on the wheel, then Add')
    click(*at(1051, 549))
    wait(2)
    click(*at(966, 434))
    wait(2)
    click(*at(845, 629))
    wait(3)
    move(*at(960, 500), frames_count=4)
    for _ in range(10):
        event('WHEELDOWNMOUSE', 'PRESS')
        wait(1)
        shot(40)
    caption('Find Blender Command searches every command')
    click(*at(960, 630))
    wait(4)
    type_text('subdivision set', every=2)
    pause(700)
    key('RET')
    wait(4)
    caption("Edit... shows the command's arguments as fields")
    click(*at(1050, 707))
    wait(5)
    pause(700)
    click(*at(985, 732))
    wait(2)
    key('A', ctrl=True)
    type_text('3')
    key('RET')
    wait(3)
    pause(700)
    click(*at(985, 826))
    wait(3)
    pause(600)
    caption('Hold the shortcut, point at the button, release')
    use_pie('Subdivision Set')


@scene
def script_button():
    """A Python script button: write the code in the Text Editor, save, run it from the pie."""
    setup_sidebar()
    reset_film()
    pause(600)
    caption('Add a button, name it, set Action to Python script')
    click(*at(1051, 549))
    wait(2)
    click(*at(966, 434))
    wait(2)
    click(*at(845, 629))
    wait(3)
    move(*at(960, 500), frames_count=4)
    for _ in range(10):
        event('WHEELDOWNMOUSE', 'PRESS')
        wait(1)
        shot(40)
    click(*at(1035, 478))
    wait(2)
    key('A', ctrl=True)
    type_text('Torus', every=2)
    key('RET')
    wait(2)
    pause(300)
    click(*at(1035, 500))
    wait(3)
    pause(300)
    click(*at(993, 545))
    wait(3)
    pause(500)
    caption('Edit in Text Editor opens the code')
    click(*at(967, 723))
    wait(5)
    pause(600)
    move(*at(500, 300))
    key('A', ctrl=True)
    type_text('import bpy\n\nbpy.ops.mesh.primitive_torus_add(location=(0, 0, 1.5))\nbpy.ops.object.shade_smooth()\n',
              every=3)
    pause(700)
    caption('Save Configuration stores the code in the button')
    click(*at(1092, 483))
    wait(3)
    pause(1000)
    caption('Back in the 3D Viewport: hold the shortcut, point, release')
    move(*at(500, 400))
    keys_shown('Shift + F5')
    key('F5', shift=True)
    wait(4)
    pause(500)
    keys_shown('')
    use_pie('Torus')


@scene
def user_pies():
    """The pies of the user's own profile copy: MAIN on 1 and SNAP AND ORIENT on the ` key."""
    def edit_mode():
        with view3d():
            bpy.ops.object.mode_set(mode='EDIT')
    do(edit_mode)
    wait(4)
    move(*at(560, 430), frames_count=2)
    reset_film()
    pause(500)
    keys_shown('1 key')
    hold('ONE')
    wait(4)
    pause(700)
    for name in ('Export for Unreal Engine', 'Make Parent', 'UV'):
        move(pie_button(name), frames_count=10)
        pause(400)
    wait(8)
    pause(900)
    for name in ('Unwrap', 'Checker'):
        move(pie_button(name), frames_count=8)
        pause(400)
    for name in ('Flip Normals', 'Wireframe', 'Separate', 'Mirror', 'Extract Faces'):
        move(pie_button(name), frames_count=10)
        pause(400)
    move(*at(560, 430), frames_count=10)
    hold('ONE', value='RELEASE')
    keys_shown('')
    wait(3)
    pause(600)
    keys_shown('` key')
    hold('ACCENT_GRAVE')
    wait(4)
    pause(700)
    for name in ('Face Snap', 'Apply Rotation', 'Global Orientation', 'Median Point PP'):
        move(pie_button(name), frames_count=10)
        pause(450)
    move(*at(560, 430), frames_count=10)
    hold('ACCENT_GRAVE', value='RELEASE')
    keys_shown('')
    wait(3)
    pause(800)


scene_module = os.environ.get('CPM_SCENE_FILE')
if scene_module:
    exec(compile(Path(scene_module).read_text(encoding='utf-8'), scene_module, 'exec'))
SCENES[SCENE]()

position = 0


def tick():
    global position
    try:
        while position < len(steps):
            step = steps[position]
            position += 1
            if step is None:
                return 0.05
            step()
            return 0.05
        (OUT / 'frames.json').write_text(json.dumps(frames, indent=1))
        print('RECORDED', len(frames), 'frames to', OUT)
        bpy.ops.wm.quit_blender()
    except Exception:
        traceback.print_exc()
        (OUT / 'frames.json').write_text(json.dumps(frames, indent=1))
        bpy.ops.wm.quit_blender()
    return None


def start():
    if hasattr(cpm, 'initialize'):
        cpm.initialize()
    bpy.app.timers.register(tick, first_interval=1.0)


bpy.app.timers.register(start, first_interval=1.5)
