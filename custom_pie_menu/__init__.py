bl_info = {
    "name": "Custom Pie Menu",
    "author": "Jurij",
    "version": (1, 5, 0),
    "blender": (4, 2, 0),
    "location": "3D View > Sidebar > Custom Pie; Preferences > Add-ons",
    "description": "Create pie menus with operators, Python scripts, hover submenus and nested menus",
    "category": "Interface",
}

import json
import re
import traceback
import uuid
from datetime import datetime
from pathlib import Path

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty,
                       FloatProperty, FloatVectorProperty, IntProperty, StringProperty)
from bpy.types import AddonPreferences, Operator, Panel, PropertyGroup, UIList
from bpy_extras.io_utils import ExportHelper, ImportHelper
from . import assets, styled

ADDON_ID = __package__ or __name__
DIRECTIONS = (
    ('W', 'Left', 'West'), ('E', 'Right', 'East'),
    ('S', 'Bottom', 'South'), ('N', 'Top', 'North'),
    ('NW', 'Top left', 'Northwest'), ('NE', 'Top right', 'Northeast'),
    ('SW', 'Bottom left', 'Southwest'), ('SE', 'Bottom right', 'Southeast'),
)
# Explicit numbers keep values stored by earlier versions; FLYOUT was added in 1.2.
KINDS = (('OPERATOR', 'Blender command', 'Run a Blender operator', 'PLAY', 0),
         ('SCRIPT', 'Python script', 'Run Python code stored in this button', 'SCRIPT', 1),
         ('FLYOUT', 'Submenu list (hover)',
          'Show this button\'s own list of buttons beside it when the pointer rests on it', 'RIGHTARROW_THIN', 4),
         ('SUBMENU', 'Pie submenu', 'Replace the wheel with another pie menu', 'MENU_PANEL', 2),
         ('SEPARATOR', 'Spacer', 'Empty space between buttons', 'BLANK1', 3))
KIND_ICONS = {kind[0]: kind[3] for kind in KINDS}
# Every mode registers the operator like a menu button, so Adjust Last Operation (F9) works.
RUN_MODES = (('INVOKE_REGION_WIN', 'Interactive',
              'Run like a menu button: modal tools follow the mouse and dialogs open', 'NONE', 0),
             ('EXEC_REGION_WIN', 'Immediate',
              'Run at once with the stored properties, without mouse interaction or dialogs', 'NONE', 1),
             ('ADJUST', 'Run, then adjust (F9)',
              'Run, then open the Adjust Last Operation popup at the pointer to change the parameters', 'NONE', 2))


def call_context(mode):
    """Blender execution context for a run mode."""
    return 'INVOKE_REGION_WIN' if mode == 'ADJUST' else mode
PALETTES = (('THEME', 'Blender theme',
             'Buttons, text and highlights follow Preferences > Themes, like built-in pie menus'),
            ('BLOCKS', 'Per-block colors', 'Use the color and text color set for each block'))
# Clockwise from the top, the order used to group buttons in the editor.
TREE_ORDER = ('N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW')
DIRECTION_NAMES = {d[0]: d[1] for d in DIRECTIONS}
ROOT_PARENT = '__ROOT__'
SCOPES = (
    ('VIEW_3D', '3D View', ''), ('NODE_EDITOR', 'Node Editor', ''),
    ('IMAGE_EDITOR', 'Image Editor', ''), ('WINDOW', 'All editors', ''),
)
KEYMAPS = {'VIEW_3D': ('3D View', 'VIEW_3D'),
           'NODE_EDITOR': ('Node Editor', 'NODE_EDITOR'),
           'IMAGE_EDITOR': ('Image', 'IMAGE_EDITOR'),
           'WINDOW': ('Window', 'EMPTY')}
ITEM_FIELDS = ('uid', 'name', 'kind', 'direction', 'icon', 'icon_only',
               'inline', 'enabled', 'operator_id', 'operator_context',
               'properties_json', 'script', 'submenu_id', 'custom_icon', 'custom_icon_name',
               'parent_id')
MENU_FIELDS = ('uid', 'name', 'enabled', 'hotkey_enabled', 'key', 'ctrl',
               'shift', 'alt', 'oskey', 'scope', 'boxed', 'scale', 'palette',
               'opacity', 'angle_select')
DOCUMENT_VERSION = 3
SCHEMA_VERSION = 4
SECTOR_FIELDS = ('direction', 'distance', 'color', 'opacity', 'text_color')
_keymaps = []
_suspend_updates = False
# Menus edited since they were loaded or last saved with Save Configuration.
_unsaved = False
# uid of the menu whose shortcut is being recorded, for the Record button.
_recording = ''
# (keymap, keymap item) holding real operator properties while Edit Arguments is open.
_scratch = None
_operator_items = []
_icon_items = []
_menu_items = []
_target_menu_items = []
_parent_items = []
_target_list_items = []
FOLD_SECTIONS = (
    ('show_menus', 'Menus', True),
    ('show_menu_settings', 'Menu settings', False),
    ('show_shortcut', 'Shortcut', False),
    ('show_directions', 'Wheel', True),
    ('show_appearance', 'Block appearance', False),
    ('show_buttons', 'Buttons', True),
    ('show_button_settings', 'Button settings', True),
    ('show_button_icons', 'Button icons', False),
    ('show_button_action', 'Button action', True),
)


def new_id():
    return uuid.uuid4().hex


def preferences(context=None):
    addon = (context or bpy.context).preferences.addons.get(ADDON_ID)
    return addon.preferences if addon else None


def selected_menu(context=None):
    prefs = preferences(context)
    if prefs and 0 <= prefs.active_menu < len(prefs.menus):
        return prefs.menus[prefs.active_menu]
    return None


def selected_item(menu):
    if menu and 0 <= menu.active_item < len(menu.items):
        return menu.items[menu.active_item]
    return None


def find_menu(uid, context=None):
    prefs = preferences(context)
    return next((m for m in prefs.menus if m.uid == uid), None) if prefs else None


def find_item(menu_id, item_id, context=None):
    menu = find_menu(menu_id, context)
    return next((i for i in menu.items if i.uid == item_id), None) if menu else None


def locate_item(item_id, context=None):
    prefs = preferences(context)
    for menu in prefs.menus if prefs else ():
        for item in menu.items:
            if item.uid == item_id:
                return menu, item
    return None


# Buttons form a tree: a button whose parent_id names a "Submenu list" button of the
# same menu belongs to that list. Buttons with an empty or unknown parent sit on the pie.
def item_index(menu):
    return {i.uid: i for i in menu.items}


def item_parent(menu, item, index=None):
    if not item.parent_id:
        return None
    return (index if index is not None else item_index(menu)).get(item.parent_id)


def top_level(menu, item, index=None):
    return item_parent(menu, item, index) is None


def child_items(menu, uid):
    return [i for i in menu.items if uid and i.parent_id == uid]


def visible_children(menu, item):
    return [c for c in child_items(menu, item.uid) if c.enabled] if item.kind == 'FLYOUT' else []


def subtree(menu, item, depth=0, seen=None):
    """The item and every nested button below it, depth first, as (item, depth)."""
    seen = set() if seen is None else seen
    if item.uid in seen:
        return []
    seen.add(item.uid)
    rows = [(item, depth)]
    for child in child_items(menu, item.uid):
        rows += subtree(menu, child, depth + 1, seen)
    return rows


def root_item(menu, item):
    index, seen = item_index(menu), set()
    while item.parent_id in index and item.uid not in seen:
        seen.add(item.uid)
        item = index[item.parent_id]
    return item


def direction_tree(menu, direction):
    index = item_index(menu)
    rows = []
    for item in menu.items:
        if item.direction == direction and top_level(menu, item, index):
            rows += subtree(menu, item)
    return rows


def repair_tree(menu):
    """Detach buttons whose parent chain loops back to themselves (hand-edited JSON)."""
    index = item_index(menu)
    for item in menu.items:
        seen, current = {item.uid}, item
        while current.parent_id in index:
            current = index[current.parent_id]
            if current.uid in seen:
                item.parent_id = ''
                break
            seen.add(current.uid)


def infer_palette(menu):
    """Menus styled before 1.2 keep their colors and block opacities; untouched menus
    follow the Blender theme."""
    for field in ('color', 'text_color'):
        default = CPM_Sector.bl_rna.properties[field].default_array[:]
        for sector in menu.sectors:
            if any(abs(a - b) > 1e-4 for a, b in zip(getattr(sector, field), default)):
                return 'BLOCKS'
    default = CPM_Sector.bl_rna.properties['opacity'].default
    if any(abs(sector.opacity - default) > 1e-4 for sector in menu.sectors):
        return 'BLOCKS'
    return 'THEME'


def redraw(self=None, context=None):
    for screen in bpy.data.screens:
        for area in screen.areas:
            area.tag_redraw()


def changed(self=None, context=None):
    global _unsaved
    if _suspend_updates:
        return
    # CollectionProperty edits do not mark preferences dirty on every Blender version.
    bpy.context.preferences.is_dirty = True
    _unsaved = True
    redraw()


def binding_changed(self=None, context=None):
    if not _suspend_updates:
        rebuild_keymaps()
        changed()


def clear_keymaps():
    for km, kmi in _keymaps:
        try:
            km.keymap_items.remove(kmi)
        except (ReferenceError, RuntimeError):
            pass
    _keymaps.clear()


_valid_keys = None
MOUSE_BUTTONS = {'LEFTMOUSE', 'MIDDLEMOUSE', 'RIGHTMOUSE', 'BUTTON4MOUSE', 'BUTTON5MOUSE',
                 'BUTTON6MOUSE', 'BUTTON7MOUSE', 'PEN', 'ERASER'}
MODIFIER_KEYS = {'LEFT_CTRL', 'RIGHT_CTRL', 'LEFT_SHIFT', 'RIGHT_SHIFT', 'LEFT_ALT', 'RIGHT_ALT', 'OSKEY'}
# Event types that are not keys: a pie bound to them would take over clicks, scrolling or
# window events in the whole editor (a plain left click would stop selecting).
NON_KEY_PREFIXES = ('NDOF_', 'TIMER', 'XR_', 'EVT_', 'ACTIONZONE', 'WHEEL', 'TRACKPAD', 'MOUSE',
                    'INBETWEEN', 'WINDOW', 'TEXTINPUT', 'PEN', 'ERASER', 'NONE')


def valid_keys():
    global _valid_keys
    if _valid_keys is None:
        _valid_keys = frozenset(i.identifier for i in bpy.types.Event.bl_rna.properties['type'].enum_items)
    return _valid_keys


def is_pointer_event(key):
    return key.endswith('MOUSE') or key.startswith(NON_KEY_PREFIXES)


def shortcut_key_allowed(key):
    """Keyboard keys only: the pie opens on press and runs on release of this key."""
    return key in valid_keys() and key not in MODIFIER_KEYS and not is_pointer_event(key)


def rebuild_keymaps():
    clear_keymaps()
    prefs = preferences()
    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if not prefs or not kc:
        return
    for menu in prefs.menus:
        if not menu.enabled or not menu.hotkey_enabled or not shortcut_key_allowed(menu.key):
            continue
        name, space = KEYMAPS[menu.scope]
        km = kc.keymaps.new(name=name, space_type=space)
        kmi = km.keymap_items.new('cpm.open_menu', menu.key, 'PRESS',
                                ctrl=menu.ctrl, shift=menu.shift, alt=menu.alt,
                                oskey=menu.oskey, head=True)
        kmi.properties.menu_id = menu.uid
        kmi.properties.hold_key = menu.key
        _keymaps.append((km, kmi))


def shortcut(menu):
    return '+'.join([label for flag, label in ((menu.ctrl, 'Ctrl'),
                   (menu.shift, 'Shift'), (menu.alt, 'Alt'), (menu.oskey, 'OS'))
                   if flag] + [menu.key])


def binding_issues(menu, context):
    if not menu.hotkey_enabled:
        return []
    if menu.key not in valid_keys() or menu.key == 'NONE':
        return ['Invalid key. Use Record shortcut.']
    if not shortcut_key_allowed(menu.key):
        return ['Use a keyboard key: mouse buttons, wheel and modifiers alone cannot open a pie.']
    issues = []
    prefs = preferences(context)
    for other in prefs.menus:
        if other.uid == menu.uid or not other.enabled or not other.hotkey_enabled:
            continue
        if (other.scope == menu.scope or 'WINDOW' in (menu.scope, other.scope)) and all(
            getattr(other, f) == getattr(menu, f) for f in ('key', 'ctrl', 'shift', 'alt', 'oskey')
        ):
            issues.append('Also assigned to: ' + other.name)
    name = KEYMAPS[menu.scope][0]
    kc = context.window_manager.keyconfigs.user
    km = kc.keymaps.get(name) if kc else None
    if km:
        for kmi in km.keymap_items:
            if (kmi.active and kmi.idname != 'cpm.open_menu' and kmi.type == menu.key
                and kmi.value in {'PRESS', 'ANY'} and
                (kmi.any or all(getattr(kmi, f) == getattr(menu, f)
                               for f in ('ctrl', 'shift', 'alt', 'oskey')))):
                issues.append('Blender binding: ' + kmi.name)
                break
    return issues


def icon_id(name):
    icons = bpy.types.UILayout.bl_rna.functions['prop'].parameters['icon'].enum_items
    return name if name in icons else 'NONE'


def operator_info(identifier):
    identifier = identifier.strip()
    if identifier.startswith('bpy.ops.'):
        identifier = identifier[8:]
    if not re.fullmatch(r'[a-z_][a-z_0-9]*\.[a-z_][a-z_0-9]*', identifier):
        raise ValueError('Use an operator ID, for example object.shade_smooth')
    category, name = identifier.split('.')
    op = getattr(getattr(bpy.ops, category), name)
    try:
        rna = op.get_rna_type()
    except (AttributeError, RuntimeError, KeyError):
        raise ValueError('Operator is not available: ' + identifier) from None
    return identifier, op, rna


def operator_properties(item):
    identifier, op, rna = operator_info(item.operator_id)
    props = json.loads(item.properties_json or '{}')
    if not isinstance(props, dict):
        raise ValueError('Properties must be a JSON object')
    for name, value in list(props.items()):
        prop = rna.properties.get(name)
        if prop is None or prop.is_readonly:
            raise ValueError('Unknown or read-only property: ' + name)
        if prop.type == 'ENUM' and prop.is_enum_flag:
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError(name + ' must be a JSON array of enum names')
            props[name] = set(value)
    return identifier, op, props


def json_property(value):
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, set):
        return sorted(value)
    if isinstance(value, bpy.types.OperatorProperties):
        return capture_properties(value)
    if isinstance(value, bpy.types.ID):
        raise ValueError('This command refers to a datablock; use a Python script for that reference')
    try:
        return [json_property(v) for v in value]
    except TypeError:
        raise ValueError('This command contains a nonportable property') from None


def capture_properties(operator):
    values = {}
    for prop in operator.bl_rna.properties:
        name = prop.identifier
        if name == 'rna_type' or not operator.is_property_set(name):
            continue
        values[name] = json_property(getattr(operator, name))
    return values


def capture_button_operator(operator):
    identifier = operator.bl_rna.identifier
    if '_OT_' not in identifier:
        raise ValueError('This button does not refer to an operator')
    category, name = identifier.split('_OT_', 1)
    identifier, _, rna = operator_info(category.lower() + '.' + name)
    return identifier, rna.name or identifier, json.dumps(capture_properties(operator), ensure_ascii=False)


class CPM_Item(PropertyGroup):
    uid: StringProperty()
    name: StringProperty(name='Label', default='New button', description='Text shown on the button',
                          update=changed)
    kind: EnumProperty(name='Action', items=KINDS, description='What the button does', update=changed)
    direction: EnumProperty(name='Direction', items=DIRECTIONS, description='Pie direction (block) the button is in',
                           update=changed)
    icon: StringProperty(name='Icon', default='NONE', description="Name of one of Blender's icons; the search button lists them",
                          update=changed)
    icon_only: BoolProperty(name='Icon only', description='Show only the icon; the label appears as the tooltip',
                             update=changed)
    inline: BoolProperty(name='Same row as previous', description=(
        'Put this button next to the previous button of its block instead of on a new row'), update=changed)
    enabled: BoolProperty(name='Enabled', default=True, description='Show this button in the pie', update=changed)
    operator_id: StringProperty(name='Operator ID', default='object.shade_smooth', description=(
        'Blender command to run, for example mesh.select_mode; Find Blender Command searches them'), update=changed)
    operator_context: EnumProperty(name='Run mode', items=RUN_MODES, description='How the command is started',
                                    update=changed)
    properties_json: StringProperty(name='Properties (JSON)', default='{}', description=(
        'Arguments of the command as JSON; Edit Arguments shows them as regular fields'), update=changed)
    script: StringProperty(name='Python', default='import bpy\n\nbpy.ops.object.shade_smooth()\n', update=changed)
    submenu_id: StringProperty(name='Target menu ID', update=changed)
    custom_icon: StringProperty(name='Embedded PNG', update=changed)
    custom_icon_name: StringProperty(name='Custom icon', update=changed)
    parent_id: StringProperty(name='Submenu list', description='ID of the submenu-list button that contains this button',
                              update=changed)


class CPM_Sector(PropertyGroup):
    direction: EnumProperty(items=DIRECTIONS)
    distance: FloatProperty(name='Distance from center', description='Distance to the inner edge of the block, in UI pixels',
                            default=90, min=20, max=600, update=changed)
    color: FloatVectorProperty(name='Block color', description='Background color of this block', subtype='COLOR', size=3,
                               default=(0.055, 0.065, 0.08), min=0, max=1, update=changed)
    opacity: FloatProperty(name='Block opacity', description='Opacity of this block', subtype='FACTOR', default=0.94, min=0, max=1, update=changed)
    text_color: FloatVectorProperty(name='Text color', description='Label color of this block', subtype='COLOR', size=3,
                                    default=(0.9, 0.9, 0.9), min=0, max=1, update=changed)


class CPM_Menu(PropertyGroup):
    uid: StringProperty()
    name: StringProperty(name='Menu name', default='My Pie Menu', description='Name shown in the center of the pie',
                          update=changed)
    enabled: BoolProperty(name='Enabled', default=True, description='Turn this pie and its shortcut on or off',
                          update=binding_changed)
    items: CollectionProperty(type=CPM_Item)
    active_item: IntProperty(default=0)
    edit_direction: EnumProperty(name='New button direction', items=DIRECTIONS)
    hotkey_enabled: BoolProperty(name='Enable shortcut', default=False, description='Open this pie with its shortcut',
                                  update=binding_changed)
    key: StringProperty(name='Key', default='Q', description='Key name as Blender calls it, for example Q, F5 or ONE; '
                         'Record sets it by pressing the key', update=binding_changed)
    ctrl: BoolProperty(name='Ctrl', default=True, update=binding_changed)
    shift: BoolProperty(name='Shift', default=True, update=binding_changed)
    alt: BoolProperty(name='Alt', update=binding_changed)
    oskey: BoolProperty(name='OS', description='Windows key / Cmd', update=binding_changed)
    scope: EnumProperty(name='Editor', items=SCOPES, description='Editor in which the shortcut opens the pie',
                        update=binding_changed)
    boxed: BoolProperty(name='Group backgrounds', description='Draw a background behind each block of buttons',
                        update=changed)
    scale: FloatProperty(name='Button height', description='Height of the buttons, relative to regular Blender buttons',
                          default=1.1, min=0.7, max=2.5, update=changed)
    sectors: CollectionProperty(type=CPM_Sector)
    # Removed in 1.4: every menu is drawn as a custom wheel. Kept only so the upgrade
    # can give menus that used 'Blender native' the theme colors they had.
    renderer: EnumProperty(items=(('CUSTOM', 'Custom wheel', ''), ('NATIVE', 'Blender native', '')),
                           default='CUSTOM', options={'HIDDEN'})
    palette: EnumProperty(name='Colors', items=PALETTES, description='Where the colors of the wheel come from',
                          update=changed)
    opacity: FloatProperty(name='Opacity', description='Opacity of the whole wheel with Blender theme colors; '
                           'built-in pie menus are opaque', subtype='FACTOR', default=1.0, min=0.1, max=1,
                           update=changed)
    angle_select: BoolProperty(name='Select by direction', description=(
        'Like built-in pies: beyond the center threshold, the pointer direction highlights the nearest block '
        'when it holds a single button, so releasing the key there runs it'), update=changed)
    tree_mode: EnumProperty(name='Show', items=(
        ('ALL', 'All directions', 'Every button, grouped by pie direction'),
        ('DIRECTION', 'Selected direction', 'Only the buttons of the selected direction')))
    folded: EnumProperty(name='Collapsed directions', items=DIRECTIONS, options={'ENUM_FLAG'})
    moving: StringProperty(name='Moving button', description='Button picked up in the editor, waiting for a target')


def ensure_sectors(menu):
    for direction, _, _ in DIRECTIONS:
        if not any(s.direction == direction for s in menu.sectors):
            sector = menu.sectors.add()
            sector.direction = direction


def sector_settings(menu, direction):
    return next((s for s in menu.sectors if s.direction == direction), None)


def serialize_menu(menu):
    data = {f: getattr(menu, f) for f in MENU_FIELDS}
    data['items'] = [{f: getattr(i, f) for f in ITEM_FIELDS} for i in menu.items]
    data['sectors'] = [{f: list(getattr(s, f)) if f in {'color', 'text_color'} else getattr(s, f)
                        for f in SECTOR_FIELDS} for s in menu.sectors]
    return data


def append_menus(prefs, data, disable_shortcuts=True, keep_ids=False, disable_scripts=False):
    """Add menus from export data. Returns the number of script buttons disabled.

    keep_ids restores saved menus as they were (IDs and shortcuts); otherwise menus and
    buttons get fresh IDs so a copy never collides with the original.
    """
    global _suspend_updates
    remap = {m['uid']: (m['uid'] if keep_ids else new_id()) for m in data}
    disabled = 0
    _suspend_updates = True
    start = len(prefs.menus)
    try:
        for source in data:
            menu = prefs.menus.add()
            for key in MENU_FIELDS:
                if key in source:
                    setattr(menu, key, source[key])
            menu.uid = remap[source['uid']]
            ensure_sectors(menu)
            for src in source.get('sectors', []):
                sector = sector_settings(menu, src['direction'])
                for key in SECTOR_FIELDS:
                    if key in src:
                        setattr(sector, key, src[key])
            if source.get('renderer') == 'NATIVE':
                # Exports from before 1.4: the native pie always used theme colors.
                menu.palette = 'THEME'
            elif 'palette' not in source:
                menu.palette = infer_palette(menu)
            if disable_shortcuts:
                menu.hotkey_enabled = False
            items = {}
            for src in source.get('items', []):
                item = menu.items.add()
                for key in ITEM_FIELDS:
                    if key in src:
                        setattr(item, key, src[key])
                item.uid = src['uid'] if keep_ids and src.get('uid') else new_id()
                if disable_scripts and item.kind == 'SCRIPT' and item.enabled:
                    # Imported code runs only after the user has looked at it.
                    item.enabled = False
                    disabled += 1
                if src.get('uid'):
                    items[src['uid']] = item.uid
                item.submenu_id = remap.get(item.submenu_id, item.submenu_id)
            for item in menu.items:
                item.parent_id = items.get(item.parent_id, '')
            repair_tree(menu)
        prefs.active_menu = start
    except Exception:
        while len(prefs.menus) > start:
            prefs.menus.remove(len(prefs.menus) - 1)
        raise
    finally:
        _suspend_updates = False
        rebuild_keymaps()
        changed()
    return disabled


def validate_document(data):
    if (not isinstance(data, dict) or data.get('format') != 'custom_pie_menu' or
            data.get('version') not in range(1, DOCUMENT_VERSION + 1)):
        raise ValueError('Not a supported Custom Pie Menu export')
    menus = data.get('menus')
    if not isinstance(menus, list) or len(menus) > 128:
        raise ValueError('Expected an array of up to 128 menus')
    seen = set()
    total = 0
    enums = {'scope': {s[0] for s in SCOPES}, 'direction': {d[0] for d in DIRECTIONS},
             'palette': {p[0] for p in PALETTES},
             'kind': {k[0] for k in KINDS},
             'operator_context': {m[0] for m in RUN_MODES}}
    bools = {'enabled', 'hotkey_enabled', 'ctrl', 'shift', 'alt', 'oskey',
             'boxed', 'icon_only', 'inline', 'angle_select'}
    for menu in menus:
        if not isinstance(menu, dict) or not isinstance(menu.get('uid'), str) or not menu['uid']:
            raise ValueError('Every menu needs a nonempty ID')
        if menu['uid'] in seen:
            raise ValueError('Duplicate menu ID')
        seen.add(menu['uid'])
        sectors = menu.get('sectors', [])
        if not isinstance(sectors, list) or len(sectors) > 8:
            raise ValueError('Expected up to eight sector styles')
        sector_ids = set()
        for sector in sectors:
            if not isinstance(sector, dict) or sector.get('direction') not in enums['direction']:
                raise ValueError('Invalid sector direction')
            if sector['direction'] in sector_ids:
                raise ValueError('Duplicate sector direction')
            sector_ids.add(sector['direction'])
            for key, low, high in [('distance', 20, 600), ('opacity', 0, 1)]:
                value = sector.get(key, low)
                if type(value) not in (int, float) or not low <= value <= high:
                    raise ValueError('Invalid sector ' + key)
            for key in ('color', 'text_color'):
                value = sector.get(key, [0, 0, 0])
                if (not isinstance(value, list) or len(value) != 3 or
                    any(type(v) not in (int, float) or not 0 <= v <= 1 for v in value)):
                    raise ValueError('Invalid sector ' + key)
        items = menu.get('items', [])
        if not isinstance(items, list):
            raise ValueError('Menu items must be an array')
        total += len(items)
        if total > 4096:
            raise ValueError('Too many buttons (maximum 4096)')
        for obj, fields in [(menu, MENU_FIELDS)] + [(item, ITEM_FIELDS) for item in items]:
            if not isinstance(obj, dict):
                raise ValueError('Invalid button data')
            for key in fields:
                if key not in obj:
                    continue
                value = obj[key]
                if key in bools:
                    if type(value) is not bool:
                        raise ValueError(key + ' must be boolean')
                elif key == 'scale':
                    if type(value) not in (int, float) or not 0.7 <= value <= 2.5:
                        raise ValueError('Button height must be between 0.7 and 2.5')
                elif key == 'opacity' and obj is menu:
                    if type(value) not in (int, float) or not 0.1 <= value <= 1:
                        raise ValueError('Wheel opacity must be between 0.1 and 1')
                elif not isinstance(value, str):
                    raise ValueError(key + ' must be text')
                elif key in enums and value not in enums[key]:
                    raise ValueError('Invalid ' + key + ': ' + value)
                elif key == 'custom_icon' and value:
                    assets.decode_png(value)
    return menus


class CPM_OT_open(Operator):
    bl_idname = 'cpm.open_menu'
    bl_label = 'Open Custom Pie Menu'
    bl_description = 'Open this pie in the editor under the mouse'
    menu_id: StringProperty(options={'SKIP_SAVE'})
    hold_key: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, event):
        menu = find_menu(self.menu_id, context) if self.menu_id else selected_menu(context)
        if not menu or not menu.enabled:
            self.report({'WARNING'}, 'Menu is missing or disabled')
            return {'CANCELLED'}
        return bpy.ops.cpm.styled_menu('INVOKE_DEFAULT', menu_id=menu.uid, hold_key=self.hold_key)

    def execute(self, context):
        self.report({'INFO'}, 'Open with INVOKE_DEFAULT, a shortcut or the sidebar button')
        return {'CANCELLED'}


def menu_enum(self, context):
    global _menu_items
    prefs = preferences(context)
    _menu_items = [(m.uid, m.name, m.name) for m in prefs.menus if m.enabled] if prefs else []
    return _menu_items


class CPM_OT_choose(Operator):
    bl_idname = 'cpm.choose_menu'
    bl_label = 'Custom Pie: Choose Menu'
    bl_property = 'choice'
    choice: EnumProperty(items=menu_enum)

    def invoke(self, context, event):
        if not menu_enum(self, context):
            self.report({'WARNING'}, 'Create a menu in the Custom Pie sidebar first')
            return {'CANCELLED'}
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        return bpy.ops.cpm.open_menu('INVOKE_DEFAULT', menu_id=self.choice)


class CPM_OT_run_script(Operator):
    bl_idname = 'cpm.run_script'
    bl_label = 'Run Pie Script'
    bl_description = 'Run the Python script assigned to this button'
    bl_options = {'UNDO'}
    menu_id: StringProperty(options={'SKIP_SAVE'})
    item_id: StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        item = find_item(self.menu_id, self.item_id, context)
        menu = find_menu(self.menu_id, context)
        if not item or not item.enabled or not menu.enabled or item.kind != 'SCRIPT':
            self.report({'ERROR'}, 'Script button is missing or disabled')
            return {'CANCELLED'}
        try:
            code = compile(item.script, '<Custom Pie: ' + item.name + '>', 'exec')
            exec(code, {'__name__': '__main__', 'bpy': bpy, 'context': context,
                        'C': context, 'D': bpy.data})
        except Exception as exc:
            traceback.print_exc()
            self.report({'ERROR'}, str(exc)[:300])
            return {'CANCELLED'}
        return {'FINISHED'}


class CPM_OT_menu_edit(Operator):
    bl_idname = 'cpm.menu_edit'
    bl_label = 'Edit Pie Menu'
    action: EnumProperty(items=[(x, x.title(), '') for x in ('ADD', 'DUPLICATE', 'REMOVE')])

    def invoke(self, context, event):
        if self.action == 'REMOVE':
            return context.window_manager.invoke_confirm(self, event)
        return self.execute(context)

    def execute(self, context):
        prefs = preferences(context)
        menu = selected_menu(context)
        if self.action == 'ADD':
            menu = prefs.menus.add()
            menu.uid = new_id()
            menu.name = 'Pie Menu ' + str(len(prefs.menus))
            ensure_sectors(menu)
            prefs.active_menu = len(prefs.menus) - 1
        elif not menu:
            return {'CANCELLED'}
        elif self.action == 'DUPLICATE':
            source = serialize_menu(menu)
            source['name'] += ' (copy)'
            append_menus(prefs, [source])
        else:
            prefs.menus.remove(prefs.active_menu)
            prefs.active_menu = max(0, min(prefs.active_menu, len(prefs.menus) - 1))
        rebuild_keymaps()
        changed()
        return {'FINISHED'}


def sibling_positions(menu, item):
    """Collection indices of the buttons sharing this button's list or pie direction."""
    index = item_index(menu)
    parent = item_parent(menu, item, index)
    if parent:
        return [n for n, i in enumerate(menu.items) if i.parent_id == parent.uid]
    return [n for n, i in enumerate(menu.items)
            if i.direction == item.direction and top_level(menu, i, index)]


def list_owner(menu, item):
    """The submenu list that new child buttons go to, for the selected button."""
    if item is None:
        return None
    return item if item.kind == 'FLYOUT' else item_parent(menu, item)


class CPM_OT_item_edit(Operator):
    bl_idname = 'cpm.item_edit'
    bl_label = 'Edit Pie Button'
    action: EnumProperty(items=(
        ('ADD', 'Add', 'Add a button to the selected pie direction'),
        ('ADD_CHILD', 'Add to List', 'Add a button to the selected submenu list'),
        ('DUPLICATE', 'Duplicate', 'Copy the button, including the buttons of its list'),
        ('REMOVE', 'Remove', 'Remove the button, including the buttons of its list'),
        ('UP', 'Up', 'Move up within its direction or list'),
        ('DOWN', 'Down', 'Move down within its direction or list')))
    direction: StringProperty(options={'SKIP_SAVE', 'HIDDEN'})

    @classmethod
    def description(cls, context, properties):
        return cls.bl_rna.properties['action'].enum_items[properties.action].description

    def execute(self, context):
        menu = selected_menu(context)
        if not menu:
            return {'CANCELLED'}
        item = selected_item(menu)
        if self.action == 'ADD':
            direction = self.direction if self.direction in DIRECTION_NAMES else menu.edit_direction
            item = menu.items.add()
            item.uid = new_id()
            item.direction = menu.edit_direction = direction
            menu.folded = menu.folded - {direction}
            menu.active_item = len(menu.items) - 1
        elif self.action == 'ADD_CHILD':
            owner = list_owner(menu, item)
            if owner is None:
                self.report({'WARNING'}, 'Select a "Submenu list" button or one of its buttons')
                return {'CANCELLED'}
            # Adding to a collection reallocates it: read everything from old items first.
            parent_id, direction = owner.uid, root_item(menu, owner).direction
            child = menu.items.add()
            child.uid, child.parent_id, child.direction = new_id(), parent_id, direction
            menu.active_item = len(menu.items) - 1
        elif not item:
            return {'CANCELLED'}
        elif self.action == 'DUPLICATE':
            rows = [({f: getattr(source, f) for f in ITEM_FIELDS}, depth) for source, depth in subtree(menu, item)]
            remap = {source['uid']: new_id() for source, _ in rows}
            for source, depth in rows:
                copy = menu.items.add()
                for key, value in source.items():
                    setattr(copy, key, value)
                copy.uid = remap[source['uid']]
                if depth:
                    copy.parent_id = remap[source['parent_id']]
            first = len(menu.items) - len(rows)
            menu.items[first].name += ' (copy)'
            # Place the copy right after the original among its siblings.
            target = menu.active_item + 1
            menu.items.move(first, target)
            menu.active_item = target
        elif self.action == 'REMOVE':
            doomed = {i.uid for i, _ in subtree(menu, item)}
            for position in reversed(range(len(menu.items))):
                if menu.items[position].uid in doomed:
                    menu.items.remove(position)
            menu.active_item = max(0, min(menu.active_item, len(menu.items) - 1))
        else:
            positions = sibling_positions(menu, item)
            current = positions.index(menu.active_item)
            step = -1 if self.action == 'UP' else 1
            if 0 <= current + step < len(positions):
                target = positions[current + step]
                menu.items.move(menu.active_item, target)
                menu.active_item = target
        changed()
        return {'FINISHED'}


class CPM_OT_select_item(Operator):
    bl_idname = 'cpm.select_item'
    bl_label = 'Select Button'
    bl_description = 'Edit this button'
    bl_options = {'INTERNAL'}
    index: IntProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        menu = selected_menu(context)
        if not menu or not 0 <= self.index < len(menu.items):
            return {'CANCELLED'}
        menu.active_item = self.index
        menu.edit_direction = root_item(menu, menu.items[self.index]).direction
        return {'FINISHED'}


class CPM_OT_fold_direction(Operator):
    bl_idname = 'cpm.fold_direction'
    bl_label = 'Collapse Direction'
    bl_description = 'Collapse or expand the buttons of this direction'
    bl_options = {'INTERNAL'}
    direction: StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        menu = selected_menu(context)
        if not menu or self.direction not in DIRECTION_NAMES:
            return {'CANCELLED'}
        menu.folded = menu.folded ^ {self.direction}
        return {'FINISHED'}


def relocate(menu, item_id, mode, target_id='', direction=''):
    """Move a button (with its list) after another button, into a list or to a direction.

    Returns an error message, or '' on success. Sibling order is collection order.
    """
    index = item_index(menu)
    item = index.get(item_id)
    if item is None:
        return 'The picked-up button no longer exists'
    family = {i.uid for i, _ in subtree(menu, item)}
    if mode == 'DIRECTION':
        if direction not in DIRECTION_NAMES:
            return 'Unknown direction'
        parent_id, root_direction = '', direction
        others = [n for n, i in enumerate(menu.items)
                  if i.direction == direction and top_level(menu, i, index) and i.uid != item_id]
        anchor = ('BEFORE', others[0]) if others else None
    else:
        target = index.get(target_id)
        if target is None or target.uid in family:
            return 'A button cannot be placed inside itself'
        if mode == 'INTO':
            if target.kind != 'FLYOUT':
                return 'Only a submenu list can contain buttons'
            parent_id = target.uid
            children = [n for n, i in enumerate(menu.items) if i.parent_id == target.uid and i.uid != item_id]
            anchor = ('AFTER', children[-1]) if children else None
        else:
            parent = item_parent(menu, target, index)
            parent_id = parent.uid if parent else ''
            anchor = ('AFTER', next(n for n, i in enumerate(menu.items) if i.uid == target.uid))
        root_direction = root_item(menu, target).direction
    item.parent_id = parent_id
    for member, _ in subtree(menu, item):
        member.direction = root_direction
    if anchor:
        where, target_position = anchor
        position = next(n for n, i in enumerate(menu.items) if i.uid == item_id)
        if where == 'AFTER':
            destination = target_position if position < target_position else target_position + 1
        else:
            destination = target_position - 1 if position < target_position else target_position
        if destination != position:
            menu.items.move(position, destination)
    menu.active_item = next(n for n, i in enumerate(menu.items) if i.uid == item_id)
    menu.edit_direction = root_direction
    menu.folded = menu.folded - {root_direction}
    return ''


class CPM_OT_pick_up(Operator):
    bl_idname = 'cpm.pick_up'
    bl_label = 'Pick Up Button'
    bl_description = 'Pick up this button (with its list), then click where it should go'
    bl_options = {'INTERNAL'}
    index: IntProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        menu = selected_menu(context)
        if not menu or not 0 <= self.index < len(menu.items):
            return {'CANCELLED'}
        uid = menu.items[self.index].uid
        menu.moving = '' if menu.moving == uid else uid
        menu.active_item = self.index
        return {'FINISHED'}


class CPM_OT_place(Operator):
    bl_idname = 'cpm.place'
    bl_label = 'Place Button'
    bl_options = {'INTERNAL'}
    mode: EnumProperty(items=(
        ('AFTER', 'After', 'Place the picked-up button after this one'),
        ('INTO', 'Into List', 'Place the picked-up button at the end of this submenu list'),
        ('DIRECTION', 'Direction', 'Place the picked-up button first in this pie direction'),
        ('CANCEL', 'Cancel', 'Put the button back where it was')))
    target: StringProperty(options={'SKIP_SAVE'})
    direction: StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        return cls.bl_rna.properties['mode'].enum_items[properties.mode].description

    def execute(self, context):
        menu = selected_menu(context)
        if not menu or not menu.moving:
            return {'CANCELLED'}
        moving, menu.moving = menu.moving, ''
        if self.mode == 'CANCEL':
            return {'FINISHED'}
        error = relocate(menu, moving, self.mode, self.target, self.direction)
        if error:
            self.report({'WARNING'}, error)
            return {'CANCELLED'}
        changed()
        return {'FINISHED'}


def parent_enum(self, context):
    global _parent_items
    menu = selected_menu(context)
    item = selected_item(menu)
    _parent_items = [(ROOT_PARENT, 'Pie (top level)', 'Place the button directly on the pie', 'MENU_PANEL', 0)]
    if item:
        excluded = {i.uid for i, _ in subtree(menu, item)}
        for n, other in enumerate(menu.items):
            if other.kind == 'FLYOUT' and other.uid not in excluded:
                where = DIRECTION_NAMES[root_item(menu, other).direction]
                _parent_items.append((other.uid, other.name + '  [' + where + ']', 'Submenu list ' + other.name,
                                      'RIGHTARROW_THIN', n + 1))
    return _parent_items


class CPM_OT_set_parent(Operator):
    bl_idname = 'cpm.set_parent'
    bl_label = 'Move to Submenu List'
    bl_description = 'Move the selected button into a submenu list, or back onto the pie'
    bl_property = 'choice'
    choice: EnumProperty(items=parent_enum)

    def invoke(self, context, event):
        if not selected_item(selected_menu(context)):
            return {'CANCELLED'}
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        menu = selected_menu(context)
        item = selected_item(menu)
        if not item:
            return {'CANCELLED'}
        direction = root_item(menu, item).direction
        if self.choice == ROOT_PARENT:
            item.parent_id = ''
            item.direction = direction
        else:
            target = next((i for i in menu.items if i.uid == self.choice and i.kind == 'FLYOUT'), None)
            if not target or target.uid in {i.uid for i, _ in subtree(menu, item)}:
                self.report({'ERROR'}, 'A button cannot be moved into its own list')
                return {'CANCELLED'}
            item.parent_id = target.uid
            item.direction = root_item(menu, target).direction
        menu.edit_direction = root_item(menu, item).direction
        changed()
        return {'FINISHED'}


class CPM_OT_direction(Operator):
    bl_idname = 'cpm.select_direction'
    bl_label = 'Select Pie Direction'
    direction: StringProperty()

    def execute(self, context):
        menu = selected_menu(context)
        if not menu:
            return {'CANCELLED'}
        menu.edit_direction = self.direction
        menu.folded = menu.folded - {self.direction}
        lookup = item_index(menu)
        for index, item in enumerate(menu.items):
            if item.direction == self.direction and top_level(menu, item, lookup):
                menu.active_item = index
                break
        return {'FINISHED'}


def operators_enum(self, context):
    return _operator_items


class CPM_OT_search_operator(Operator):
    bl_idname = 'cpm.search_operator'
    bl_label = 'Find Blender Command'
    bl_property = 'choice'
    menu_id: StringProperty()
    item_id: StringProperty()
    choice: EnumProperty(items=operators_enum)

    def invoke(self, context, event):
        global _operator_items
        _operator_items = []
        for category in dir(bpy.ops):
            for name in dir(getattr(bpy.ops, category)):
                try:
                    identifier, _, rna = operator_info(category + '.' + name)
                    _operator_items.append((identifier, rna.name + '  [' + identifier + ']', rna.description or identifier))
                except (ValueError, AttributeError):
                    continue
        _operator_items.sort(key=lambda i: i[1].lower())
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        item = find_item(self.menu_id, self.item_id, context)
        if not item:
            return {'CANCELLED'}
        try:
            identifier, _, rna = operator_info(self.choice)
        except (ValueError, AttributeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        item.operator_id = identifier
        item.properties_json = '{}'
        item.name = rna.name
        return {'FINISHED'}


def icons_enum(self, context):
    return _icon_items


class CPM_OT_search_icon(Operator):
    bl_idname = 'cpm.search_icon'
    bl_label = 'Find Icon'
    bl_property = 'choice'
    menu_id: StringProperty()
    item_id: StringProperty()
    choice: EnumProperty(items=icons_enum)

    def invoke(self, context, event):
        global _icon_items
        icons = bpy.types.UILayout.bl_rna.functions['prop'].parameters['icon'].enum_items
        _icon_items = [(i.identifier, i.identifier, i.identifier, i.value, index)
                       for index, i in enumerate(icons) if i.identifier]
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        item = find_item(self.menu_id, self.item_id, context)
        if not item:
            return {'CANCELLED'}
        item.icon = self.choice
        return {'FINISHED'}


class CPM_OT_submenu(Operator):
    bl_idname = 'cpm.select_submenu'
    bl_label = 'Choose Submenu'
    bl_property = 'choice'
    menu_id: StringProperty()
    item_id: StringProperty()
    choice: EnumProperty(items=menu_enum)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        item = find_item(self.menu_id, self.item_id, context)
        if not item:
            return {'CANCELLED'}
        item.submenu_id = self.choice
        target = find_menu(self.choice, context)
        if target:
            item.name = target.name
        return {'FINISHED'}


class CPM_OT_record_key(Operator):
    bl_idname = 'cpm.record_shortcut'
    bl_label = 'Record Shortcut'
    bl_description = 'Press the desired key combination; Esc cancels'
    menu_id: StringProperty()

    def invoke(self, context, event):
        global _recording
        context.window_manager.modal_handler_add(self)
        if context.area:
            context.area.header_text_set('Custom Pie: press the shortcut keys (Esc or a click cancels)')
        _recording = self.menu_id
        redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'ESC':
            self.cancel(context)
            return {'CANCELLED'}
        if event.type in MOUSE_BUTTONS and event.value == 'PRESS':
            # A click means the user moved on; never bind a mouse button.
            self.report({'WARNING'}, 'Shortcut recording cancelled: press a keyboard key')
            self.cancel(context)
            return {'CANCELLED'}
        if event.value != 'PRESS' or not shortcut_key_allowed(event.type):
            # Pointer movement, scrolling and modifiers alone keep waiting for a key.
            return {'PASS_THROUGH'} if is_pointer_event(event.type) else {'RUNNING_MODAL'}
        menu = find_menu(self.menu_id, context)
        if menu:
            global _suspend_updates
            _suspend_updates = True
            try:
                menu.key = event.type
                menu.ctrl, menu.shift = event.ctrl, event.shift
                menu.alt, menu.oskey = event.alt, event.oskey
                menu.hotkey_enabled = True
            finally:
                _suspend_updates = False
            binding_changed()
        self.cancel(context)
        return {'FINISHED'}

    def cancel(self, context):
        global _recording
        _recording = ''
        if context.area:
            context.area.header_text_set(None)
        redraw()


def script_text(item, menu):
    for text in bpy.data.texts:
        if text.get('cpm_menu_id') == menu.uid and text.get('cpm_item_id') == item.uid:
            if item.script != text.get('cpm_base', item.script) and text.as_string() == text.get('cpm_base'):
                # The button changed elsewhere (import, reload) and the draft was not edited.
                text.from_string(item.script)
                text['cpm_base'] = item.script
            return text
    text = bpy.data.texts.new('CPM - ' + menu.name + ' - ' + item.name + '.py')
    text.write(item.script)
    text['cpm_menu_id'], text['cpm_item_id'] = menu.uid, item.uid
    # The code the draft started from: Save applies a draft only over that code.
    text['cpm_base'] = item.script
    return text


def apply_script_drafts(context):
    """Copy edited Text Editor drafts into their buttons; returns (applied, problems)."""
    applied, problems = 0, []
    for text in bpy.data.texts:
        item = find_item(text.get('cpm_menu_id'), text.get('cpm_item_id'), context) if text.get('cpm_menu_id') else None
        if not item or item.kind != 'SCRIPT':
            continue
        source = text.as_string()
        if source == item.script:
            continue
        if item.script != text.get('cpm_base', item.script):
            problems.append(item.name + ': the button changed after the draft was opened')
            continue
        try:
            compile(source, text.name, 'exec')
        except SyntaxError as exc:
            problems.append(item.name + ': line ' + str(exc.lineno) + ': ' + str(exc.msg))
            continue
        item.script = source
        text['cpm_base'] = source
        applied += 1
    return applied, problems


class CPM_OT_edit_script(Operator):
    bl_idname = 'cpm.edit_script'
    bl_label = 'Edit in Text Editor'
    bl_description = ('Open the code in the Text Editor; Save Configuration (or Apply to Pie Button '
                      'in the Text Editor sidebar) copies your edits into the button')

    def execute(self, context):
        menu = selected_menu(context)
        item = selected_item(menu)
        if not item or not context.area:
            return {'CANCELLED'}
        text = script_text(item, menu)
        area = next((a for a in context.screen.areas if a.type == 'TEXT_EDITOR'), context.area)
        area.type = 'TEXT_EDITOR'
        space = area.spaces.active
        space.text = text
        space.show_region_ui = True
        space.show_line_numbers = True
        space.show_syntax_highlight = True
        # Start at the first line: a new draft would otherwise be scrolled to its end.
        text.cursor_set(0)
        space.top = 0
        self.report({'INFO'}, 'Edit the code, then press Save Configuration')
        return {'FINISHED'}


class CPM_OT_apply_script(Operator):
    bl_idname = 'cpm.apply_script'
    bl_label = 'Apply to Pie Button'
    bl_description = 'Compile the current draft and save its code in add-on preferences'

    def execute(self, context):
        text = context.space_data.text if context.area and context.area.type == 'TEXT_EDITOR' else None
        item = find_item(text.get('cpm_menu_id'), text.get('cpm_item_id'), context) if text else None
        if not item or item.kind != 'SCRIPT':
            self.report({'ERROR'}, 'The target script button no longer exists')
            return {'CANCELLED'}
        source = text.as_string()
        try:
            compile(source, text.name, 'exec')
        except SyntaxError as exc:
            self.report({'ERROR'}, 'Line ' + str(exc.lineno) + ': ' + exc.msg)
            return {'CANCELLED'}
        item.script = source
        text['cpm_base'] = source
        self.report({'INFO'}, 'Script applied. Save configuration to keep it after restarting Blender.')
        return {'FINISHED'}


def drop_scratch():
    """Remove the keymap item that Edit Arguments uses to hold operator properties."""
    global _scratch
    if _scratch is None:
        return
    km, kmi = _scratch
    _scratch = None
    try:
        km.keymap_items.remove(kmi)
        if not km.keymap_items:
            bpy.context.window_manager.keyconfigs.addon.keymaps.remove(km)
    except (ReferenceError, RuntimeError, AttributeError):
        pass


def scratch_properties(identifier, values):
    """Real OperatorProperties of a command, filled with stored values, without running it:
    a keymap item holds them, as in the keymap editor."""
    global _scratch
    drop_scratch()
    kc = bpy.context.window_manager.keyconfigs.addon
    km = kc.keymaps.new(name='Custom Pie Arguments', space_type='EMPTY')
    kmi = km.keymap_items.new(identifier, 'NONE', 'PRESS')
    _scratch = (km, kmi)
    for key, value in values.items():
        setattr(kmi.properties, key, value)
    return kmi


class CPM_OT_edit_arguments(Operator):
    bl_idname = 'cpm.edit_arguments'
    bl_label = 'Command Arguments'
    bl_description = "Edit the command's arguments as regular fields, like in the keymap editor"
    bl_options = {'INTERNAL'}
    menu_id: StringProperty(options={'SKIP_SAVE'})
    item_id: StringProperty(options={'SKIP_SAVE'})

    def invoke(self, context, event):
        item = find_item(self.menu_id, self.item_id, context)
        if not item or item.kind != 'OPERATOR':
            return {'CANCELLED'}
        try:
            identifier, _, values = operator_properties(item)
            kmi = scratch_properties(identifier, values)
        except (ValueError, TypeError, AttributeError) as exc:
            drop_scratch()
            self.report({'ERROR'}, str(exc)[:300])
            return {'CANCELLED'}
        if kmi.properties is None or not any(
                p.identifier != 'rna_type' for p in kmi.properties.bl_rna.properties):
            drop_scratch()
            self.report({'INFO'}, identifier + ' has no arguments')
            return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(
            self, width=420, title=item.name + ': ' + identifier, confirm_text='Apply')

    def draw(self, context):
        layout = self.layout
        if _scratch is None:
            return
        layout.template_keymap_item_properties(_scratch[1])
        note = layout.row()
        note.active = False
        note.label(text="Grey fields are not stored: they keep Blender's defaults.", icon='INFO')

    def execute(self, context):
        item = find_item(self.menu_id, self.item_id, context)
        try:
            if item and _scratch is not None:
                item.properties_json = json.dumps(capture_properties(_scratch[1].properties), ensure_ascii=False)
        except ValueError as exc:
            self.report({'ERROR'}, str(exc)[:300])
            return {'CANCELLED'}
        finally:
            drop_scratch()
        return {'FINISHED'}

    def cancel(self, context):
        drop_scratch()


class CPM_OT_validate(Operator):
    bl_idname = 'cpm.validate_button'
    bl_label = 'Validate Button'
    bl_description = 'Check syntax and operator properties without running the command'

    def execute(self, context):
        item = selected_item(selected_menu(context))
        if not item:
            return {'CANCELLED'}
        try:
            if item.kind == 'OPERATOR':
                identifier, _, props = operator_properties(item)
                # A temporary KeyMapItem gives real OperatorProperties without executing.
                kc = context.window_manager.keyconfigs.addon
                km = kc.keymaps.new(name='CPM Validation', space_type='EMPTY')
                kmi = km.keymap_items.new(identifier, 'NONE', 'PRESS')
                try:
                    for key, value in props.items():
                        setattr(kmi.properties, key, value)
                finally:
                    km.keymap_items.remove(kmi)
                    if not km.keymap_items:
                        kc.keymaps.remove(km)
            elif item.kind == 'SCRIPT':
                compile(item.script, '<Custom Pie>', 'exec')
            elif item.kind == 'SUBMENU' and not find_menu(item.submenu_id, context):
                raise ValueError('Choose an existing submenu')
        except Exception as exc:
            self.report({'ERROR'}, str(exc)[:300])
            return {'CANCELLED'}
        self.report({'INFO'}, 'Valid. Availability also depends on the current editor and mode.')
        return {'FINISHED'}


class CPM_OT_save(Operator):
    bl_idname = 'cpm.save_configuration'
    bl_label = 'Save Configuration'
    bl_description = 'Save Blender preferences, including all pie menus and their scripts'

    def invoke(self, context, event):
        if saved_elsewhere():
            return context.window_manager.invoke_confirm(
                self, event, title='Overwrite menus saved by another Blender?',
                message='Another running Blender saved its pie menus after this one loaded them. '
                        'Saving replaces them with the menus shown here.',
                confirm_text='Overwrite', icon='WARNING')
        return self.execute(context)

    def execute(self, context):
        applied, problems = apply_script_drafts(context)
        try:
            save_configuration(preferences(context))
            result = bpy.ops.wm.save_userpref()
        except (RuntimeError, OSError, ValueError) as exc:
            self.report({'ERROR'}, str(exc)[:300])
            return {'CANCELLED'}
        if problems:
            self.report({'WARNING'}, 'Saved; script drafts not applied: ' + '; '.join(problems)[:250])
        elif 'FINISHED' in result:
            self.report({'INFO'}, 'Configuration saved' + (
                ' with ' + str(applied) + ' edited script' + ('s' if applied > 1 else '') if applied else ''))
        return result


class CPM_OT_load_saved(Operator):
    bl_idname = 'cpm.load_saved'
    bl_label = 'Load Saved Menus'
    bl_description = ('Replace the menus shown here with the last saved configuration, '
                      'for example one saved by another running Blender. The current menus are backed up')

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title='Load the saved menus?',
            message='Unsaved changes made here are replaced (a backup copy is written first).',
            confirm_text='Load', icon='QUESTION')

    def execute(self, context):
        saved = read_configuration()
        if not saved or not saved[1]:
            self.report({'WARNING'}, 'No saved configuration with menus was found')
            return {'CANCELLED'}
        try:
            replace_menus(preferences(context), saved[1], saved[0])
        except (ValueError, TypeError, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc)[:300])
            return {'CANCELLED'}
        self.report({'INFO'}, 'Saved menus loaded')
        return {'FINISHED'}


class CPM_OT_dismiss(Operator):
    bl_idname = 'cpm.dismiss_notice'
    bl_label = 'Keep Mine'
    bl_description = 'Hide this message. Save Configuration will ask before replacing the other menus'
    bl_options = {'INTERNAL'}
    what: StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        global _notice, _ignored_stamp
        if self.what == 'NOTICE':
            _notice = ''
        else:
            _ignored_stamp = disk_stamp()
        changed()
        return {'FINISHED'}


class CPM_OT_export(Operator, ExportHelper):
    bl_idname = 'cpm.export_menus'
    bl_label = 'Export Pie Menus'
    filename_ext = '.json'
    filter_glob: StringProperty(default='*.json', options={'HIDDEN'})

    def execute(self, context):
        prefs = preferences(context)
        data = {'format': 'custom_pie_menu', 'version': DOCUMENT_VERSION,
                'menus': [serialize_menu(m) for m in prefs.menus]}
        try:
            Path(self.filepath).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        except OSError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, 'Exported ' + str(len(prefs.menus)) + ' menus')
        return {'FINISHED'}


class CPM_OT_import(Operator, ImportHelper):
    bl_idname = 'cpm.import_menus'
    bl_label = 'Import Pie Menus'
    filename_ext = '.json'
    filter_glob: StringProperty(default='*.json', options={'HIDDEN'})

    def execute(self, context):
        try:
            path = Path(self.filepath)
            if path.stat().st_size > 64 * 1024 * 1024:
                raise ValueError('File is larger than 64 MB')
            menus = validate_document(json.loads(path.read_text(encoding='utf-8-sig')))
            scripts = append_menus(preferences(context), menus, disable_scripts=True)
        except (OSError, ValueError, TypeError, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc)[:300])
            return {'CANCELLED'}
        if scripts:
            self.report({'WARNING'}, 'Menus imported with ' + str(scripts) + ' Python script button(s) turned off. '
                        'Python scripts can do anything on this computer: read each one (Edit in Text Editor), '
                        'then tick it in the button list. Shortcuts are off until you enable them.')
        else:
            self.report({'INFO'}, 'Menus imported. Shortcuts are off until you enable them.')
        return {'FINISHED'}


def add_button(menu, name, direction, operator='', props=None, icon='NONE', **kwargs):
    item = menu.items.add()
    item.uid, item.name, item.direction = new_id(), name, direction
    item.icon = icon
    if operator:
        item.operator_id = operator
    item.properties_json = json.dumps(props or {})
    for key, value in kwargs.items():
        setattr(item, key, value)
    return item


def create_demo(prefs):
    global _suspend_updates
    _suspend_updates = True
    try:
        menu = prefs.menus.add()
        menu.uid, menu.name = new_id(), 'Modeling'
        ensure_sectors(menu)
        menu.hotkey_enabled = True
        add_button(menu, 'Vertex', 'W', 'mesh.select_mode', {'type': 'VERT'}, 'VERTEXSEL')
        add_button(menu, 'Edge', 'S', 'mesh.select_mode', {'type': 'EDGE'}, 'EDGESEL')
        add_button(menu, 'Face', 'E', 'mesh.select_mode', {'type': 'FACE'}, 'FACESEL')
        add_button(menu, 'Object / Edit', 'N', 'object.editmode_toggle', icon='EDITMODE_HLT')
        add_button(menu, 'Move', 'NW', 'transform.translate', icon='EMPTY_ARROWS', icon_only=True)
        add_button(menu, 'Rotate', 'NW', 'transform.rotate', icon='DRIVER_ROTATIONAL_DIFFERENCE', icon_only=True, inline=True)
        add_button(menu, 'Scale', 'NW', 'transform.resize', icon='FULLSCREEN_ENTER', icon_only=True, inline=True)
        add_button(menu, 'Smooth', 'NE', 'object.shade_smooth', icon='SHADING_RENDERED')
        add_button(menu, 'Frame selected', 'SE', 'view3d.view_selected', icon='VIEWZOOM')
        uv = add_button(menu, 'UV', 'SE', icon='UV', kind='FLYOUT').uid
        for name, operator, props, icon in (
                ('Unwrap', 'uv.unwrap', {}, 'UV'),
                ('Smart UV Project', 'uv.smart_project', {}, 'MOD_UVPROJECT'),
                ('Mark Seam', 'mesh.mark_seam', {'clear': False}, 'EDGESEL'),
                ('Clear Seam', 'mesh.mark_seam', {'clear': True}, 'X')):
            add_button(menu, name, 'SE', operator, props, icon, parent_id=uv)
        add_button(menu, 'Wire overlay', 'SW', icon='SHADING_WIRE', kind='SCRIPT',
                   script="space = context.space_data\nif space.type == 'VIEW_3D':\n    space.overlay.show_wireframes = not space.overlay.show_wireframes\n")
        second = prefs.menus.add()
        second.uid, second.name = new_id(), 'Add Primitives'
        ensure_sectors(second)
        add_button(second, 'Cube', 'W', 'mesh.primitive_cube_add', icon='MESH_CUBE')
        add_button(second, 'Sphere', 'E', 'mesh.primitive_uv_sphere_add', icon='MESH_UVSPHERE')
        add_button(second, 'Plane', 'S', 'mesh.primitive_plane_add', icon='MESH_PLANE')
        add_button(second, 'Cylinder', 'N', 'mesh.primitive_cylinder_add', icon='MESH_CYLINDER')
        add_button(menu, 'Add primitives...', 'NE', icon='ADD', kind='SUBMENU', submenu_id=second.uid)
        prefs.active_menu = 0
    finally:
        _suspend_updates = False
    rebuild_keymaps()
    changed()


class CPM_OT_demo(Operator):
    bl_idname = 'cpm.add_demo'
    bl_label = 'Add Example Menus'

    def execute(self, context):
        prefs = preferences(context)
        # Extra examples should not take over the initial shortcut.
        existing = len(prefs.menus)
        create_demo(prefs)
        if existing:
            prefs.menus[existing].hotkey_enabled = False
            prefs.active_menu = existing
        return {'FINISHED'}


class CPM_UL_menus(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, 'enabled', text='')
        row.prop(item, 'name', text='', emboss=False, icon='MENU_PANEL')
        if item.hotkey_enabled:
            row.label(text=shortcut(item))


def item_icon_args(item):
    if item.custom_icon:
        custom = assets.preview_icon(item.custom_icon)
        if custom:
            return {'icon_value': custom}
    icon = icon_id(item.icon)
    return {'icon': icon if icon != 'NONE' else KIND_ICONS[item.kind]}


def draw_tree_row(layout, menu, item, depth, position, active, lookup, family):
    row = layout.row(align=True)
    for _ in range(depth):
        row.label(text='', icon='BLANK1')
    row.prop(item, 'enabled', text='')
    parent = item_parent(menu, item, lookup)
    body = row.row(align=True)
    # Buttons of a list whose owner is no longer a "Submenu list" are kept but not shown.
    body.active = item.enabled and (parent is None or parent.kind == 'FLYOUT')
    body.alignment = 'LEFT'
    label = '— spacer —' if item.kind == 'SEPARATOR' else item.name
    selected = item == active
    op = body.operator('cpm.select_item', text=label, emboss=selected, depress=selected, **item_icon_args(item))
    op.index = position
    tail = row.row(align=True)
    tail.alignment = 'RIGHT'
    tail.active = body.active
    if item.kind == 'FLYOUT':
        tail.label(text=str(len(child_items(menu, item.uid))), icon='RIGHTARROW_THIN')
    elif item.kind in {'SCRIPT', 'SUBMENU'}:
        tail.label(text='', icon=KIND_ICONS[item.kind])
    places = row.row(align=True)
    places.alignment = 'RIGHT'
    if not menu.moving:
        places.operator('cpm.pick_up', text='', icon='GRIP', emboss=False).index = position
    elif item.uid in family:
        places.operator('cpm.pick_up', text='', icon='GRIP', depress=True).index = position
    else:
        if item.kind == 'FLYOUT':
            op = places.operator('cpm.place', text='', icon='RIGHTARROW_THIN')
            op.mode, op.target = 'INTO', item.uid
        op = places.operator('cpm.place', text='', icon='TRIA_DOWN_BAR')
        op.mode, op.target = 'AFTER', item.uid


def draw_button_tree(layout, menu):
    """Every button grouped under its pie direction; list buttons are nested below their owner."""
    active = selected_item(menu)
    lookup = item_index(menu)
    positions = {i.uid: n for n, i in enumerate(menu.items)}
    moving = lookup.get(menu.moving)
    family = {i.uid for i, _ in subtree(menu, moving)} if moving else set()
    if moving:
        banner = layout.box()
        row = banner.row(align=True)
        row.label(text='Moving: ' + moving.name, icon='GRIP')
        row.operator('cpm.place', text='Cancel', icon='X').mode = 'CANCEL'
        hints = banner.row()
        hints.label(text='After a button', icon='TRIA_DOWN_BAR')
        hints.label(text='Into a list', icon='RIGHTARROW_THIN')
        hints.label(text='First in a direction', icon='IMPORT')
    layout.row().prop(menu, 'tree_mode', expand=True)
    directions = TREE_ORDER if menu.tree_mode == 'ALL' else (menu.edit_direction,)
    for direction in directions:
        rows = direction_tree(menu, direction)
        count = sum(1 for item, depth in rows if not depth)
        folded = menu.tree_mode == 'ALL' and direction in menu.folded
        box = layout.box()
        column = box.column(align=True)
        head = column.row(align=True)
        if menu.tree_mode == 'ALL':
            head.operator('cpm.fold_direction', text='', emboss=False,
                          icon='TRIA_RIGHT' if folded or not rows else 'TRIA_DOWN').direction = direction
        title = head.row(align=True)
        title.active = bool(rows) or direction == menu.edit_direction
        title.alignment = 'LEFT'
        title.operator('cpm.select_direction', text=DIRECTION_NAMES[direction] + ('  ·  ' + str(count) if count else ''),
                       icon_value=assets.direction_icon(direction), emboss=direction == menu.edit_direction,
                       depress=direction == menu.edit_direction).direction = direction
        tail = head.row(align=True)
        tail.alignment = 'RIGHT'
        if moving:
            op = tail.operator('cpm.place', text='', icon='IMPORT')
            op.mode, op.direction = 'DIRECTION', direction
        else:
            add = tail.operator('cpm.item_edit', text='', icon='ADD', emboss=False)
            add.action, add.direction = 'ADD', direction
        if folded:
            continue
        for item, depth in rows:
            draw_tree_row(column, menu, item, depth, positions[item.uid], active, lookup, family)
    row = layout.row(align=True)
    row.operator('cpm.item_edit', text='Add', icon='ADD').action = 'ADD'
    sub = row.row(align=True)
    sub.enabled = list_owner(menu, active) is not None
    sub.operator('cpm.item_edit', text='Add to List', icon='RIGHTARROW_THIN').action = 'ADD_CHILD'
    sub = row.row(align=True)
    sub.enabled = active is not None
    for action, icon in (('UP', 'TRIA_UP'), ('DOWN', 'TRIA_DOWN'), ('DUPLICATE', 'DUPLICATE'), ('REMOVE', 'REMOVE')):
        sub.operator('cpm.item_edit', text='', icon=icon).action = action


def target_operator(layout, identifier, menu, item, **kwargs):
    op = layout.operator(identifier, **kwargs)
    op.menu_id, op.item_id = menu.uid, item.uid
    return op


def foldout(layout, prefs, field, title, summary=''):
    box = layout.box()
    expanded = getattr(prefs, field)
    row = box.row(align=True)
    row.prop(prefs, field, text=title, emboss=False,
             icon='TRIA_DOWN' if expanded else 'TRIA_RIGHT')
    if summary and not expanded:
        sub = row.row()
        sub.alignment = 'RIGHT'
        sub.active = False
        sub.label(text=summary)
    return box.column(align=False) if expanded else None


def split_column(layout):
    """Labels on the left, fields on the right, as in Blender's own property panels."""
    column = layout.column()
    column.use_property_split = True
    column.use_property_decorate = False
    return column


def pending_drafts(context):
    """Script drafts edited in the Text Editor and not yet copied into their buttons."""
    count = 0
    for text in bpy.data.texts:
        if text.get('cpm_menu_id'):
            item = find_item(text.get('cpm_menu_id'), text.get('cpm_item_id'), context)
            if item and item.kind == 'SCRIPT' and text.as_string() != item.script:
                count += 1
    return count


def draw_toolbar(layout, context, fold_buttons=True):
    unsaved = _unsaved or pending_drafts(context)
    row = layout.row(align=True)
    save = row.row(align=True)
    save.alert = bool(unsaved)
    save.operator('cpm.save_configuration', text='Save Configuration' + (' *' if unsaved else ''), icon='FILE_TICK')
    row.operator('cpm.import_menus', text='', icon='IMPORT')
    row.operator('cpm.export_menus', text='', icon='EXPORT')
    if fold_buttons:
        row.operator('cpm.fold_sections', text='', icon='TRIA_RIGHT').expanded = False
        row.operator('cpm.fold_sections', text='', icon='TRIA_DOWN').expanded = True
    if unsaved:
        hint = layout.row()
        hint.active = False
        hint.label(text='Unsaved changes', icon='DOT')


def draw_sync_banner(layout):
    if _notice:
        box = layout.box()
        row = box.row()
        row.label(text=_notice, icon='INFO')
        row.operator('cpm.dismiss_notice', text='', icon='X', emboss=False).what = 'NOTICE'
    if saved_elsewhere() and disk_stamp() != _ignored_stamp:
        box = layout.box()
        box.alert = True
        box.label(text='Another Blender saved menus', icon='ERROR')
        row = box.row(align=True)
        row.operator('cpm.load_saved', text='Load Them', icon='IMPORT')
        row.operator('cpm.dismiss_notice', text='Keep Mine').what = 'STAMP'


def draw_menus(layout, context, prefs, menu, item):
    row = layout.row()
    row.template_list('CPM_UL_menus', '', prefs, 'menus', prefs, 'active_menu', rows=3)
    col = row.column(align=True)
    for action, icon in [('ADD', 'ADD'), ('DUPLICATE', 'DUPLICATE'), ('REMOVE', 'REMOVE')]:
        col.operator('cpm.menu_edit', text='', icon=icon).action = action
    if not menu:
        layout.operator('cpm.add_demo', icon='ADD')
        return
    row = layout.row(align=True)
    row.operator('cpm.open_menu', text='Open Pie', icon='PLAY').menu_id = menu.uid
    row.operator('cpm.choose_menu', text='Choose Menu', icon='VIEWZOOM')


def draw_menu_settings(layout, context, prefs, menu, item):
    column = split_column(layout)
    column.prop(menu, 'name', text='Name')
    column.prop(menu, 'angle_select')


def draw_shortcut(layout, context, prefs, menu, item):
    recording = _recording == menu.uid
    row = layout.row(align=True)
    row.prop(menu, 'hotkey_enabled', text='Enabled')
    record = row.row(align=True)
    record.alert = recording
    record.operator('cpm.record_shortcut', text='Press keys… (Esc cancels)' if recording else 'Record',
                    icon='REC' if recording else 'EVENT_K', depress=recording).menu_id = menu.uid
    if not menu.hotkey_enabled:
        return
    hint = layout.row()
    hint.active = False
    hint.label(text='Hold ' + shortcut(menu) + ', point at a button, release')
    row = layout.row(align=True)
    for field in ('ctrl', 'shift', 'alt', 'oskey'):
        row.prop(menu, field, toggle=True)
    column = split_column(layout)
    column.prop(menu, 'key')
    column.prop(menu, 'scope')
    for issue in binding_issues(menu, context):
        layout.label(text=issue, icon='ERROR')


def preview_text(menu, direction):
    """First button of a direction and how many more it has, for the wheel preview."""
    tops = [i for i, depth in direction_tree(menu, direction) if not depth]
    if not tops:
        return '·'
    first = tops[0]
    text = '—' if first.kind == 'SEPARATOR' else first.name
    return text + ('  +' + str(len(tops) - 1) if len(tops) > 1 else '')


def draw_wheel(layout, context, prefs, menu, item):
    """The pie seen from above: each cell is a direction with its first button; click to select."""
    column = layout.column(align=True)
    for line in (('NW', 'N', 'NE'), ('W', None, 'E'), ('SW', 'S', 'SE')):
        row = column.row(align=True)
        row.scale_y = 1.3
        for direction in line:
            if direction is None:
                center = row.row(align=True)
                center.enabled = False
                center.operator('cpm.select_direction', text=menu.name, icon='MENU_PANEL').direction = menu.edit_direction
                continue
            row.operator('cpm.select_direction', text=preview_text(menu, direction),
                         icon_value=assets.direction_icon(direction),
                         depress=menu.edit_direction == direction).direction = direction
    hint = layout.row()
    hint.active = False
    hint.label(text='Selected: ' + DIRECTION_NAMES[menu.edit_direction] + '. New buttons go here.')


def draw_appearance(layout, context, prefs, menu, item):
    column = split_column(layout)
    column.prop(menu, 'palette')
    if menu.palette == 'THEME':
        column.prop(menu, 'opacity', slider=True)
    column.prop(menu, 'boxed')
    column.prop(menu, 'scale')
    sector = sector_settings(menu, menu.edit_direction)
    if sector:
        layout.label(text='Block: ' + DIRECTION_NAMES[menu.edit_direction], icon_value=assets.direction_icon(menu.edit_direction))
        column = split_column(layout)
        column.prop(sector, 'distance', slider=True)
        if menu.palette == 'BLOCKS':
            column.prop(sector, 'color')
            column.prop(sector, 'opacity', slider=True)
            column.prop(sector, 'text_color')
        layout.operator('cpm.reset_sector', text='Reset This Block', icon='LOOP_BACK')


def draw_buttons(layout, context, prefs, menu, item):
    draw_button_tree(layout, menu)
    if not menu.items:
        layout.label(text='Choose a direction, then + to add a button', icon='INFO')


def draw_button_settings(layout, context, prefs, menu, item):
    column = split_column(layout)
    column.prop(item, 'name')
    column.prop(item, 'kind')
    parent = item_parent(menu, item)
    if parent:
        row = layout.row(align=True)
        row.label(text='In list: ' + parent.name, icon='RIGHTARROW_THIN')
        row.operator('cpm.set_parent', text='Move…', icon='FORWARD')
    else:
        row = column.row(align=True)
        row.prop(item, 'direction')
        row.operator('cpm.set_parent', text='', icon='RIGHTARROW_THIN')
        column.prop(item, 'inline')


def draw_button_icons(layout, context, prefs, menu, item):
    row = layout.row(align=True)
    row.prop(item, 'icon')
    target_operator(row, 'cpm.search_icon', menu, item, text='', icon=icon_id(item.icon) if item.icon != 'NONE' else 'VIEWZOOM')
    row = layout.row(align=True)
    target_operator(row, 'cpm.import_icon', menu, item, text='Load Custom Icon', icon='FILE_IMAGE')
    if item.custom_icon:
        target_operator(row, 'cpm.clear_icon', menu, item, text='', icon='X')
        layout.label(text=item.custom_icon_name or 'Embedded icon', icon_value=assets.preview_icon(item.custom_icon))
    layout.prop(item, 'icon_only')


def arguments_summary(item):
    try:
        values = json.loads(item.properties_json or '{}')
    except ValueError:
        return 'Invalid JSON'
    if not isinstance(values, dict) or not values:
        return 'Defaults'
    return ', '.join(k + '=' + json.dumps(v, ensure_ascii=False) for k, v in values.items())


def draw_button_action(layout, context, prefs, menu, item):
    if item.kind == 'OPERATOR':
        target_operator(layout, 'cpm.search_operator', menu, item, text='Find Blender Command', icon='VIEWZOOM')
        column = split_column(layout)
        column.prop(item, 'operator_id', text='Command')
        column.prop(item, 'operator_context')
        box = layout.box()
        row = box.row(align=True)
        row.label(text='Arguments')
        target_operator(row, 'cpm.edit_arguments', menu, item, text='Edit…', icon='PREFERENCES')
        summary = box.row()
        summary.active = False
        summary.label(text=arguments_summary(item))
        box.prop(item, 'properties_json', text='JSON')
    elif item.kind == 'SCRIPT':
        layout.operator('cpm.edit_script', icon='TEXT')
        hint = layout.column(align=True)
        hint.active = False
        hint.label(text=str(len(item.script.splitlines())) + ' lines saved in this button')
        hint.label(text='Save Configuration copies Text Editor edits here')
    elif item.kind == 'SUBMENU':
        target = find_menu(item.submenu_id, context)
        target_operator(layout, 'cpm.select_submenu', menu, item,
                        text=target.name if target else 'Choose Submenu', icon='MENU_PANEL')
    elif item.kind == 'FLYOUT':
        layout.label(text=str(len(child_items(menu, item.uid))) + ' buttons; the list opens on hover')
        layout.operator('cpm.item_edit', text='Add Button to This List', icon='ADD').action = 'ADD_CHILD'
    if item.kind not in {'SEPARATOR', 'FLYOUT'}:
        layout.operator('cpm.validate_button', icon='CHECKMARK')


# (fold field, draw function, summary, needs, parent field) in drawing order. "needs" is
# 'menu' or 'item': the section is shown only when a menu / a button is selected.
SECTIONS = (
    ('show_menus', draw_menus, lambda menu, item: menu.name if menu else '', None, None),
    ('show_menu_settings', draw_menu_settings, None, 'menu', None),
    ('show_shortcut', draw_shortcut, lambda menu, item: shortcut(menu) if menu.hotkey_enabled else 'Off', 'menu', None),
    ('show_directions', draw_wheel, lambda menu, item: DIRECTION_NAMES[menu.edit_direction], 'menu', None),
    ('show_appearance', draw_appearance, None, 'menu', None),
    ('show_buttons', draw_buttons, lambda menu, item: str(len(menu.items)), 'menu', None),
    ('show_button_settings', draw_button_settings, lambda menu, item: item.name, 'item', None),
    ('show_button_icons', draw_button_icons, None, 'item', 'show_button_settings'),
    ('show_button_action', draw_button_action, lambda menu, item: KIND_NAMES[item.kind], 'item', 'show_button_settings'),
)
SECTION_TITLES = {field: title for field, title, _ in FOLD_SECTIONS}
SECTION_DEFAULTS = {field: default for field, _, default in FOLD_SECTIONS}
KIND_NAMES = {kind[0]: kind[1] for kind in KINDS}


def section_state(context):
    menu = selected_menu(context)
    return menu, selected_item(menu) if menu else None


def section_available(needs, menu, item):
    return needs is None or (needs == 'menu' and menu is not None) or (needs == 'item' and item is not None)


def draw_editor(layout, context):
    """The editor in the add-on preferences: every section folds with its arrow."""
    prefs = preferences(context)
    if not prefs:
        layout.label(text='Enable Custom Pie Menu in Preferences')
        return
    layout.operator_context = 'INVOKE_DEFAULT'
    draw_toolbar(layout, context)
    draw_sync_banner(layout)
    menu, item = section_state(context)
    holders = {None: layout}
    for field, draw, summary, needs, parent in SECTIONS:
        holder = holders.get(parent)
        if holder is None or not section_available(needs, menu, item):
            continue
        body = foldout(holder, prefs, field, SECTION_TITLES[field], summary(menu, item) if summary else '')
        holders[field] = body
        if body is not None:
            draw(body, context, prefs, menu, item)


class CPM_PT_editor(Panel):
    bl_label = 'Custom Pie Menu'
    bl_idname = 'CPM_PT_editor'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Custom Pie'

    def draw(self, context):
        layout = self.layout
        if not preferences(context):
            layout.label(text='Enable Custom Pie Menu in Preferences')
            return
        layout.operator_context = 'INVOKE_DEFAULT'
        draw_toolbar(layout, context, fold_buttons=False)
        draw_sync_banner(layout)


def section_panel(field, draw, summary, needs, parent):
    """A sidebar subpanel for one editor section: it folds like Blender's own panels
    (Ctrl+click folds the others, the state is kept with the screen layout)."""
    def poll(cls, context):
        return preferences(context) is not None and section_available(needs, *section_state(context))

    def draw_header_preset(self, context):
        if summary:
            text = summary(*section_state(context))
            if text:
                row = self.layout.row()
                row.active = False
                row.label(text=text[:24])

    def draw_panel(self, context):
        self.layout.operator_context = 'INVOKE_DEFAULT'
        menu, item = section_state(context)
        draw(self.layout, context, preferences(context), menu, item)

    name = 'CPM_PT_' + field[len('show_'):]
    return type(name, (Panel,), {
        'bl_idname': name, 'bl_label': SECTION_TITLES[field], 'bl_space_type': 'VIEW_3D',
        'bl_region_type': 'UI', 'bl_category': 'Custom Pie',
        'bl_parent_id': 'CPM_PT_' + parent[len('show_'):] if parent else 'CPM_PT_editor',
        'bl_options': set() if SECTION_DEFAULTS[field] else {'DEFAULT_CLOSED'},
        'poll': classmethod(poll), 'draw_header_preset': draw_header_preset, 'draw': draw_panel})


SECTION_PANELS = tuple(section_panel(*section) for section in SECTIONS)


class CPM_PT_text(Panel):
    bl_label = 'Pie Script'
    bl_idname = 'CPM_PT_text'
    bl_space_type = 'TEXT_EDITOR'
    bl_region_type = 'UI'
    # First in the Text tab, which the Text Editor sidebar opens with.
    bl_category = 'Text'
    bl_order = -1

    @classmethod
    def poll(cls, context):
        text = getattr(context.space_data, 'text', None)
        return text is not None and bool(text.get('cpm_menu_id'))

    def draw(self, context):
        layout = self.layout
        text = context.space_data.text
        item = find_item(text.get('cpm_menu_id'), text.get('cpm_item_id'), context) if text else None
        if item:
            layout.label(text='Button: ' + item.name)
            layout.operator('cpm.save_configuration', icon='FILE_TICK')
            layout.operator('cpm.apply_script', icon='CHECKMARK')
            hint = layout.column(align=True)
            hint.active = False
            hint.label(text='Save Configuration applies the code')
            hint.label(text='Back to the 3D View: Shift F5')
        else:
            layout.label(text='Open a script from the pie editor')


class CPM_Preferences(AddonPreferences):
    bl_idname = ADDON_ID
    menus: CollectionProperty(type=CPM_Menu)
    active_menu: IntProperty(default=0)
    initialized: BoolProperty(default=False)
    schema_version: IntProperty(default=0)
    config_stamp: StringProperty(description='Stamp of the configuration.json these menus were saved as')

    def draw(self, context):
        draw_editor(self.layout, context)


for _field, _title, _default in FOLD_SECTIONS:
    CPM_Preferences.__annotations__[_field] = BoolProperty(name=_title, default=_default, update=redraw)


class CPM_OT_fold_sections(Operator):
    bl_idname = 'cpm.fold_sections'
    bl_label = 'Fold Editor Sections'
    bl_options = {'INTERNAL'}
    expanded: BoolProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        return 'Expand all editor sections' if properties.expanded else 'Collapse all editor sections'

    def execute(self, context):
        prefs = preferences(context)
        for field, _, _ in FOLD_SECTIONS:
            setattr(prefs, field, self.expanded)
        return {'FINISHED'}


class CPM_OT_import_icon(Operator, ImportHelper):
    bl_idname = 'cpm.import_icon'
    bl_label = 'Load Custom Icon'
    bl_description = 'Embed an image in this button and keep a managed PNG copy in add-on data'
    filter_glob: StringProperty(default='*.png;*.jpg;*.jpeg;*.bmp;*.tga;*.tif;*.tiff', options={'HIDDEN'})
    menu_id: StringProperty()
    item_id: StringProperty()

    def execute(self, context):
        item = find_item(self.menu_id, self.item_id, context)
        if not item:
            return {'CANCELLED'}
        try:
            encoded, name = assets.import_icon(self.filepath)
            item.custom_icon, item.custom_icon_name = encoded, name
        except (OSError, ValueError, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc)[:250])
            return {'CANCELLED'}
        self.report({'INFO'}, 'Icon embedded. Save Configuration to keep it after restarting Blender.')
        return {'FINISHED'}


class CPM_OT_clear_icon(Operator):
    bl_idname = 'cpm.clear_icon'
    bl_label = 'Use Blender Icon'
    bl_description = 'Unassign the custom image and use the built-in icon again'
    menu_id: StringProperty()
    item_id: StringProperty()

    def execute(self, context):
        item = find_item(self.menu_id, self.item_id, context)
        if not item:
            return {'CANCELLED'}
        item.custom_icon = item.custom_icon_name = ''
        return {'FINISHED'}


class CPM_OT_reset_sector(Operator):
    bl_idname = 'cpm.reset_sector'
    bl_label = 'Reset Block Appearance'

    def execute(self, context):
        menu = selected_menu(context)
        sector = sector_settings(menu, menu.edit_direction) if menu else None
        if not sector:
            return {'CANCELLED'}
        for field in ('distance', 'color', 'opacity', 'text_color'):
            prop = CPM_Sector.bl_rna.properties[field]
            setattr(sector, field, prop.default_array[:] if prop.is_array else prop.default)
        return {'FINISHED'}


def target_menu_enum(self, context):
    global _target_menu_items
    prefs = preferences(context)
    _target_menu_items = [(m.uid, m.name, m.name) for m in prefs.menus] if prefs else []
    return _target_menu_items


PIE_BLOCK = '__PIE__'


def direction_lists(menu, direction):
    """Submenu lists reachable on the pie in a direction, as (item, path label), nested ones included."""
    lookup = item_index(menu)
    result = []
    for item, _ in direction_tree(menu, direction):
        if item.kind != 'FLYOUT':
            continue
        names, current, reachable = [item.name], item, True
        while True:
            parent = item_parent(menu, current, lookup)
            if parent is None:
                break
            if parent.kind != 'FLYOUT':
                reachable = False
                break
            names.insert(0, parent.name)
            current = parent
        if reachable:
            result.append((item, ' › '.join(names)))
    return result


def target_list_enum(self, context):
    global _target_list_items
    menu = find_menu(self.target_menu, context)
    direction = DIRECTION_NAMES.get(self.direction, '')
    _target_list_items = [(PIE_BLOCK, 'Pie block: ' + direction, 'Place the button directly in the pie block', 'MENU_PANEL', 0)]
    if menu:
        positions = {i.uid: n for n, i in enumerate(menu.items)}
        # Collection positions keep each list's value stable while the dialog is open.
        _target_list_items += [(item.uid, label, 'Add to the end of submenu list ' + item.name,
                                'RIGHTARROW_THIN', positions[item.uid] + 1)
                               for item, label in direction_lists(menu, self.direction)]
    return _target_list_items


def reset_target_list(self, context):
    # Lists belong to one menu and direction; a stale choice must not point elsewhere.
    self.target_list = PIE_BLOCK


class CPM_OT_add_from_button(Operator):
    bl_idname = 'cpm.add_from_button'
    bl_label = 'Add to Custom Pie Menu'
    bl_description = 'Copy this operator and its assigned arguments into an existing pie menu'
    operator_id: StringProperty(options={'SKIP_SAVE'})
    properties_json: StringProperty(default='{}', options={'SKIP_SAVE'})
    button_label: StringProperty(name='Label', options={'SKIP_SAVE'})
    capture_error: StringProperty(options={'SKIP_SAVE'})
    target_menu: EnumProperty(name='Pie menu', items=target_menu_enum, update=reset_target_list)
    direction: EnumProperty(name='Direction', items=DIRECTIONS, update=reset_target_list)
    target_list: EnumProperty(name='Place in', items=target_list_enum,
                              description='The pie block itself, or a submenu list created in this block')

    def invoke(self, context, event):
        if self.capture_error:
            self.report({'ERROR'}, self.capture_error)
            return {'CANCELLED'}
        if not target_menu_enum(self, context):
            self.report({'WARNING'}, 'Create a pie menu in the Custom Pie sidebar first')
            return {'CANCELLED'}
        menu = selected_menu(context)
        if menu:
            self.target_menu = menu.uid
            owner = list_owner(menu, selected_item(menu))
            if owner is not None and any(i.uid == owner.uid for i, _ in
                                         direction_lists(menu, root_item(menu, owner).direction)):
                # The list being edited in the sidebar is the most likely destination.
                self.direction = root_item(menu, owner).direction
                self.target_list = owner.uid
            else:
                self.direction = menu.edit_direction
        return context.window_manager.invoke_props_dialog(self, width=380)

    def draw(self, context):
        layout = self.layout
        layout.label(text=self.operator_id, icon='CONSOLE')
        layout.prop(self, 'target_menu')
        layout.prop(self, 'button_label')
        layout.prop(self, 'direction')
        row = layout.row()
        menu = find_menu(self.target_menu, context)
        row.enabled = bool(menu and direction_lists(menu, self.direction))
        row.prop(self, 'target_list')
        layout.label(text='Operator arguments will be copied.')

    def execute(self, context):
        menu = find_menu(self.target_menu, context)
        if not menu:
            self.report({'ERROR'}, 'Choose an existing pie menu')
            return {'CANCELLED'}
        try:
            identifier, _, _ = operator_info(self.operator_id)
            props = json.loads(self.properties_json)
            if not isinstance(props, dict):
                raise ValueError('Invalid captured operator arguments')
        except (ValueError, TypeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        parent_id, where = '', menu.name
        if self.target_list not in {'', PIE_BLOCK}:
            owner = next((i for i, _ in direction_lists(menu, self.direction) if i.uid == self.target_list), None)
            if owner is None:
                self.report({'ERROR'}, 'The chosen submenu list is no longer in this block')
                return {'CANCELLED'}
            parent_id, where = owner.uid, menu.name + ' › ' + owner.name
        add_button(menu, self.button_label or identifier, self.direction, identifier, props, parent_id=parent_id)
        menu.active_item = len(menu.items) - 1
        prefs = preferences(context)
        prefs.active_menu = next(i for i, m in enumerate(prefs.menus) if m.uid == menu.uid)
        menu.edit_direction = self.direction
        menu.folded = menu.folded - {self.direction}
        changed()
        self.report({'INFO'}, 'Added to ' + where + '. Save Configuration to keep it.')
        return {'FINISHED'}


def draw_button_context(self, context):
    operator = getattr(context, 'button_operator', None)
    if operator is None or not preferences(context):
        return
    self.layout.separator()
    op = self.layout.operator('cpm.add_from_button', text='Add to Custom Pie Menu…', icon='MENU_PANEL')
    try:
        op.operator_id, op.button_label, op.properties_json = capture_button_operator(operator)
    except (ValueError, TypeError, AttributeError) as exc:
        op.capture_error = str(exc)


def write_configuration(path, prefs, stamp=''):
    data = {'format': 'custom_pie_menu', 'version': DOCUMENT_VERSION,
            'menus': [serialize_menu(menu) for menu in prefs.menus]}
    if stamp:
        data['stamp'] = stamp
    temporary = path.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


# Several Blender processes share one userpref.blend and one configuration.json, but each
# keeps its own copy of the menus in memory. Every Save Configuration writes a new stamp
# (time first, so stamps sort by age) into both files. A process that sees a stamp on disk
# it did not load knows another process saved since; a userpref.blend whose stamp is older
# than the file's was overwritten by a process that never saved its menus (for example by
# Blender's auto-save of preferences on quit) and is restored from the file.
CONFIG_NAME = 'configuration.json'
_seen_stamp = ''
_disk_cache = (None, None)
_notice = ''
_ignored_stamp = ''
_adopted = False


def new_stamp():
    return datetime.now().strftime('%Y%m%dT%H%M%S.%f') + '-' + uuid.uuid4().hex[:8]


def configuration_path():
    return assets.data_directory() / CONFIG_NAME


def read_configuration():
    """(stamp, menus) of the saved configuration, looking in the pre-1.4 folder too; None if absent."""
    for path in (configuration_path(), assets.legacy_directory() / CONFIG_NAME):
        try:
            if path.is_file():
                data = json.loads(path.read_text(encoding='utf-8-sig'))
                stamp = data.get('stamp', '') if isinstance(data, dict) else ''
                return (stamp if isinstance(stamp, str) else ''), validate_document(data)
        except (OSError, ValueError, TypeError):
            traceback.print_exc()
            return None
    return None


def disk_stamp():
    """Stamp of configuration.json, re-read only when the file changes."""
    global _disk_cache
    try:
        path = configuration_path()
        mtime = path.stat().st_mtime_ns if path.is_file() else None
    except OSError:
        return ''
    if mtime != _disk_cache[0]:
        stamp = ''
        if mtime is not None:
            try:
                data = json.loads(path.read_text(encoding='utf-8-sig'))
                stamp = data.get('stamp', '') if isinstance(data, dict) else ''
            except (OSError, ValueError):
                pass
        _disk_cache = (mtime, stamp if isinstance(stamp, str) else '')
    return _disk_cache[1]


def saved_elsewhere():
    """Whether another Blender saved menus after this one loaded or saved them."""
    stamp = disk_stamp()
    return bool(stamp) and stamp != _seen_stamp


def save_configuration(prefs):
    global _seen_stamp, _unsaved
    stamp = new_stamp()
    prefs.config_stamp = stamp
    write_configuration(configuration_path(), prefs, stamp)
    _seen_stamp = stamp
    _unsaved = False


def replace_menus(prefs, menus, stamp):
    """Make the saved menus the current ones, keeping their IDs and shortcuts."""
    global _seen_stamp
    backup(prefs, 'reload')
    global _suspend_updates
    _suspend_updates = True
    try:
        prefs.menus.clear()
    finally:
        _suspend_updates = False
    append_menus(prefs, menus, disable_shortcuts=False, keep_ids=True)
    prefs.active_menu = 0
    prefs.config_stamp = stamp
    _seen_stamp = stamp
    global _unsaved
    _unsaved = False


def sync_on_startup(prefs):
    global _seen_stamp, _notice
    saved = read_configuration()
    if saved is None:
        return
    stamp, menus = saved
    _seen_stamp = stamp
    if not menus:
        return
    if not prefs.menus and not prefs.initialized:
        # Reset preferences, or the first start as an extension: the menus live on in the file.
        replace_menus(prefs, menus, stamp)
        prefs.initialized = True
        _notice = 'Menus restored from saved file'
    elif stamp and prefs.config_stamp < stamp:
        replace_menus(prefs, menus, stamp)
        # Another Blender quit with older menus after the last Save Configuration.
        _notice = 'Newer saved menus restored'
    else:
        return
    if _adopted:
        _notice = 'Menus taken over, old copy disabled'


CLASSES = (CPM_Item, CPM_Sector, CPM_Menu, CPM_Preferences, CPM_OT_open, CPM_OT_choose,
           CPM_OT_run_script, CPM_OT_menu_edit, CPM_OT_item_edit, CPM_OT_select_item,
           CPM_OT_fold_direction, CPM_OT_set_parent, CPM_OT_pick_up, CPM_OT_place, CPM_OT_direction,
           CPM_OT_search_operator, CPM_OT_search_icon, CPM_OT_submenu,
           CPM_OT_record_key, CPM_OT_edit_script, CPM_OT_apply_script,
           CPM_OT_edit_arguments, CPM_OT_validate, CPM_OT_save, CPM_OT_load_saved, CPM_OT_dismiss, CPM_OT_export, CPM_OT_import,
           CPM_OT_demo, CPM_OT_import_icon, CPM_OT_clear_icon, CPM_OT_reset_sector,
           CPM_OT_add_from_button, CPM_OT_fold_sections,
           CPM_UL_menus, CPM_PT_editor, *SECTION_PANELS, CPM_PT_text)


def backup(prefs, label):
    if prefs.menus:
        try:
            stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
            write_configuration(assets.data_directory() / ('before-' + label + '-' + stamp + '.json'), prefs)
        except OSError:
            traceback.print_exc()


def initialize():
    prefs = preferences()
    if prefs:
        if prefs.schema_version < 2:
            backup(prefs, '1.1')
            for menu in prefs.menus:
                ensure_sectors(menu)
        if prefs.schema_version < 3:
            # Inferred palettes reproduce the earlier look, so the backup restores it exactly.
            for menu in prefs.menus:
                menu.palette = infer_palette(menu)
                repair_tree(menu)
            if prefs.schema_version == 2:
                backup(prefs, '1.2')
            prefs.schema_version = 3
        if prefs.schema_version < SCHEMA_VERSION:
            # 1.4 removed the 'Blender native' appearance; such menus keep theme colors.
            native = [menu for menu in prefs.menus if menu.renderer == 'NATIVE']
            if native:
                backup(prefs, '1.3')
            for menu in native:
                menu.palette, menu.renderer = 'THEME', 'CUSTOM'
            prefs.schema_version = SCHEMA_VERSION
        sync_on_startup(prefs)
        if not prefs.initialized:
            if not prefs.menus:
                create_demo(prefs)
            prefs.initialized = True
        rebuild_keymaps()
        # Loading and upgrading are not edits of the user's.
        global _unsaved
        _unsaved = False
    return None


LEGACY_MODULE = 'custom_pie_menu'


def other_copies():
    """Other enabled installations of this add-on: the legacy add-on (scripts/addons, before 1.4)
    or the extension installed from another repository (a ZIP and the GitHub repository)."""
    return [name for name in bpy.context.preferences.addons.keys()
            if name != ADDON_ID and (name == LEGACY_MODULE or name.endswith('.' + LEGACY_MODULE))]


def serialize_any_version(menu):
    """Export data of a menu from any earlier version (fields added later are absent)."""
    data = {f: getattr(menu, f) for f in MENU_FIELDS + ('renderer',) if hasattr(menu, f)}
    data['items'] = [{f: getattr(i, f) for f in ITEM_FIELDS if hasattr(i, f)} for i in menu.items]
    if hasattr(menu, 'sectors'):
        data['sectors'] = [{f: list(getattr(s, f)) if f in {'color', 'text_color'} else getattr(s, f)
                            for f in SECTOR_FIELDS if hasattr(s, f)} for s in menu.sectors]
    return data


def adopt_other_copies():
    """Take over from another installation of this add-on (see other_copies).

    Copies define the same operators, so only one can run. The copy being enabled reads the
    other's menus into its own configuration.json (restored by initialize) and disables it.
    """
    import addon_utils
    global _adopted
    for name in other_copies():
        entry = bpy.context.preferences.addons.get(name)
        old = entry.preferences if entry else None
        if old is None:
            # Listed as enabled but not loaded yet (Blender still starting, or installing from
            # the command line): load it so its stored preferences, holding the menus, can be read.
            try:
                addon_utils.enable(name, default_set=False)
                entry = bpy.context.preferences.addons.get(name)
                old = entry.preferences if entry else None
            except Exception:
                traceback.print_exc()
        try:
            menus = [serialize_any_version(m) for m in old.menus] if old is not None and hasattr(old, 'menus') else []
            if menus:
                validate_document({'format': 'custom_pie_menu', 'version': DOCUMENT_VERSION, 'menus': menus})
                path = configuration_path()
                if path.exists():
                    path.replace(path.with_name('before-takeover-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.json'))
                data = {'format': 'custom_pie_menu', 'version': DOCUMENT_VERSION, 'menus': menus, 'stamp': new_stamp()}
                path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        except Exception as exc:
            traceback.print_exc()
            raise RuntimeError('Custom Pie Menu: could not copy the menus of the other installation ' + name + ' (' +
                               str(exc)[:200] + '). Press Save Configuration there, disable it in Preferences > '
                               'Add-ons, then enable this one.') from None
        addon_utils.disable(name, default_set=True)
        _adopted = _adopted or bool(menus)
        print('Custom Pie Menu: took over ' + str(len(menus)) + ' menus from ' + name + ' and disabled it')


def register():
    adopt_other_copies()
    try:
        for cls in CLASSES:
            bpy.utils.register_class(cls)
        styled.register()
    except Exception:
        # Leave nothing half-registered: Blender would fail again on disable or reinstall.
        unregister()
        raise
    bpy.types.UI_MT_button_context_menu.append(draw_button_context)
    # AddonPreferences is available after Blender finishes enabling the module.
    # persistent: Blender started with a .blend argument (a second instance opened
    # from Explorer) loads that file before the timer fires, and loading a file
    # drops non-persistent timers, which left that instance without shortcuts.
    bpy.app.timers.register(initialize, first_interval=0.1, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(initialize):
        bpy.app.timers.unregister(initialize)
    clear_keymaps()
    drop_scratch()
    try:
        bpy.types.UI_MT_button_context_menu.remove(draw_button_context)
    except (ValueError, AttributeError):
        pass
    styled.unregister()
    assets.clear()
    for cls in reversed(CLASSES):
        if getattr(cls, 'is_registered', False):
            bpy.utils.unregister_class(cls)


if __name__ == '__main__':
    register()
