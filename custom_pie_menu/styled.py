"""Modal pie renderer using public GPU/BLF APIs (Blender 4.2 and newer)."""
import contextlib
import importlib
import io
import json
import math
import re
import sys
import time
import traceback

import blf
import bpy
import gpu
from bpy.app.handlers import persistent
from bpy.props import StringProperty
from gpu_extras.batch import batch_for_shader

from . import assets
from .wheel_layout import (UNIT, VECTORS, build_flyout, build_groups, contains, fit_groups, hit_test,
                           toward_panel)

_instances = []
_solid = None
_image_shader = None
_shape_shader = None
_icon_map = None
# How long a pointer heading for an open list may cross other buttons before they take over.
SAFETY_SECONDS = 0.3
_atlas = None
# True while drawing into a framebuffer that stores sRGB-encoded colors. Blender then
# expects linear input (3D View, Image and Node editors in 5.x), unlike e.g. the Text Editor.
_encoding = False
ENCODING_EDITORS = {'SpaceView3D', 'SpaceImageEditor', 'SpaceNodeEditor', 'SpaceSequenceEditor', 'SpaceClipEditor'}
ALL_CORNERS = (True, True, True, True)


def addon():
    return importlib.import_module(__package__)


def srgb(color):
    return tuple(12.92 * c if c < 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055 for c in color)


def linear(color):
    return tuple(c / 12.92 if c < 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in color)


def rgba(color, alpha=1.0):
    color = tuple(color)
    return (*color[:3], (color[3] if len(color) > 3 else 1.0) * alpha)


def target(color):
    """Convert an sRGB color for the framebuffer, as Blender's built-in shaders do.

    Only the add-on's own shaders need this; BLF text and UNIFORM_COLOR convert themselves.
    """
    r, g, b, a = rgba(color)
    return (*linear((r, g, b)), a) if _encoding else (r, g, b, a)


def framebuffer_encodes(space_type):
    """Whether the region's framebuffer stores sRGB, so custom shaders must output linear.

    Blender's built-in shaders (and BLF) convert for such targets themselves; shaders
    made with GPUShaderCreateInfo do not. Writing the same gray with both kinds and
    reading the pixel back tells the targets apart; the pixel is then restored.
    """
    try:
        framebuffer = gpu.state.active_framebuffer_get()
        x, y = gpu.state.viewport_get()[:2]

        def read():
            return framebuffer.read_color(x, y, 1, 1, 4, 0, 'FLOAT').to_list()[0][0]

        saved = read()
        gpu.state.blend_set('NONE')
        shader = solid()
        batch = batch_for_shader(shader, 'TRIS', {'pos': [(0, 0), (1, 0), (1, 1), (0, 0), (1, 1), (0, 1)]})
        shader.bind()
        shader.uniform_float('color', (0.2, 0.2, 0.2, 1))
        batch.draw(shader)
        built_in = read()[0]
        rounded((0, 0, 1, 1), (0.2, 0.2, 0.2, 1), 0, blend='NONE')
        custom = read()[0]
        encodes = abs(built_in - custom) > 0.05
        # Read-back returns stored (encoded) values on some backends, decoded ones on others.
        restore = (*linear(saved[:3]), saved[3]) if encodes and abs(custom - 0.2) > 0.05 else tuple(saved)
        rounded((0, 0, 1, 1), restore, 0, blend='NONE')
        return encodes
    except Exception:
        traceback.print_exc()
        return space_type.__name__ in ENCODING_EDITORS
    finally:
        gpu.state.blend_set('ALPHA')


def lighter(color, amount):
    return tuple(min(1, c + amount) for c in color[:3])


def solid():
    global _solid
    if _solid is None:
        _solid = gpu.shader.from_builtin('UNIFORM_COLOR')
    return _solid


def texture_shader():
    global _image_shader
    if _image_shader is None:
        interface = gpu.types.GPUStageInterfaceInfo('cpm_icon_uv')
        interface.smooth('VEC2', 'uv')
        info = gpu.types.GPUShaderCreateInfo()
        info.push_constant('MAT4', 'matrix')
        info.push_constant('VEC4', 'tint')
        # x > 0.5: decode the sRGB texels for a framebuffer that expects linear colors.
        info.push_constant('VEC4', 'options')
        info.sampler(0, 'FLOAT_2D', 'image')
        info.vertex_in(0, 'VEC2', 'pos')
        info.vertex_in(1, 'VEC2', 'texCoord')
        info.vertex_out(interface)
        info.fragment_out(0, 'VEC4', 'FragColor')
        info.vertex_source('void main() { uv = texCoord; gl_Position = matrix * vec4(pos, 0.0, 1.0); }')
        info.fragment_source(
            'void main() {\n'
            '  vec4 c = texture(image, uv);\n'
            '  if (options.x > 0.5) {\n'
            '    c.rgb = mix(c.rgb / 12.92, pow((c.rgb + 0.055) / 1.055, vec3(2.4)), step(0.04045, c.rgb));\n'
            '  }\n'
            '  FragColor = c * tint;\n'
            '}\n')
        _image_shader = gpu.shader.create_from_info(info)
    return _image_shader


SHAPE_FRAGMENT = '''
float box_distance(vec2 p)
{
  vec2 half_size = rect.zw * 0.5;
  vec2 q = p - (rect.xy + half_size);
  float r = q.x > 0.0 ? (q.y > 0.0 ? shape.z : shape.y) : (q.y > 0.0 ? shape.w : shape.x);
  r = min(r, min(half_size.x, half_size.y));
  vec2 d = abs(q) - half_size + r;
  return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0) - r;
}

void main()
{
  vec4 inside = fill;
  float dist;
  if (params.y < 0.5) {
    dist = box_distance(px);
  }
  else {
    vec2 q = px - (rect.xy + rect.zw * 0.5);
    float r = length(q);
    dist = abs(r - (shape.x + shape.y) * 0.5) - (shape.y - shape.x) * 0.5;
    if (shape.w > 0.0) {
      float diff = abs(mod(atan(q.y, q.x) - shape.z + 3.14159265, 6.28318531) - 3.14159265);
      inside = mix(accent, fill, clamp((diff - shape.w) * r + 0.5, 0.0, 1.0));
    }
  }
  float coverage = clamp(0.5 - dist, 0.0, 1.0);
  vec4 color = inside;
  if (params.x > 0.0) {
    color = mix(border, inside, clamp(0.5 - dist - params.x, 0.0, 1.0));
  }
  FragColor = vec4(color.rgb, color.a * coverage);
}
'''


def shape_shader():
    """Antialiased rounded boxes and rings, drawn like Blender's own widgets."""
    global _shape_shader
    if _shape_shader is None:
        interface = gpu.types.GPUStageInterfaceInfo('cpm_shape_px')
        interface.smooth('VEC2', 'px')
        info = gpu.types.GPUShaderCreateInfo()
        info.push_constant('VEC4', 'rect')
        info.push_constant('VEC4', 'fill')
        info.push_constant('VEC4', 'border')
        # Box: corner radii (BL, BR, TR, TL). Ring: inner, outer, accent angle, half-angle.
        info.push_constant('VEC4', 'shape')
        info.push_constant('VEC4', 'accent')
        # Outline width, mode (0 box, 1 ring), viewport width and height.
        info.push_constant('VEC4', 'params')
        info.vertex_in(0, 'VEC2', 'pos')
        info.vertex_out(interface)
        info.fragment_out(0, 'VEC4', 'FragColor')
        info.vertex_source('void main() { px = pos; gl_Position = vec4(pos / params.zw * 2.0 - 1.0, 0.0, 1.0); }')
        info.fragment_source(SHAPE_FRAGMENT)
        _shape_shader = gpu.shader.create_from_info(info)
    return _shape_shader


def _shape(rect, fill, border, shape, accent, outline, mode, blend='ALPHA'):
    gpu.state.blend_set(blend)
    x, y, w, h = rect
    x0, y0, x1, y1 = x - 1, y - 1, x + w + 1, y + h + 1
    viewport = gpu.state.viewport_get()
    shader = shape_shader()
    batch = batch_for_shader(shader, 'TRIS', {'pos': [(x0, y0), (x1, y0), (x1, y1),
                                                      (x0, y0), (x1, y1), (x0, y1)]})
    shader.bind()
    shader.uniform_float('rect', (x, y, w, h))
    shader.uniform_float('fill', target(fill))
    shader.uniform_float('border', target(border or (0, 0, 0, 0)))
    shader.uniform_float('shape', shape)
    shader.uniform_float('accent', target(accent))
    shader.uniform_float('params', (outline if border else 0, mode, viewport[2], viewport[3]))
    batch.draw(shader)


def rounded(rect, fill, radius=6, border=None, corners=ALL_CORNERS, outline=1, blend='ALPHA'):
    radii = tuple(radius if corner else 0 for corner in corners)
    _shape(rect, fill, border, radii, (0, 0, 0, 0), outline, 0, blend)


def ring(center, inner, outer, fill, border=None, accent=None, angle=0, spread=0, outline=1):
    rect = (center[0] - outer, center[1] - outer, 2 * outer, 2 * outer)
    _shape(rect, fill, border, (inner, outer, angle, spread if accent else 0),
           accent or (0, 0, 0, 0), outline, 1)


def polygon(points, color):
    # BLF drawing may change the blend mode; restore it for each GPU primitive.
    gpu.state.blend_set('ALPHA')
    shader = solid()
    batch = batch_for_shader(shader, 'TRIS', {'pos': points})
    shader.bind()
    shader.uniform_float('color', color)
    batch.draw(shader)


def line(a, b, color, width=1):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if not length:
        return
    ox, oy = -dy / length * width / 2, dx / length * width / 2
    p = [(a[0] - ox, a[1] - oy), (a[0] + ox, a[1] + oy),
         (b[0] + ox, b[1] + oy), (b[0] - ox, b[1] - oy)]
    polygon([p[0], p[1], p[2], p[0], p[2], p[3]], color)


def fit_text(label, max_width):
    if max_width is not None:
        while label and blf.dimensions(0, label)[0] > max_width:
            label = label[:-2] + '…' if len(label) > 2 else ''
    return label


def text(label, x, y, size, color, max_width=None, centered=False):
    blf.size(0, max(7, size))
    label = fit_text(label, max_width)
    if centered:
        x -= blf.dimensions(0, label)[0] / 2
    # Whole pixels keep glyphs as crisp as Blender's own labels.
    blf.position(0, round(x), round(y), 0)
    blf.color(0, *color)
    blf.draw(0, label)


def text_in(label, rect, size, color, align='CENTER'):
    """Draw a label vertically centered in ``rect`` like a Blender button."""
    x, y, w, h = rect
    blf.size(0, max(7, size))
    label = fit_text(label, w)
    cap = blf.dimensions(0, 'E')[1]
    width = blf.dimensions(0, label)[0]
    left = x + (w - width) / 2 if align == 'CENTER' else x
    blf.position(0, round(left), round(y + (h - cap) / 2), 0)
    blf.color(0, *color)
    blf.draw(0, label)


def image_quad(texture, rect, color, uv=(0, 0, 1, 1)):
    gpu.state.blend_set('ALPHA')
    x, y, w, h = rect
    u0, v0, u1, v1 = uv
    shader = texture_shader()
    batch = batch_for_shader(shader, 'TRI_FAN',
                             {'pos': [(x, y), (x + w, y), (x + w, y + h), (x, y + h)],
                              'texCoord': [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]})
    shader.bind()
    shader.uniform_float('matrix', gpu.matrix.get_projection_matrix() @ gpu.matrix.get_model_view_matrix())
    shader.uniform_float('tint', target(color))
    shader.uniform_float('options', (1.0 if _encoding else 0.0, 0, 0, 0))
    shader.uniform_sampler('image', texture)
    batch.draw(shader)


def icon_sheets():
    """Bundled 32 px icon sheets, the best match for the running Blender first.

    The 5.2 sheet is captured from Blender's SVG icons (tests/build_icon_atlas.py); the
    4.2 sheet is Blender's own PNG atlas. Icons missing from one come from the other.
    """
    global _icon_map
    if _icon_map is None:
        modern = json.loads((assets.ASSETS / 'icon_map52.json').read_text(encoding='utf-8'))
        legacy = json.loads((assets.ASSETS / 'icon_map.json').read_text(encoding='utf-8'))
        sheets = [{'file': 'blender_icons52.png', 'icons': modern['icons'], 'columns': modern['columns'],
                   'pitch': modern['size'], 'offset': 0},
                  {'file': 'blender_icons32.png', 'icons': legacy, 'columns': 26, 'pitch': 42, 'offset': 10}]
        # SVG icons replaced the 4.2 artwork in Blender 4.3.
        _icon_map = sheets if bpy.app.version >= (4, 3, 0) else sheets[::-1]
    return _icon_map


def icon_cell(identifier):
    """Sheet file and bottom-left pixel of a 32 px icon; unknown icons show a question mark."""
    sheets = icon_sheets()
    sheet = next((s for s in sheets if identifier in s['icons']), None)
    if sheet is None:
        sheet, identifier = sheets[0], 'QUESTION'
    index = sheet['icons'][identifier]
    return (sheet['file'], index % sheet['columns'] * sheet['pitch'] + sheet['offset'],
            index // sheet['columns'] * sheet['pitch'] + sheet['offset'])


def atlas_pixels(name):
    global _atlas
    if _atlas is None:
        _atlas = {}
    if name not in _atlas:
        _atlas[name] = assets.pixels(assets.image_file(assets.ASSETS / name))
    return _atlas[name]


def make_texture(rgba):
    height, width = rgba.shape[:2]
    data = gpu.types.Buffer('FLOAT', width * height * 4, rgba.ravel().tolist())
    return gpu.types.GPUTexture((width, height), format='RGBA8', data=data)


def built_in_icon(identifier, size):
    name, x, y = icon_cell(identifier)
    cell = atlas_pixels(name)[y:y + 32, x:x + 32]
    return make_texture(assets.resample(cell, size, size)), size, size


def custom_icon(encoded, size):
    source = assets.pixels(assets.image_file(assets.icon_path(encoded)))
    height, width = source.shape[:2]
    factor = size / max(width, height)
    w, h = max(1, round(width * factor)), max(1, round(height * factor))
    return make_texture(assets.resample(source, w, h)), w, h


def theme_palette():
    """Colors of Blender's pie menus, dropdown menus and boxes from the active theme."""
    ui = bpy.context.preferences.themes[0].user_interface
    pie, back, row, box = ui.wcol_pie_menu, ui.wcol_menu_back, ui.wcol_menu_item, ui.wcol_box
    return {'button': rgba(pie.item), 'button_hover': rgba(pie.inner_sel), 'outline': rgba(pie.outline),
            'text': rgba(pie.text), 'text_hover': rgba(pie.text_sel), 'roundness': pie.roundness,
            'center': rgba(pie.inner), 'accent': rgba(pie.inner_sel),
            'group': rgba(box.inner), 'group_outline': rgba(box.outline),
            'menu': rgba(back.inner), 'menu_outline': rgba(back.outline), 'menu_roundness': back.roundness,
            'item_text': rgba(row.text), 'item_hover': rgba(row.inner_sel), 'item_text_hover': rgba(row.text_sel),
            'connector': None}


def block_palette(color, text_color, theme):
    """Per-block colors from the add-on's block settings, on Blender's widget shapes."""
    hover = lighter(color, 0.15)
    return {**theme, 'button': rgba(color), 'button_hover': rgba(hover),
            'outline': rgba(tuple(c * 0.6 for c in color)), 'text': rgba(text_color),
            'text_hover': rgba(text_color), 'group': rgba(tuple(c * 0.85 for c in color), 0.72),
            'group_outline': rgba(tuple(c * 0.6 for c in color), 0.72),
            'menu': rgba(color), 'menu_outline': rgba(tuple(c * 0.6 for c in color)),
            'item_text': rgba(text_color), 'item_hover': rgba(hover), 'item_text_hover': rgba(text_color),
            'connector': rgba(text_color)}


# Report lines Blender prints for operators called from Python ("Warning: ...").
REPORT_LINE = re.compile(r'^(Info|Warning): (.+)$')


def dispatch_reporting(context, menu_id, item_id):
    """Run a button and return the operator's info/warning reports as (type, message).

    Blender only prints the reports of Python-called operators to the console; the
    wheel re-reports them so they show in the status bar like a menu button's would.
    Errors arrive as exceptions. Everything printed is still echoed to the console.
    """
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            dispatch(context, menu_id, item_id)
    finally:
        output = buffer.getvalue()
        sys.stdout.write(output)
    reports = []
    for text_line in output.splitlines():
        match = REPORT_LINE.match(text_line.strip())
        if match:
            reports.append(('INFO' if match.group(1) == 'Info' else 'WARNING', match.group(2)))
    return reports


def dispatch(context, menu_id, item_id):
    cpm = addon()
    menu = cpm.find_menu(menu_id, context)
    item = cpm.find_item(menu_id, item_id, context)
    if not menu or not menu.enabled or not item or not item.enabled:
        raise ValueError('The button is no longer available')
    # The positional True is bpy.ops' "undo" flag. Without it Blender treats the call as
    # script-internal: no undo step, no registration, so no Adjust Last Operation panel.
    if item.kind == 'SCRIPT':
        return bpy.ops.cpm.run_script('INVOKE_DEFAULT', True, menu_id=menu_id, item_id=item_id)
    if item.kind == 'OPERATOR':
        _, op, props = cpm.operator_properties(item)
        if not op.poll():
            raise ValueError('Command is unavailable in this editor, selection or mode')
        result = op(cpm.call_context(item.operator_context), True, **props)
        if item.operator_context == 'ADJUST' and 'FINISHED' in result and bpy.ops.screen.redo_last.poll():
            bpy.ops.screen.redo_last('INVOKE_DEFAULT')
        return result
    return {'CANCELLED'}


class CPM_OT_styled_menu(bpy.types.Operator):
    bl_idname = 'cpm.styled_menu'
    bl_label = 'Custom Pie Wheel'
    bl_options = {'INTERNAL'}
    menu_id: StringProperty(options={'SKIP_SAVE'})
    hold_key: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def describe(self, cpm, menu, item):
        enabled, reason = True, ''
        try:
            if item.kind == 'OPERATOR':
                _, op, _ = cpm.operator_properties(item)
                if not op.poll():
                    enabled, reason = False, 'Unavailable in this mode or selection'
            elif item.kind == 'SUBMENU':
                target = cpm.find_menu(item.submenu_id)
                if not target or not target.enabled:
                    enabled, reason = False, 'Submenu is missing or disabled'
            elif item.kind == 'FLYOUT' and not cpm.visible_children(menu, item):
                enabled, reason = False, 'This submenu list has no buttons'
            if item.custom_icon:
                assets.decode_png(item.custom_icon)
        except Exception as exc:
            enabled, reason = False, str(exc)
        return {'uid': item.uid, 'name': item.name, 'kind': item.kind,
                'inline': item.inline, 'icon_only': item.icon_only,
                'icon': item.icon, 'custom_icon': bool(item.custom_icon), 'custom_png': item.custom_icon,
                'has_icon': item.icon != 'NONE' or bool(item.custom_icon) or item.icon_only,
                'enabled': enabled, 'reason': reason, 'submenu_id': item.submenu_id}

    def load_menu(self, uid):
        cpm = addon()
        menu = cpm.find_menu(uid)
        if not menu or not menu.enabled:
            raise ValueError('Menu is missing or disabled')
        cpm.ensure_sectors(menu)
        self.current_id, self.title, self.boxed = uid, menu.name, menu.boxed
        self.ui_scale = max(0.5, bpy.context.preferences.system.ui_scale)
        self.font_points = bpy.context.preferences.ui_styles[0].widget.points
        theme = theme_palette()
        self.theme = theme
        use_theme = menu.palette == 'THEME'
        index = cpm.item_index(menu)
        sectors = []
        self.children = {}
        with bpy.context.temp_override(window=self.window, area=self.area, region=self.region):
            for item in menu.items:
                parent = cpm.item_parent(menu, item, index)
                if item.enabled and parent is not None and parent.kind == 'FLYOUT':
                    self.children.setdefault(parent.uid, []).append(self.describe(cpm, menu, item))
            for sector in menu.sectors:
                items = [self.describe(cpm, menu, item) for item in menu.items
                         if item.enabled and item.direction == sector.direction
                         and cpm.top_level(menu, item, index)]
                color, text_color = srgb(sector.color), srgb(sector.text_color)
                # Theme colors use one opacity for the whole wheel; block colors keep their own.
                opacity = menu.opacity if use_theme else sector.opacity
                sectors.append({'direction': sector.direction, 'distance': sector.distance,
                                'color': color, 'opacity': opacity, 'text_color': text_color,
                                'palette': theme if use_theme else block_palette(color, text_color, theme),
                                'items': items})
        self.groups = build_groups(sectors, self.origin, self.ui_scale, menu.scale, menu.boxed,
                                   lambda label: self.measure(label, self.ui_scale))
        self.center, fit = fit_groups(self.groups, self.origin, self.region.width, self.region.height,
                                      margin=12 * self.ui_scale)
        self.draw_scale = self.ui_scale * fit
        self.angle_select = menu.angle_select
        self.threshold = bpy.context.preferences.view.pie_menu_threshold * self.draw_scale
        self.flyouts = []
        self.safe_from = self.safe_until = None
        self.load_icons()
        self.hover = None
        self.submenu_hover = None
        self.hover_anchor = None

    def load_icons(self):
        """Build every icon at its exact on-screen pixel size, outside the draw callback."""
        size = max(8, round(16 * self.draw_scale))
        self.icon_size = size
        self.icons = {}
        buttons = [b for g in self.groups for b in g['buttons']]
        buttons += [b for items in self.children.values() for b in items]
        wanted = {('ICON', 'TRIA_RIGHT'), ('ICON', 'TRIA_LEFT')}
        for button in buttons:
            if button['custom_png']:
                wanted.add(('PNG', button['custom_png']))
            elif button['has_icon']:
                wanted.add(('ICON', button['icon'] if button['icon'] != 'NONE' else 'DOT'))
        for key in wanted:
            try:
                kind, value = key
                self.icons[key] = built_in_icon(value, size) if kind == 'ICON' else custom_icon(value, size)
            except Exception:
                traceback.print_exc()

    def measure(self, label, scale=None):
        blf.size(0, self.font_points * (scale or self.draw_scale))
        return blf.dimensions(0, label)[0]

    def group_for(self, direction):
        return next((g for g in self.groups if g.get('direction') == direction), None)

    def locate(self, point):
        """Topmost button under the point and its level (0 wheel, n = nth open list)."""
        for level in range(len(self.flyouts), 0, -1):
            for button in self.flyouts[level - 1]['buttons']:
                if button['kind'] != 'SEPARATOR' and contains(button['rect'], point):
                    return button, level
        button = hit_test(self.groups, point)
        if button is None and self.angle_select and not self.in_flyout(point):
            button = self.by_direction(point)
        return (button, 0) if button else (None, None)

    def by_direction(self, point):
        """Built-in pie selection: beyond the threshold, the block nearest to the pointer's
        direction is chosen when it holds a single button (sub-layouts are not, as in Blender)."""
        dx, dy = point[0] - self.center[0], point[1] - self.center[1]
        groups = [g for g in self.groups if g['opacity'] > 0 and g.get('direction') in VECTORS]
        if math.hypot(dx, dy) < self.threshold or not groups:
            return None
        angle = math.atan2(dy, dx)

        def offset(group):
            vx, vy = VECTORS[group['direction']]
            return abs((math.atan2(vy, vx) - angle + math.pi) % math.tau - math.pi)

        buttons = [b for b in min(groups, key=offset)['buttons'] if b['kind'] != 'SEPARATOR']
        return buttons[0] if len(buttons) == 1 else None

    def pick(self, point):
        # Opening a submenu must not select a child underneath the stationary
        # pointer. Require a small deliberate move before arming its buttons.
        if self.hover_anchor is not None:
            if math.dist(point, self.hover_anchor) < 6 * self.draw_scale:
                return None, None
            self.hover_anchor = None
        return self.locate(point)

    def button_at(self, point):
        return self.pick(point)[0]

    def in_flyout(self, point):
        return any(contains(panel['rect'], point) for panel in self.flyouts)

    def open_flyout(self, button, level):
        items = self.children.get(button['uid'], [])
        if not items:
            return
        direction = button.get('direction', 'E')
        if level:
            side = self.flyouts[level - 1]['side']
        else:
            side = 'LEFT' if VECTORS.get(direction, (1, 0))[0] < 0 else 'RIGHT'
        panel = build_flyout(items, button['rect'], side, self.draw_scale, self.measure,
                             (self.region.width, self.region.height), 8 * self.draw_scale)
        for child in panel['buttons']:
            child['direction'] = direction
        panel.update(owner=button['uid'], direction=direction)
        self.flyouts.append(panel)

    def set_hover(self, button, level):
        """Hover a button; lists open on hover and stay open while crossing empty space."""
        if button is not None:
            keep = (button['kind'] == 'FLYOUT' and level < len(self.flyouts) and
                    self.flyouts[level]['owner'] == button['uid'])
            del self.flyouts[level + (1 if keep else 0):]
            if button['kind'] == 'FLYOUT' and button['enabled'] and not keep:
                self.open_flyout(button, level)
        self.hover = button

    def heading_to_list(self, button, level, point):
        """Keep an open list while the pointer crosses other buttons on its way there.

        Like Blender's menus: the list survives while the pointer stays inside the
        triangle from where it left toward the list, for at most SAFETY_SECONDS.
        """
        if (button is None or level >= len(self.flyouts) or
                self.flyouts[level]['owner'] == button['uid'] or self.safe_from is None):
            self.safe_until = None
            return False
        now = time.monotonic()
        if self.safe_until is None:
            self.safe_until = now + SAFETY_SECONDS
        return now < self.safe_until and toward_panel(point, self.safe_from, self.flyouts[level])

    def update_hover(self, point):
        self.mouse = point
        button, level = self.pick(point)
        if self.heading_to_list(button, level, point):
            return
        self.safe_from, self.safe_until = point, None
        if button is None and self.flyouts and math.dist(point, self.center) < 22 * self.draw_scale:
            # Returning to the center closes every open list.
            self.flyouts.clear()
        self.set_hover(button, level)
        target = self.hover if self.hover and self.hover['enabled'] and self.hover['kind'] == 'SUBMENU' else None
        if target:
            if self.submenu_hover is None or self.submenu_hover[0] != target['uid']:
                self.submenu_hover = (target['uid'], time.monotonic())
        else:
            self.submenu_hover = None

    def enter_submenu(self, button):
        previous = self.current_id
        try:
            self.load_menu(button['submenu_id'])
        except Exception as exc:
            self.report({'WARNING'}, str(exc))
            return False
        self.stack.append(previous)
        if self.hold_key:
            self.hover_anchor = self.mouse
        self.area.tag_redraw()
        return True

    def invoke(self, context, event):
        if bpy.app.background or not context.area:
            self.report({'WARNING'}, 'Custom wheels need an interactive editor')
            return {'CANCELLED'}
        self.window, self.area = context.window, context.area
        self.region = next((r for r in self.area.regions if r.type == 'WINDOW'), None)
        if not self.region:
            self.report({'WARNING'}, 'This editor has no drawing region')
            return {'CANCELLED'}
        self.origin = (event.mouse_x - self.region.x, event.mouse_y - self.region.y)
        self.mouse = self.origin
        self.stack, self.closed, self.draw_error = [], False, ''
        self.handler, self.timer, self.encoding = None, None, None
        self.space_type = type(context.space_data)
        try:
            self.load_menu(self.menu_id)
            solid()
            texture_shader()
            shape_shader()
            self.handler = self.space_type.draw_handler_add(self.draw_overlay, (), 'WINDOW', 'POST_PIXEL')
            self.timer = context.window_manager.event_timer_add(0.1, window=context.window)
            context.window_manager.modal_handler_add(self)
        except Exception as exc:
            self.cleanup()
            self.report({'ERROR'}, str(exc)[:250])
            return {'CANCELLED'}
        _instances.append(self)
        if self.hold_key:
            self.area.header_text_set('Custom Pie: hold ' + self.hold_key + ' · hover · release to run · Esc / RMB cancel')
        else:
            self.area.header_text_set('Custom Pie: click a button · Esc back · RMB close · Tab / Enter select')
        self.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def is_hot(self, button):
        hovered = self.hover is not None and self.hover['uid'] == button['uid']
        return hovered or any(panel['owner'] == button['uid'] for panel in self.flyouts)

    def draw_icon(self, button, x, y, color):
        key = ('PNG', button['custom_png']) if button['custom_png'] else (
            'ICON', button['icon'] if button['icon'] != 'NONE' else 'DOT')
        entry = self.icons.get(key)
        if not entry:
            return
        texture, w, h = entry
        size = self.icon_size
        # Exact texel-to-pixel mapping: a whole-pixel origin and the texture's own size.
        tint = (1, 1, 1, color[3]) if key[0] == 'PNG' else color
        image_quad(texture, (round(x + (size - w) / 2), round(y + (size - h) / 2), w, h), tint)

    def draw_arrow(self, name, x, y, color):
        entry = self.icons.get(('ICON', name))
        if entry:
            image_quad(entry[0], (round(x), round(y), entry[1], entry[2]), color)

    def draw_pie_button(self, button, palette, alpha):
        scale = self.draw_scale
        x, y, w, h = button['rect']
        hot = self.is_hot(button)
        rounded(button['rect'], rgba(palette['button_hover'] if hot else palette['button'], alpha),
                palette['roundness'] * UNIT * 0.5 * scale,
                border=rgba(palette['outline'], alpha), corners=button.get('corners', ALL_CORNERS),
                outline=max(1, round(scale)))
        foreground = rgba(palette['text_hover'] if hot else palette['text'],
                          alpha * (1 if button['enabled'] else 0.5))
        size = self.icon_size
        left, right = x + 6 * scale, x + w - 6 * scale
        if button['has_icon']:
            ix = x + (w - size) / 2 if button['icon_only'] else left
            self.draw_icon(button, ix, y + (h - size) / 2, foreground)
            left += size + 4 * scale
        if button['kind'] == 'FLYOUT':
            arrow = 'TRIA_LEFT' if VECTORS.get(button.get('direction'), (1, 0))[0] < 0 else 'TRIA_RIGHT'
            self.draw_arrow(arrow, right - size, y + (h - size) / 2, foreground)
            right -= size
        elif button['kind'] == 'SUBMENU':
            ring((right - 5 * scale, y + h / 2), 2 * scale, 4 * scale, foreground)
            right -= 12 * scale
        if not button['icon_only']:
            text_in(button['name'], (left, y, right - left, h), self.font_points * scale, foreground)

    def draw_flyout(self, panel):
        scale = self.draw_scale
        group = self.group_for(panel['direction'])
        palette = group['palette'] if group else self.theme
        alpha = group['opacity'] if group else 1
        rounded(panel['rect'], rgba(palette['menu'], alpha), palette['menu_roundness'] * UNIT * 0.5 * scale,
                border=rgba(palette['menu_outline'], alpha), outline=max(1, round(scale)))
        size = self.icon_size
        for button in panel['buttons']:
            x, y, w, h = button['rect']
            if button['kind'] == 'SEPARATOR':
                line((x + 4 * scale, y + h / 2), (x + w - 4 * scale, y + h / 2),
                     rgba(palette['menu_outline'], alpha), max(1, round(scale)))
                continue
            hot = self.is_hot(button)
            if hot:
                rounded(button['rect'], rgba(palette['item_hover'], alpha), 4 * scale)
            foreground = rgba(palette['item_text_hover'] if hot else palette['item_text'],
                              alpha * (1 if button['enabled'] else 0.5))
            left = x + 6 * scale
            if button['has_icon']:
                self.draw_icon(button, left, y + (h - size) / 2, foreground)
            left += panel['icon_column']
            right = x + w - 4 * scale
            if button['kind'] == 'FLYOUT':
                arrow = 'TRIA_LEFT' if panel['side'] == 'LEFT' else 'TRIA_RIGHT'
                self.draw_arrow(arrow, right - size, y + (h - size) / 2, foreground)
                right -= size + 2 * scale
            elif button['kind'] == 'SUBMENU':
                ring((right - 5 * scale, y + h / 2), 2 * scale, 4 * scale, foreground)
                right -= 12 * scale
            text_in(button['name'], (left, y, right - left, h), self.font_points * scale, foreground, 'LEFT')

    def draw_center(self):
        scale, theme = self.draw_scale, self.theme
        dx, dy = self.mouse[0] - self.center[0], self.mouse[1] - self.center[1]
        pointing = math.hypot(dx, dy) > 10 * scale
        ring(self.center, 10 * scale, 19 * scale, theme['center'], border=theme['outline'],
             accent=theme['accent'] if pointing else None, angle=math.atan2(dy, dx),
             spread=math.pi / 8, outline=max(1, round(scale)))
        if self.stack:
            text('‹', self.center[0], self.center[1] - 6 * scale, 18 * scale, theme['text'], centered=True)
        text(self.title, self.center[0], self.center[1] + 26 * scale,
             self.font_points * scale, theme['text'], max_width=180 * scale, centered=True)
        if self.hover:
            label = self.hover['name']
            if self.hover['reason']:
                label += ' — ' + self.hover['reason']
            text(label, self.center[0], max(10, self.center[1] - 36 * scale),
                 (self.font_points - 1) * scale, theme['text'], max_width=360 * scale, centered=True)

    def draw_overlay(self):
        if self.closed or self.draw_error:
            return
        if bpy.context.area != self.area or bpy.context.region != self.region:
            return
        global _encoding
        previous_blend = gpu.state.blend_get()
        try:
            gpu.state.blend_set('ALPHA')
            if self.encoding is None:
                _encoding = False
                self.encoding = framebuffer_encodes(self.space_type)
            _encoding = self.encoding
            scale = self.draw_scale
            for group in self.groups:
                alpha, palette = group['opacity'], group['palette']
                if alpha <= 0:
                    continue
                x, y, w, h = group['rect']
                if palette['connector']:
                    dx, dy = VECTORS[group['direction']]
                    anchor = (max(x, min(self.center[0], x + w)), max(y, min(self.center[1], y + h)))
                    start = (self.center[0] + dx * 21 * scale, self.center[1] + dy * 21 * scale)
                    line(start, anchor, rgba(palette['connector'], 0.14 * alpha), scale)
                if self.boxed:
                    rounded(group['rect'], rgba(palette['group'], alpha), palette['roundness'] * UNIT * 0.5 * scale,
                            border=rgba(palette['group_outline'], alpha))
                for button in group['buttons']:
                    if button['kind'] != 'SEPARATOR':
                        self.draw_pie_button(button, palette, alpha)
            self.draw_center()
            for panel in self.flyouts:
                self.draw_flyout(panel)
        except Exception as exc:
            traceback.print_exc()
            self.draw_error = str(exc)
        finally:
            gpu.state.blend_set(previous_blend)

    def activate(self, button, context):
        if not button or not button['enabled'] or button['kind'] in {'FLYOUT', 'SEPARATOR'}:
            return {'RUNNING_MODAL'}
        if button['kind'] == 'SUBMENU':
            self.enter_submenu(button)
            return {'RUNNING_MODAL'}
        menu_id, item_id = self.current_id, button['uid']
        window, area, region = self.window, self.area, self.region
        self.cleanup()
        try:
            with context.temp_override(window=window, area=area, region=region):
                for kind, message in dispatch_reporting(context, menu_id, item_id):
                    self.report({kind}, message)
        except Exception as exc:
            self.report({'ERROR'}, str(exc)[:300])
        return {'FINISHED'}

    def modal(self, context, event):
        if self.closed:
            return {'CANCELLED'}
        if self.draw_error:
            self.report({'ERROR'}, 'Wheel drawing failed: ' + self.draw_error[:200])
            self.cleanup()
            return {'CANCELLED'}
        if self.area not in list(self.window.screen.areas) or type(self.area.spaces.active) != self.space_type:
            self.cleanup()
            return {'CANCELLED'}
        if event.type == 'WINDOW_DEACTIVATE' or (event.type == 'RIGHTMOUSE' and event.value == 'PRESS'):
            self.cleanup()
            return {'CANCELLED'}
        if self.hold_key and event.type == self.hold_key:
            if event.value == 'RELEASE':
                # Read the actual release coordinates, rather than a cached hover
                # or keyboard focus that could point at a different button.
                point = (event.mouse_x - self.region.x, event.mouse_y - self.region.y)
                button = self.button_at(point)
                if button and button['enabled'] and button['kind'] not in {'SUBMENU', 'SEPARATOR', 'FLYOUT'}:
                    return self.activate(button, context)
                self.cleanup()
                return {'CANCELLED'}
            # Swallow key repeat. Only the main invocation key's RELEASE commits;
            # releasing Ctrl/Shift/Alt first must not close the wheel.
            return {'RUNNING_MODAL'}
        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            self.update_hover((event.mouse_x - self.region.x, event.mouse_y - self.region.y))
            self.area.tag_redraw()
        elif event.type == 'TIMER' and self.safe_until is not None and time.monotonic() >= self.safe_until:
            # The pointer rested on another button: let it take over from the open list.
            self.update_hover(self.mouse)
            self.area.tag_redraw()
        if (self.hold_key and event.type == 'TIMER' and self.submenu_hover and
            self.hover and self.hover['uid'] == self.submenu_hover[0] and
            time.monotonic() - self.submenu_hover[1] >= 0.35):
            self.enter_submenu(self.hover)
        if event.value == 'PRESS':
            if event.type == 'ESC':
                if self.flyouts and not self.hold_key:
                    self.flyouts.pop()
                    self.area.tag_redraw()
                elif self.stack and not self.hold_key:
                    self.load_menu(self.stack.pop())
                    self.area.tag_redraw()
                else:
                    self.cleanup()
                    return {'CANCELLED'}
            elif event.type == 'LEFTMOUSE':
                point = (event.mouse_x - self.region.x, event.mouse_y - self.region.y)
                button = self.button_at(point)
                if self.hold_key:
                    self.update_hover(point)
                    if button and button['enabled'] and button['kind'] == 'SUBMENU':
                        self.enter_submenu(button)
                    self.area.tag_redraw()
                    return {'RUNNING_MODAL'}
                if button:
                    if button['kind'] == 'FLYOUT':
                        self.update_hover(point)
                        self.area.tag_redraw()
                    return self.activate(button, context)
                if self.in_flyout(point):
                    return {'RUNNING_MODAL'}
                if math.dist(point, self.center) < 22 * self.draw_scale and self.stack:
                    self.load_menu(self.stack.pop())
                    self.area.tag_redraw()
                else:
                    self.cleanup()
                    return {'CANCELLED'}
            elif event.type == 'TAB' and not self.hold_key:
                levels = [(b, 0) for g in self.groups if g['opacity'] > 0 for b in g['buttons']]
                levels += [(b, n + 1) for n, panel in enumerate(self.flyouts) for b in panel['buttons']]
                levels = [(b, n) for b, n in levels if b['enabled'] and b['kind'] != 'SEPARATOR']
                if levels:
                    index = next((n for n, (b, _) in enumerate(levels)
                                  if self.hover and b['uid'] == self.hover['uid']), -1)
                    self.set_hover(*levels[(index + (-1 if event.shift else 1)) % len(levels)])
                    self.area.tag_redraw()
            elif event.type in {'RET', 'NUMPAD_ENTER', 'SPACE'} and not self.hold_key:
                return self.activate(self.hover, context)
        return {'RUNNING_MODAL'}

    def cleanup(self):
        self.closed = True
        if self.handler is not None:
            self.space_type.draw_handler_remove(self.handler, 'WINDOW')
            self.handler = None
        if self.timer is not None:
            bpy.context.window_manager.event_timer_remove(self.timer)
            self.timer = None
        if self in _instances:
            _instances.remove(self)
        try:
            self.area.header_text_set(None)
            self.area.tag_redraw()
        except (ReferenceError, AttributeError):
            pass

    def cancel(self, context):
        self.cleanup()


@persistent
def close_all(*args):
    for instance in list(_instances):
        instance.cleanup()


def register():
    bpy.utils.register_class(CPM_OT_styled_menu)
    bpy.app.handlers.load_pre.append(close_all)


def unregister():
    global _solid, _image_shader, _shape_shader, _atlas, _icon_map
    close_all()
    if close_all in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(close_all)
    if CPM_OT_styled_menu.is_registered:
        bpy.utils.unregister_class(CPM_OT_styled_menu)
    _solid = _image_shader = _shape_shader = _atlas = _icon_map = None
