# Record the README animations (docs/*.gif) in disposable profiles; nothing is saved to your own.
# Needs Pillow for tests/make_gifs.py (for example: python -m pip install --target <folder> pillow,
# then set PYTHONPATH to that folder).
#   powershell -File tests\record_gifs.ps1
#   powershell -File tests\record_gifs.ps1 -MyPies   # also docs/user_pies.gif from a copy of your profile
param(
    [string]$Blender = "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe",
    [switch]$MyPies
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$record = Join-Path $root 'tests\output\record'
New-Item -ItemType Directory -Force $record | Out-Null
$scene = Join-Path $record 'scene.blend'
$recorder = Join-Path $PSScriptRoot 'gui_record.py'

function Invoke-Scene([string]$Name, [hashtable]$Environment) {
    foreach ($key in $Environment.Keys) { Set-Item "Env:\$key" $Environment[$key] }
    $env:CPM_SCENE = $Name
    $ErrorActionPreference = 'Continue'
    $output = & $Blender --enable-event-simulate --window-geometry 0 0 1440 900 $scene --python $recorder 2>&1 | ForEach-Object { "$_" }
    foreach ($key in $Environment.Keys + 'CPM_SCENE') { Remove-Item "Env:\$key" -ErrorAction SilentlyContinue }
    if (-not ($output -match '^RECORDED') -or ($output -match 'gui_record.py')) {
        $output | Select-Object -Last 25 | ForEach-Object { Write-Host $_ }
        throw "recording $Name failed"
    }
}

function New-Profile([string]$Name) {
    $profile = Join-Path $root "tests\run_profiles\record_$Name"
    if (Test-Path $profile) { Remove-Item -Recurse -Force $profile }
    New-Item -ItemType Directory -Force $profile | Out-Null
    $env:BLENDER_USER_CONFIG = $profile
    $ErrorActionPreference = 'Continue'
    & $Blender --background --factory-startup --python-expr @"
import bpy
bpy.context.preferences.view.show_splash = False
bpy.ops.wm.save_userpref()
bpy.ops.wm.save_as_mainfile(filepath=r'$scene')
"@ 2>&1 | Out-Null
    Remove-Item Env:\BLENDER_USER_CONFIG
    return $profile
}

$crops = @{
    add_command        = @('--crop', 0, 0, 1184, 880)
    add_command_editor = @('--crop', 0, 0, 1440, 880, '--width', 1080)
    script_button      = @('--crop', 0, 0, 1184, 880)
    user_pies          = @('--crop', 0, 0, 1184, 880)
}
$scenes = @('add_command', 'add_command_editor', 'script_button')
foreach ($name in $scenes) {
    $profile = New-Profile $name
    Invoke-Scene $name @{ BLENDER_USER_CONFIG = $profile }
}
if ($MyPies) {
    # A copy of your own Blender profile with this working copy of the add-on in place of the
    # installed one: your pies, theme and add-ons, without touching the originals.
    $source = Join-Path $env:APPDATA 'Blender Foundation\Blender\5.2'
    $copy = Join-Path $root 'tests\run_profiles\user_copy'
    if (Test-Path $copy) { Remove-Item -Recurse -Force $copy }
    New-Item -ItemType Directory -Force $copy | Out-Null
    foreach ($part in 'config', 'scripts', 'extensions') { Copy-Item -Recurse (Join-Path $source $part) $copy }
    $installed = Get-ChildItem (Join-Path $copy 'extensions') -Directory |
        ForEach-Object { Join-Path $_.FullName 'custom_pie_menu' } | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $installed) { throw 'Custom Pie Menu is not installed as an extension in your Blender 5.2 profile' }
    Remove-Item -Recurse -Force (Join-Path $installed '__pycache__') -ErrorAction SilentlyContinue
    Copy-Item -Recurse -Force (Join-Path $root 'custom_pie_menu\*') $installed
    Invoke-Scene 'user_pies' @{ BLENDER_USER_RESOURCES = (Resolve-Path $copy).Path; CPM_DEV = '0' }
    $scenes += 'user_pies'
}
foreach ($name in $scenes) {
    $extra = $crops[$name]
    & python (Join-Path $PSScriptRoot 'make_gifs.py') $name "docs\$name.gif" @extra
    if ($LASTEXITCODE -ne 0) { throw "GIF $name failed" }
}
