# Run the background test suite against one Blender build with fresh, isolated profiles.
# Usage: powershell -File tests\run_all.ps1 -Blender "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"
param([string]$Blender = "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe")
$root = Split-Path -Parent $PSScriptRoot
$failed = 0
foreach ($test in 'blender_integration', 'blender_visual_update', 'blender_hold_and_fold', 'blender_flyout', 'blender_safety_sync', 'blender_ui_comfort') {
    $profile = Join-Path $root "tests\run_profiles\$test"
    if (Test-Path $profile) { Remove-Item -Recurse -Force $profile }
    New-Item -ItemType Directory -Force $profile | Out-Null
    $env:BLENDER_USER_CONFIG = $profile
    $output = & $Blender --background --factory-startup --python-exit-code 1 --python (Join-Path $PSScriptRoot "$test.py") 2>&1
    if ($LASTEXITCODE -ne 0) {
        $failed++
        Write-Host "FAILED: $test" -ForegroundColor Red
        $output | Select-Object -Last 30 | ForEach-Object { Write-Host $_ }
    } else {
        $output | Where-Object { "$_" -match '^(PASS|ALL )' } | ForEach-Object { Write-Host $_ }
    }
}
Remove-Item Env:\BLENDER_USER_CONFIG
if ($failed) { exit 1 }
