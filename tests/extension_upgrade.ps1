# Upgrade from the legacy 1.3.2 add-on to the 1.4+ extension, installed from the command line,
# in a disposable profile: menus that exist only in the old preferences must survive.
# Usage: powershell -File tests\extension_upgrade.ps1 -Blender "...\blender.exe"
param([string]$Blender = "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe")
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$legacyZip = Join-Path $root 'CustomPieMenu-1.3.2.zip'
if (-not (Test-Path $legacyZip)) { Write-Host 'SKIP: CustomPieMenu-1.3.2.zip is not in the working folder'; exit 0 }
$profile = Join-Path $root 'tests\run_profiles\extension_upgrade'
if (Test-Path $profile) { Remove-Item -Recurse -Force $profile }
New-Item -ItemType Directory -Force (Join-Path $profile 'scripts\addons') | Out-Null
Expand-Archive $legacyZip (Join-Path $profile 'scripts\addons')
& python (Join-Path $PSScriptRoot 'build_release.py') (Join-Path $profile 'dist') | Out-Null
$zip = Get-ChildItem (Join-Path $profile 'dist\CustomPieMenu-*.zip') | Select-Object -First 1
$env:BLENDER_USER_RESOURCES = $profile
$ErrorActionPreference = 'Continue'
try {
    & $Blender --background --factory-startup --python-expr @'
import bpy, addon_utils
addon_utils.enable('custom_pie_menu', default_set=True)
import custom_pie_menu as cpm
cpm.initialize()
p = cpm.preferences()
m = p.menus.add(); m.uid = cpm.new_id(); m.name = 'Only In Old Prefs'; cpm.ensure_sectors(m)
m.hotkey_enabled, m.key, m.ctrl, m.shift, m.alt, m.renderer = True, 'E', False, False, True, 'NATIVE'
cpm.add_button(m, 'Smooth', 'N', 'object.shade_smooth')
bpy.ops.wm.save_userpref()
'@ 2>&1 | Out-Null
    # As the installers do: no --factory-startup, the user's preferences are updated.
    $out = & $Blender --command extension install-file -r user_default -e $zip.FullName 2>&1 | ForEach-Object { "$_" }
    if (-not ($out -match 'took over 3 menus')) { $out | Select-Object -Last 20; throw 'old menus were not taken over' }
    $check = & $Blender --background --python-expr @'
import bpy, importlib
names = list(bpy.context.preferences.addons.keys())
assert 'custom_pie_menu' not in names, 'the legacy add-on must be disabled'
ext = importlib.import_module('bl_ext.user_default.custom_pie_menu')
ext.initialize()
menus = {m.name: m for m in ext.preferences().menus}
assert set(menus) == {'Modeling', 'Add Primitives', 'Only In Old Prefs'}, menus
old = menus['Only In Old Prefs']
assert (old.key, old.alt, old.hotkey_enabled, old.palette) == ('E', True, True, 'THEME')
assert old.items[0].operator_id == 'object.shade_smooth'
keys = sorted(k.type for km in bpy.context.window_manager.keyconfigs.addon.keymaps for k in km.keymap_items
              if k.idname == 'cpm.open_menu') if bpy.context.window_manager.keyconfigs.addon else []
print('UPGRADE OK', keys)
'@ 2>&1 | ForEach-Object { "$_" }
    if (-not ($check -match 'UPGRADE OK')) { $check | Select-Object -Last 20; throw 'upgraded menus are wrong' }
    Write-Host "ALL EXTENSION UPGRADE CHECKS PASSED: $Blender"
} finally {
    Remove-Item Env:\BLENDER_USER_RESOURCES
}
