"""Hover submenu lists, grouped button tree and Blender-standard wheel layout (1.2)."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import addon_utils
import bpy

ROOT = Path(__file__).resolve().parents[1]
assert Path(bpy.utils.user_resource('CONFIG')).resolve().is_relative_to(ROOT / 'tests')
sys.path.insert(0, str(ROOT))
addon_utils.enable('custom_pie_menu', default_set=True)
import custom_pie_menu as cpm
from custom_pie_menu import assets, styled
from custom_pie_menu.wheel_layout import UNIT, build_flyout, build_groups, round_corners
cpm.initialize()
prefs = cpm.preferences()
menu = prefs.menus[0]
assert prefs.schema_version == cpm.SCHEMA_VERSION and menu.palette == 'THEME'

# The example menu carries a UV list whose buttons stay off the pie.
uv = next(i for i in menu.items if i.kind == 'FLYOUT')
children = cpm.child_items(menu, uv.uid)
assert [c.name for c in children] == ['Unwrap', 'Smart UV Project', 'Mark Seam', 'Clear Seam']
assert all(not cpm.top_level(menu, c) for c in children) and cpm.top_level(menu, uv)
tree = cpm.direction_tree(menu, 'SE')
assert [(i.name, d) for i, d in tree][:2] == [('Frame selected', 0), ('UV', 0)]
assert [d for _, d in tree[2:]] == [1, 1, 1, 1]
for child in children:
    cpm.operator_properties(child)
print('PASS: example UV list with valid operators, nested under its owner')

# Editor actions: add to list, sibling-only moves, deep duplicate and deep removal.
# Collection edits reallocate items, so the checks look buttons up by ID each time.
uv_id = uv.uid


def by_name(name):
    return next(i for i in menu.items if i.name == name)


def select(item):
    menu.active_item = next(n for n, i in enumerate(menu.items) if i.uid == item.uid)


def uv_children():
    return cpm.child_items(menu, uv_id)


prefs.active_menu = 0
select(uv)
assert bpy.ops.cpm.item_edit(action='ADD_CHILD') == {'FINISHED'}
added = cpm.selected_item(menu)
assert added.parent_id == uv_id and added.direction == 'SE'
added.name = 'Pack Islands'
added.operator_id = 'uv.pack_islands'
assert bpy.ops.cpm.item_edit(action='UP') == {'FINISHED'}
names = [c.name for c in uv_children()]
assert names[-2:] == ['Pack Islands', 'Clear Seam'], names
select(by_name('Unwrap'))
assert bpy.ops.cpm.item_edit(action='UP') == {'FINISHED'}
assert uv_children()[0].name == 'Unwrap', 'first child stays first'
top_before = [i.name for i, d in cpm.direction_tree(menu, 'SE') if not d]
select(by_name('UV'))
assert bpy.ops.cpm.item_edit(action='DUPLICATE') == {'FINISHED'}
copy = cpm.selected_item(menu)
copy_id = copy.uid
assert copy.kind == 'FLYOUT' and copy.name == 'UV (copy)' and cpm.top_level(menu, copy)
assert [i.name for i, d in cpm.direction_tree(menu, 'SE') if not d] == top_before + ['UV (copy)']
copied = cpm.child_items(menu, copy_id)
assert [c.name for c in copied] == [c.name for c in uv_children()]
assert {c.uid for c in copied}.isdisjoint(c.uid for c in uv_children())
count, removed = len(menu.items), len(copied) + 1
assert bpy.ops.cpm.item_edit(action='REMOVE') == {'FINISHED'}
assert len(menu.items) == count - removed
assert all(i.parent_id != copy_id and i.uid != copy_id for i in menu.items)
print('PASS: add to list, sibling moves, deep duplicate and deep removal')

# Moving buttons into and out of a list keeps the pie direction consistent.
select(by_name('Smooth'))
assert bpy.ops.cpm.set_parent(choice=uv_id) == {'FINISHED'}
assert by_name('Smooth').parent_id == uv_id and by_name('Smooth').direction == 'SE'
assert bpy.ops.cpm.set_parent(choice=cpm.ROOT_PARENT) == {'FINISHED'}
assert by_name('Smooth').parent_id == '' and by_name('Smooth').direction == 'SE'
by_name('Smooth').direction = 'NE'
select(by_name('UV'))
try:
    bpy.ops.cpm.set_parent(choice=uv_id)
except (TypeError, RuntimeError):
    pass
assert by_name('UV').parent_id == '', 'a list cannot contain itself'
uv = by_name('UV')
print('PASS: buttons move between the pie and lists without cycles')


def place(name, mode, target='', direction=''):
    select(by_name(name))
    assert bpy.ops.cpm.pick_up(index=menu.active_item) == {'FINISHED'} and menu.moving == by_name(name).uid
    target_id = by_name(target).uid if target else ''
    return bpy.ops.cpm.place(mode=mode, target=target_id, direction=direction)


assert place('Face', 'INTO', 'UV') == {'FINISHED'} and not menu.moving
assert by_name('Face').parent_id == uv_id and by_name('Face').direction == 'SE'
assert uv_children()[-1].name == 'Face'
assert place('Face', 'AFTER', 'Unwrap') == {'FINISHED'}
assert [c.name for c in uv_children()][:2] == ['Unwrap', 'Face']
assert place('Face', 'DIRECTION', direction='W') == {'FINISHED'}
assert by_name('Face').parent_id == '' and [i.name for i, d in cpm.direction_tree(menu, 'W')][0] == 'Face'
assert place('UV', 'DIRECTION', direction='N') == {'FINISHED'}
assert all(i.direction == 'N' for i, _ in cpm.subtree(menu, by_name('UV')))
try:
    result = place('UV', 'INTO', 'UV')
except RuntimeError:
    result = {'CANCELLED'}
assert result == {'CANCELLED'} and by_name('UV').parent_id == '' and not menu.moving
assert place('UV', 'AFTER', 'Frame selected') == {'FINISHED'}
assert [i.name for i, d in cpm.direction_tree(menu, 'SE') if not d] == ['Frame selected', 'UV']
assert place('Face', 'DIRECTION', direction='E') == {'FINISHED'} and by_name('Face').direction == 'E'
select(by_name('Edge'))
assert bpy.ops.cpm.pick_up(index=menu.active_item) == {'FINISHED'}
assert bpy.ops.cpm.place(mode='CANCEL') == {'FINISHED'} and not menu.moving and by_name('Edge').direction == 'S'
print('PASS: pick up and place after buttons, into lists and into directions')

# Grouping UI state.
assert bpy.ops.cpm.fold_direction(direction='SE') == {'FINISHED'} and 'SE' in menu.folded
assert bpy.ops.cpm.select_direction(direction='SE') == {'FINISHED'} and 'SE' not in menu.folded
assert cpm.selected_item(menu).direction == 'SE' and cpm.top_level(menu, cpm.selected_item(menu))
print('PASS: per-direction folding and selection')

# Export / import remaps parents together with buttons; old exports still import.
outdir = ROOT / 'tests' / 'output' / (str(bpy.app.version[0]) + '.' + str(bpy.app.version[1]))
outdir.mkdir(parents=True, exist_ok=True)
export = outdir / 'flyout.json'
assert bpy.ops.cpm.export_menus(filepath=str(export)) == {'FINISHED'}
document = json.loads(export.read_text(encoding='utf-8'))
assert document['version'] == 3
start = len(prefs.menus)
assert bpy.ops.cpm.import_menus(filepath=str(export)) == {'FINISHED'}
menu = prefs.menus[0]
imported = prefs.menus[start]
new_uv = next(i for i in imported.items if i.kind == 'FLYOUT')
assert new_uv.uid != uv_id and len(cpm.child_items(imported, new_uv.uid)) == len(uv_children())
assert imported.palette == 'THEME'
looped = json.loads(json.dumps(document))
items = looped['menus'][0]['items']
items[0]['parent_id'], items[1]['parent_id'] = items[1]['uid'], items[0]['uid']
cpm.append_menus(prefs, cpm.validate_document(looped))
assert any(cpm.top_level(prefs.menus[-1], i) for i in list(prefs.menus[-1].items)[:2]), 'loops are repaired'
legacy = json.loads(json.dumps(document))
legacy['version'] = 2
for m in legacy['menus']:
    m.pop('palette')
    m['sectors'][0]['color'] = [0.5, 0.1, 0.1]
    for item in m['items']:
        item.pop('parent_id')
        if item['kind'] == 'FLYOUT':
            item['kind'] = 'OPERATOR'
cpm.append_menus(prefs, cpm.validate_document(legacy))
assert prefs.menus[-1].palette == 'BLOCKS', 'customized pre-1.2 colors are kept'
bad = json.loads(json.dumps(document))
bad['menus'][0]['palette'] = 'NEON'
try:
    cpm.validate_document(bad)
except ValueError:
    pass
else:
    raise AssertionError('Invalid palette accepted')
print('PASS: export/import remap list parents, repair loops and keep legacy colors')

# Blender-standard geometry: UI_UNIT rows, aligned blocks with outer corners rounded.
sample = {'uid': 'a', 'name': 'Rotate', 'kind': 'OPERATOR', 'inline': False,
          'has_icon': True, 'icon_only': False, 'enabled': True}
rows = [{**sample, 'uid': 'a'}, {**sample, 'uid': 'b', 'inline': True}, {**sample, 'uid': 'c'}]
groups = build_groups([{'direction': 'W', 'distance': 100, 'opacity': 1, 'items': rows}],
                      (500, 400), 1, 1.1, False, lambda s: len(s) * 7)
buttons = groups[0]['buttons']
assert all(abs(b['rect'][3] - UNIT * 1.1) < 1e-6 for b in buttons)
assert buttons[0]['corners'] == (False, False, False, True)
assert buttons[1]['corners'] == (False, False, True, False)
assert buttons[2]['corners'] == (True, True, False, False)
assert round_corners([[(sample, 10)]]) == [[(True, True, True, True)]]
print('PASS: pie buttons use UI_UNIT height and Blender aligned-block corners')

# Lists open beside their button, flip at the region edge and stay on screen.
items = [{**sample, 'uid': str(n), 'name': 'Item ' + str(n)} for n in range(4)]
panel = build_flyout(items, (100, 200, 80, 22), 'RIGHT', 1, lambda s: len(s) * 7, (800, 600))
x, y, w, h = panel['rect']
assert panel['side'] == 'RIGHT' and x >= 180 and abs(panel['buttons'][0]['rect'][1] + 20 - 222) < 1e-6
panel = build_flyout(items, (700, 20, 80, 22), 'RIGHT', 1, lambda s: len(s) * 7, (800, 600))
x, y, w, h = panel['rect']
assert panel['side'] == 'LEFT' and x + w <= 700 and y >= 8
print('PASS: list placement beside the button, edge flipping and clamping')

# Production hover logic on a mocked wheel: open on hover, keep while crossing empty
# space, run a child on release, close at the center, ignore release on the owner.
area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
region = next(r for r in area.regions if r.type == 'WINDOW')


class Wheel:
    safe_from = safe_until = None
    angle_select, threshold = False, 12
    for _name in ('modal', 'button_at', 'pick', 'locate', 'in_flyout', 'open_flyout', 'by_direction',
                  'set_hover', 'heading_to_list', 'update_hover', 'enter_submenu'):
        locals()[_name] = getattr(styled.CPM_OT_styled_menu, _name)

    def __init__(self):
        self.window, self.area, self.region = bpy.context.window, area, region
        self.space_type = type(area.spaces.active)
        self.closed, self.draw_error, self.hold_key = False, '', 'Q'
        self.draw_scale, self.current_id, self.stack = 1, 'root', []
        owner = {**sample, 'uid': 'UV', 'name': 'UV', 'kind': 'FLYOUT', 'rect': (300, 300, 80, 22),
                 'direction': 'E', 'reason': '', 'submenu_id': ''}
        other = {**owner, 'uid': 'Other', 'kind': 'OPERATOR', 'rect': (300, 250, 80, 22)}
        self.groups = [{'direction': 'E', 'opacity': 1, 'buttons': [owner, other]}]
        nested = {**sample, 'uid': 'More', 'name': 'More', 'kind': 'FLYOUT', 'reason': '', 'submenu_id': ''}
        self.children = {'UV': [{**sample, 'uid': 'Unwrap', 'name': 'Unwrap', 'reason': ''}, nested],
                         'More': [{**sample, 'uid': 'Deep', 'name': 'Deep', 'reason': ''}]}
        self.flyouts = []
        self.hover = self.submenu_hover = self.hover_anchor = None
        self.mouse, self.center, self.executed = (0, 0), (200, 300), []

    def measure(self, label, scale=None):
        return len(label) * 7

    def cleanup(self):
        self.closed = True

    def report(self, *args):
        raise AssertionError(args)

    def activate(self, target, context):
        self.executed.append(target['uid'])
        self.cleanup()
        return {'FINISHED'}


def move(wheel, x, y):
    wheel.modal(bpy.context, SimpleNamespace(type='MOUSEMOVE', value='NOTHING', mouse_x=region.x + x,
                                             mouse_y=region.y + y, shift=False))


def release(wheel, x, y):
    return wheel.modal(bpy.context, SimpleNamespace(type='Q', value='RELEASE', mouse_x=region.x + x,
                                                    mouse_y=region.y + y, shift=False))


def center_of(rect):
    return rect[0] + rect[2] / 2, rect[1] + rect[3] / 2


wheel = Wheel()
move(wheel, 340, 311)
assert len(wheel.flyouts) == 1 and wheel.flyouts[0]['owner'] == 'UV'
unwrap = wheel.flyouts[0]['buttons'][0]
assert unwrap['rect'][0] > 380, 'list opens to the right of an east button'
move(wheel, 384, 360)
assert len(wheel.flyouts) == 1, 'empty space keeps the list open'
more = wheel.flyouts[0]['buttons'][1]
move(wheel, *center_of(more['rect']))
assert len(wheel.flyouts) == 2 and wheel.flyouts[1]['owner'] == 'More'
move(wheel, *center_of(unwrap['rect']))
assert len(wheel.flyouts) == 1, 'hovering a sibling closes the deeper list'
assert release(wheel, *center_of(unwrap['rect'])) == {'FINISHED'} and wheel.executed == ['Unwrap']
wheel = Wheel()
move(wheel, 340, 311)
move(wheel, 340, 261)
assert not wheel.flyouts, 'hovering another pie button closes the list'
move(wheel, 340, 311)
move(wheel, 202, 300)
assert not wheel.flyouts, 'returning to the center closes lists'
move(wheel, 340, 311)
assert release(wheel, 340, 311) == {'CANCELLED'} and not wheel.executed
wheel = Wheel()
wheel.hold_key = ''
move(wheel, 340, 311)
deep = wheel.flyouts[0]['buttons'][1]
move(wheel, *center_of(deep['rect']))
inner = wheel.flyouts[1]['buttons'][0]
assert wheel.modal(bpy.context, SimpleNamespace(type='ESC', value='PRESS', mouse_x=0, mouse_y=0,
                                                shift=False)) == {'RUNNING_MODAL'}
assert len(wheel.flyouts) == 1 and not wheel.closed, 'Esc closes the innermost list first'
print('PASS: hover opens lists, nested lists, release runs children, center/Esc close')

# Safety triangle: crossing the button below on the way to the list keeps the list,
# moving away switches at once, and resting on the other button switches after the delay.
wheel = Wheel()
wheel.groups[0]['buttons'][1]['rect'] = (300, 278, 80, 22)
move(wheel, 370, 302)
move(wheel, 378, 290)
assert wheel.flyouts and wheel.hover['uid'] == 'UV', 'heading for the list keeps it open'
wheel.safe_until = styled.time.monotonic() - 0.01
wheel.modal(bpy.context, SimpleNamespace(type='TIMER', value='NOTHING', mouse_x=0, mouse_y=0, shift=False))
assert not wheel.flyouts and wheel.hover['uid'] == 'Other', 'resting on another button takes over'
wheel = Wheel()
wheel.groups[0]['buttons'][1]['rect'] = (300, 278, 80, 22)
move(wheel, 370, 302)
move(wheel, 320, 290)
assert not wheel.flyouts and wheel.hover['uid'] == 'Other', 'moving away switches immediately'
wheel = Wheel()
wheel.groups[0]['buttons'][1]['rect'] = (300, 278, 80, 22)
move(wheel, 370, 302)
move(wheel, 378, 290)
move(wheel, *center_of(wheel.flyouts[0]['buttons'][0]['rect']))
assert wheel.hover['uid'] == 'Unwrap' and len(wheel.flyouts) == 1, 'the list is reached'
print('PASS: safety triangle keeps a list while the pointer travels toward it')

# Select by direction (off by default, keeping 1.1 behavior: empty space runs nothing).
solo = {**sample, 'uid': 'Solo', 'name': 'Solo', 'rect': (500, 500, 80, 22), 'reason': '', 'submenu_id': ''}
pair = [{**solo, 'uid': 'P1', 'rect': (60, 290, 80, 22)}, {**solo, 'uid': 'P2', 'rect': (60, 312, 80, 22)}]
for enabled, x, y, expected in ((False, 320, 305, None), (True, 320, 305, 'Solo'), (True, 205, 302, None),
                                (True, 40, 300, None), (True, 260, 420, 'Solo'), (True, 100, 300, 'P1')):
    wheel = Wheel()
    wheel.angle_select = enabled
    wheel.groups = [{'direction': 'E', 'opacity': 1, 'buttons': [solo]},
                    {'direction': 'W', 'opacity': 1, 'buttons': pair}]
    found = wheel.button_at((x, y))
    assert (found['uid'] if found else None) == expected, (enabled, x, y, found)
wheel = Wheel()
wheel.angle_select = True
wheel.groups = [{'direction': 'E', 'opacity': 1, 'buttons': [solo]}]
assert release(wheel, 330, 300) == {'FINISHED'} and wheel.executed == ['Solo']
print('PASS: select by direction picks single-button blocks beyond the threshold, like built-in pies')

# Theme colors use one wheel opacity; menus with customized block opacity keep block colors.
fresh = prefs.menus[1]
assert abs(fresh.opacity - 1.0) < 1e-6 and cpm.infer_palette(fresh) == 'THEME'
cpm.sector_settings(fresh, 'N').opacity = 0
assert cpm.infer_palette(fresh) == 'BLOCKS'
cpm.sector_settings(fresh, 'N').opacity = cpm.CPM_Sector.bl_rna.properties['opacity'].default
bad = {'format': 'custom_pie_menu', 'version': 3, 'menus': [cpm.serialize_menu(fresh)]}
bad['menus'][0]['opacity'] = 5
try:
    cpm.validate_document(bad)
except ValueError:
    pass
else:
    raise AssertionError('Invalid wheel opacity accepted')
print('PASS: wheel opacity for theme colors, block opacity migration and validation')

# Icon sheets: the 5.2 capture covers new icons; older ones fall back; unknown -> '?'.
sheets = styled.icon_sheets()
assert sheets[0]['file'] == ('blender_icons52.png' if bpy.app.version >= (4, 3, 0) else 'blender_icons32.png')
assert styled.icon_cell('EDGE_SEAM')[0] == 'blender_icons52.png'
assert styled.icon_cell('NO_SUCH_ICON') == styled.icon_cell('QUESTION')
for identifier in ('MESH_CUBE', 'UV', 'TRIA_RIGHT', 'VERTEXSEL'):
    name, x, y = styled.icon_cell(identifier)
    assert x % 1 == 0 and y >= 0
print('PASS: icon sheets prefer the matching Blender version and fall back safely')

# 1.4 removed the native appearance and its dropdown menu class.
assert not hasattr(bpy.types, 'CPM_MT_flyout')
assert bpy.ops.cpm.save_configuration() == {'FINISHED'}
saved = json.loads((assets.data_directory() / 'configuration.json').read_text(encoding='utf-8'))
assert any(i.get('parent_id') for m in saved['menus'] for i in m['items'])
addon_utils.disable('custom_pie_menu', default_set=False)
addon_utils.enable('custom_pie_menu', default_set=False)
cpm.initialize()
menu = cpm.preferences().menus[0]
uv = next(i for i in menu.items if i.kind == 'FLYOUT')
assert len(cpm.child_items(menu, uv.uid)) == 5
print('PASS: lists persist through save and disable/enable')

# Right-click capture can target a submenu list of the chosen block, nested lists too.
prefs = cpm.preferences()
prefs.active_menu = 0
menu = prefs.menus[0]
more_id = cpm.add_button(menu, 'More', 'SE', kind='FLYOUT', parent_id=by_name('UV').uid).uid
assert [label for _, label in cpm.direction_lists(menu, 'SE')] == ['UV', 'UV › More']
assert cpm.direction_lists(menu, 'N') == []
kc = bpy.context.window_manager.keyconfigs.addon
km = kc.keymaps.new(name='CPM list capture test', space_type='EMPTY')
kmi = km.keymap_items.new('mesh.primitive_cube_add', 'NONE', 'PRESS')
kmi.properties.size = 2.5
identifier, label, arguments = cpm.capture_button_operator(kmi.properties)
km.keymap_items.remove(kmi)
kc.keymaps.remove(km)
common = dict(operator_id=identifier, properties_json=arguments, target_menu=menu.uid)
assert bpy.ops.cpm.add_from_button(button_label='Cube in list', direction='SE', target_list=more_id, **common) == {'FINISHED'}
assert by_name('Cube in list').parent_id == more_id and by_name('Cube in list').direction == 'SE'
assert cpm.selected_item(menu).name == 'Cube in list'
assert bpy.ops.cpm.add_from_button(button_label='Cube on pie', direction='N', **common) == {'FINISHED'}
assert cpm.top_level(menu, by_name('Cube on pie')) and by_name('Cube on pie').direction == 'N'
try:
    result = bpy.ops.cpm.add_from_button(button_label='Stale', direction='N', target_list=more_id, **common)
except TypeError:
    result = {'CANCELLED'}
assert result == {'CANCELLED'} and not any(i.name == 'Stale' for i in menu.items), 'a list of another block is refused'
_, op, kwargs = cpm.operator_properties(by_name('Cube in list'))
assert kwargs['size'] == 2.5
print('PASS: right-click capture adds to the pie block or to a (nested) submenu list')


# Pie commands run like menu buttons: registered for Adjust Last Operation, with reports.
class CPMTEST_OT_warn(bpy.types.Operator):
    bl_idname = 'cpmtest.warn'
    bl_label = 'Warn'
    bl_options = {'REGISTER', 'UNDO'}
    amount: bpy.props.IntProperty()

    def execute(self, context):
        self.report({'WARNING'}, 'Careful: ' + str(self.amount))
        self.report({'INFO'}, 'Done')
        return {'FINISHED'}


bpy.utils.register_class(CPMTEST_OT_warn)
warn_id = cpm.add_button(menu, 'Warn', 'N', 'cpmtest.warn', {'amount': 7}, operator_context='ADJUST').uid
assert styled.dispatch_reporting(bpy.context, menu.uid, warn_id) == [('WARNING', 'Careful: 7'), ('INFO', 'Done')]
assert bpy.context.window_manager.operators[-1].bl_idname == 'CPMTEST_OT_warn'
assert cpm.call_context('ADJUST') == 'INVOKE_REGION_WIN' and cpm.call_context('EXEC_REGION_WIN') == 'EXEC_REGION_WIN'
document = {'format': 'custom_pie_menu', 'version': 3, 'menus': [cpm.serialize_menu(menu)]}
assert any(i['operator_context'] == 'ADJUST' for i in cpm.validate_document(document)[0]['items'])
bpy.utils.unregister_class(CPMTEST_OT_warn)
print('PASS: pie commands register like buttons, forward reports and support Run, then adjust')
print('ALL FLYOUT CHECKS PASSED:', bpy.app.version_string)
