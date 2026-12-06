"""Capture Blender's own 32 px icons into an atlas for the custom wheel.

Since 4.3 Blender's icons are SVG compiled into the program, without an atlas
file. This draws every icon at 200 % interface scale in a disposable window, once
over a black and once over a white background, and recovers exact colors and alpha
from the pair. Run with a test profile (BLENDER_USER_CONFIG under tests/):

blender --window-geometry 0 0 1500 950 <scene.blend> --python tests/build_icon_atlas.py

Writes custom_pie_menu/assets/blender_icons<major><minor>.png and icon_map<..>.json.
"""
import json
import math
import traceback
from pathlib import Path

import bpy
import numpy

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'custom_pie_menu' / 'assets'
assert Path(bpy.utils.user_resource('CONFIG')).resolve().is_relative_to(ROOT / 'tests')
bpy.context.preferences.use_preferences_save = False
SIZE, PITCH, COLUMNS, ROWS = 32, 40, 26, 12
TAG = str(bpy.app.version[0]) + str(bpy.app.version[1])
IDS = [i.identifier for i in bpy.types.UILayout.bl_rna.functions['prop'].parameters['icon'].enum_items
       if i.identifier != 'NONE']
PAGE = COLUMNS * ROWS
window = bpy.context.window
area = max(window.screen.areas, key=lambda a: a.width * a.height)
theme = bpy.context.preferences.themes[0]
state = {'page': 0}
icons = {}
skipped = []


class CPM_PT_icon_capture(bpy.types.Panel):
    bl_label = 'Icon capture'
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'scene'
    bl_options = {'HIDE_HEADER'}

    def draw(self, context):
        start = state['page'] * PAGE
        column = self.layout.column(align=True)
        for row_index in range(ROWS):
            row = column.row(align=True)
            row.alignment = 'LEFT'
            for identifier in IDS[start + row_index * COLUMNS:start + (row_index + 1) * COLUMNS]:
                row.label(text='', icon=identifier)


def background(value):
    theme.properties.space.back = (value,) * 3
    theme.user_interface.panel_back = (value, value, value, 1)
    area.tag_redraw()


def capture():
    path = ROOT / 'tests' / 'output' / 'icon_capture.png'
    path.parent.mkdir(parents=True, exist_ok=True)
    with bpy.context.temp_override(window=window, area=area):
        bpy.ops.screen.screenshot(filepath=str(path))
    image = bpy.data.images.load(str(path), check_existing=False)
    width, height = image.size
    data = numpy.empty(width * height * 4, dtype=numpy.float32)
    image.pixels.foreach_get(data)
    bpy.data.images.remove(image)
    return data.reshape(height, width, 4)[..., :3]


def grid_origin(alpha, count):
    """Bottom-left pixel of the bottom-left 32 px window: the grid offset holding the most
    coverage. Icons with margins leave a plateau of equal offsets; take its center."""
    region = next(r for r in area.regions if r.type == 'WINDOW')
    rows = math.ceil(count / COLUMNS)
    table = numpy.zeros((alpha.shape[0] + 1, alpha.shape[1] + 1))
    table[1:, 1:] = alpha.cumsum(0).cumsum(1)
    boxes = table[SIZE:, SIZE:] - table[:-SIZE, SIZE:] - table[SIZE:, :-SIZE] + table[:-SIZE, :-SIZE]
    cells = numpy.arange(count)
    dx, dy = cells % COLUMNS * PITCH, (rows - 1 - cells // COLUMNS) * PITCH
    # Widgets (the scene selector, other panels) form long opaque runs; icons never exceed
    # 32 px. The grid lies in the topmost band of the region free of such rows.
    opaque = alpha[:, region.x:region.x + region.width] > 0.98
    widget = numpy.zeros(alpha.shape[0], dtype=bool)
    for y in range(region.y, region.y + region.height):
        edges = numpy.flatnonzero(numpy.diff(numpy.concatenate(([0], opaque[y].astype(numpy.int8), [0]))))
        widget[y] = len(edges) and (edges[1::2] - edges[::2]).max() > 60
    band_top = band_bottom = None
    for y in range(region.y + region.height - 1, region.y - 1, -1):
        if widget[y]:
            if band_top is not None and band_top - y >= rows * PITCH:
                band_bottom = y + 1
                break
            band_top = None
        elif band_top is None:
            band_top = y + 1
    if band_bottom is None:
        band_bottom = region.y
    oys = numpy.arange(band_bottom, min(band_top - (rows - 1) * PITCH - SIZE, boxes.shape[0] - dy.max()) + 1)
    oxs = numpy.arange(region.x, min(region.x + 4 * PITCH, boxes.shape[1] - dx.max()))
    totals = boxes[oys[:, None, None] + dy, oxs[None, :, None] + dx].sum(axis=2)
    plateau = numpy.argwhere(totals >= totals.max() * 0.9995)
    row, column = plateau[:, 0], plateau[:, 1]
    best_row = int(round((row.min() + row.max()) / 2))
    best_column = int(round((column.min() + column.max()) / 2))
    return int(oxs[best_column]), int(oys[best_row])


def run():
    try:
        phase = state.get('phase', 'setup')
        if phase == 'setup':
            prefs = bpy.context.preferences
            prefs.view.ui_scale = 2.0 / (prefs.system.ui_scale / prefs.view.ui_scale)
            area.type = 'PROPERTIES'
            area.spaces.active.context = 'SCENE'
            theme.properties.space.text = (1, 1, 1)
            bpy.utils.register_class(CPM_PT_icon_capture)
            background(0)
            state['phase'] = 'black'
            return 1.0
        if phase == 'black':
            assert abs(bpy.context.preferences.system.ui_scale - 2.0) < 1e-6
            state['black'] = capture()
            background(1)
            state['phase'] = 'white'
            return 0.6
        black, white = state['black'], capture()
        alpha = numpy.clip(1 - (white - black).mean(axis=2), 0, 1)
        color = numpy.where(alpha[..., None] > 1e-3, black / numpy.maximum(alpha[..., None], 1e-3), 0)
        start = state['page'] * PAGE
        names = IDS[start:start + PAGE]
        rows = math.ceil(len(names) / COLUMNS)
        if 'top_row' not in state:
            # Every page shares the layout; measure it on the first, full page.
            ox, oy = grid_origin(alpha, len(names))
            state['top_row'] = (ox, oy + (rows - 1) * PITCH)
        ox, oy = state['top_row'][0], state['top_row'][1] - (rows - 1) * PITCH
        gap = (PITCH - SIZE) // 2
        for n, identifier in enumerate(names):
            x, y = ox + n % COLUMNS * PITCH, oy + (rows - 1 - n // COLUMNS) * PITCH
            around = alpha[y - gap:y + SIZE + gap, x - gap:x + SIZE + gap].copy()
            around[gap:gap + SIZE, gap:gap + SIZE] = 0
            if around.max() > 0.1:
                # Wide icons (some key and color-set icons) spill into the gaps; their cells are unreliable.
                skipped.append(identifier)
                continue
            cell = numpy.dstack([numpy.clip(color[y:y + SIZE, x:x + SIZE], 0, 1), alpha[y:y + SIZE, x:x + SIZE]])
            icons[identifier] = cell
        print('PAGE', state['page'], 'origin', ox, oy, 'icons', len(names))
        state['page'] += 1
        if state['page'] * PAGE < len(IDS):
            background(0)
            state['phase'] = 'black'
            return 0.6
        write_atlas()
    except Exception:
        traceback.print_exc()
    bpy.ops.wm.quit_blender()
    return None


def write_atlas():
    columns = 32
    names = [i for i in IDS if i in icons]
    rows = math.ceil(len(names) / columns)
    atlas = numpy.zeros((rows * SIZE, columns * SIZE, 4), dtype=numpy.float32)
    for index, identifier in enumerate(names):
        x, y = index % columns * SIZE, index // columns * SIZE
        atlas[y:y + SIZE, x:x + SIZE] = icons[identifier]
    print('ATLAS SKIPPED', len(skipped), skipped)
    image = bpy.data.images.new('cpm atlas', columns * SIZE, rows * SIZE, alpha=True)
    image.colorspace_settings.name = 'Non-Color'
    image.pixels.foreach_set(atlas.ravel())
    image.filepath_raw = str(ASSETS / ('blender_icons' + TAG + '.png'))
    image.file_format = 'PNG'
    image.save()
    meta = {'blender': bpy.app.version_string, 'size': SIZE, 'columns': columns,
            'icons': {identifier: index for index, identifier in enumerate(names)}}
    (ASSETS / ('icon_map' + TAG + '.json')).write_text(json.dumps(meta, indent=0), encoding='utf-8')
    validate(atlas, meta)


def validate(atlas, meta):
    """Unchanged icons must match the 4.2 atlas that ships with the add-on."""
    old_map = json.loads((ASSETS / 'icon_map.json').read_text(encoding='utf-8'))
    image = bpy.data.images.load(str(ASSETS / 'blender_icons32.png'), check_existing=False)
    width, height = image.size
    old = numpy.empty(width * height * 4, dtype=numpy.float32)
    image.pixels.foreach_get(old)
    old = old.reshape(height, width, 4)
    differences, shifts = [], {}
    padded = numpy.pad(atlas[..., 3], 3)
    for identifier, index in meta['icons'].items():
        if identifier not in old_map:
            continue
        o = old_map[identifier]
        ox, oy = o % 26 * 42 + 10, o // 26 * 42 + 10
        nx, ny = index % meta['columns'] * SIZE, index // meta['columns'] * SIZE
        reference = old[oy:oy + SIZE, ox:ox + SIZE, 3]
        differences.append((float(abs(reference - atlas[ny:ny + SIZE, nx:nx + SIZE, 3]).mean()), identifier))
        # Which small shift of the new icon fits the old one best (0, 0 = aligned capture).
        fits = {(sx, sy): float(abs(reference - padded[ny + 3 + sy:ny + 3 + sy + SIZE, nx + 3 + sx:nx + 3 + sx + SIZE]).mean())
                for sx in range(-3, 4) for sy in range(-3, 4)}
        best = min(fits, key=fits.get)
        if fits[best] < 0.05:
            shifts[best] = shifts.get(best, 0) + 1
    print('ATLAS SHIFTS', sorted(shifts.items(), key=lambda s: -s[1])[:5])
    differences.sort()
    close = sum(1 for d, _ in differences if d < 0.02)
    print('ATLAS', len(meta['icons']), 'icons; matching 4.2 alpha:', close, 'of', len(differences),
          'median diff', round(differences[len(differences) // 2][0], 4))
    print('ATLAS CHECK', 'VERTEXSEL', next(d for d, i in differences if i == 'VERTEXSEL'),
          'MESH_CUBE', next(d for d, i in differences if i == 'MESH_CUBE'))


bpy.app.timers.register(run, first_interval=1.0)
