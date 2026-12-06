"""Check saved 1.1 data after a complete process restart."""
from pathlib import Path
import bpy

root = Path(__file__).resolve().parents[1]
config = Path(bpy.utils.user_resource('CONFIG')).resolve()
assert config.is_relative_to(root / 'tests' / 'upgrade_profiles')
import custom_pie_menu as cpm
cpm.initialize()
prefs = cpm.preferences()
assert prefs.menus[0].name == 'Мои сохранённые команды'
assert cpm.sector_settings(prefs.menus[0], 'W').distance == 234
assert prefs.menus[0].items[0].custom_icon
assert cpm.assets.icon_path(prefs.menus[0].items[0].custom_icon).exists()
assert prefs.menus[-1].uid == 'test-custom-persistent-menu-id'
print('PASS: updated menus, old IDs, new visuals and embedded icon survive a full restart')
