<#
.SYNOPSIS
    Install or update the Custom Pie Menu extension for Blender 4.2+ (Windows).

.DESCRIPTION
    Default: adds the add-on's GitHub repository to Blender's extension repositories and
    installs the extension from it, so later updates show up in Blender
    (Preferences > Get Extensions) and can also be applied by running this script again.

    -Zip installs a downloaded CustomPieMenu-x.y.z.zip instead, without network access.

    Close Blender first: a running Blender keeps its own copy of the preferences and would
    overwrite the installation when it quits.

.EXAMPLE
    irm https://raw.githubusercontent.com/Jurassik94/custom-pie-menu/main/install.ps1 | iex

.EXAMPLE
    .\install.ps1 -Blender "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"

.EXAMPLE
    .\install.ps1 -Zip "$HOME\Downloads\CustomPieMenu-1.5.0.zip"
#>
[CmdletBinding()]
param(
    # blender.exe to install into. Default: $env:BLENDER, the newest Blender 4.2+ in
    # "C:\Program Files\Blender Foundation", or blender on PATH.
    [string]$Blender = $env:BLENDER,
    # Install this ZIP into the "User Default" repository instead of using the GitHub repository.
    [string]$Zip,
    # Install even if Blender is running.
    [switch]$Force,
    # Extensions repository (index.json). Override only for testing.
    [string]$RepoUrl = 'https://github.com/Jurassik94/custom-pie-menu/releases/latest/download/index.json'
)

$ErrorActionPreference = 'Stop'
$RepoId = 'custom_pie_menu_github'
$PackageId = 'custom_pie_menu'

function Find-Blender {
    if ($Blender) {
        if (-not (Test-Path $Blender)) { throw "Blender not found: $Blender" }
        return (Resolve-Path $Blender).Path
    }
    $root = Join-Path $env:ProgramFiles 'Blender Foundation'
    $found = Get-ChildItem $root -Directory -ErrorAction SilentlyContinue | ForEach-Object {
        $exe = Join-Path $_.FullName 'blender.exe'
        if ((Test-Path $exe) -and $_.Name -match '(\d+)\.(\d+)') {
            [pscustomobject]@{ Exe = $exe; Version = [version]"$($Matches[1]).$($Matches[2])" }
        }
    } | Where-Object { $_.Version -ge [version]'4.2' } | Sort-Object Version -Descending | Select-Object -First 1
    if ($found) { return $found.Exe }
    $command = Get-Command blender -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    throw 'Blender 4.2 or newer was not found. Pass -Blender "C:\path\to\blender.exe".'
}

function Invoke-Blender([string]$Exe, [string[]]$Arguments) {
    # Never pass --factory-startup: Blender would save factory preferences over the user's.
    # Blender writes progress and harmless warnings to stderr; keep them as text.
    # Returns the exit code and the output: no script-scope variables, so the installer also
    # works when run as a script block (& ([scriptblock]::Create((irm ...))) -Force).
    $ErrorActionPreference = 'Continue'
    $output = & $Exe @Arguments 2>&1 | ForEach-Object { "$_" }
    [pscustomobject]@{ Code = $LASTEXITCODE; Text = ($output -join "`n") }
}

$exe = Find-Blender
Write-Host "Blender: $exe"

$running = Get-Process blender -ErrorAction SilentlyContinue
if ($running -and -not $Force) {
    throw 'Blender is running. Close every Blender window (it would overwrite the installation when it quits), then run this again, or pass -Force.'
}

if ($Zip) {
    if (-not (Test-Path $Zip)) { throw "ZIP not found: $Zip" }
    $run = Invoke-Blender $exe @('--command', 'extension', 'install-file', '-r', 'user_default', '-e', (Resolve-Path $Zip).Path)
    if ($run.Code -ne 0 -or $run.Text -notmatch 'Installed') { Write-Host $run.Text; throw 'Installation failed.' }
    Write-Host 'Custom Pie Menu installed from the ZIP and enabled.' -ForegroundColor Green
} else {
    $run = Invoke-Blender $exe @('--command', 'extension', 'repo-list')
    # The repository may also have been added by hand under another name: look for its URL.
    if ($run.Text -notmatch ('url: "' + [regex]::Escape($RepoUrl) + '"')) {
        $run = Invoke-Blender $exe @('--command', 'extension', 'repo-add', $RepoId, '--name', 'Custom Pie Menu (GitHub)', '--url', $RepoUrl)
        if ($run.Code -ne 0) { Write-Host $run.Text; throw 'Could not add the Custom Pie Menu repository to Blender.' }
        Write-Host 'Added the Custom Pie Menu repository to Blender.'
    }
    # Installed from this repository? (A copy installed from a ZIP lives in another repository.)
    $run = Invoke-Blender $exe @('--command', 'extension', 'list')
    $installed = $false
    $current = ''
    foreach ($line in $run.Text -split "`r?`n") {
        if ($line -match '^Repository: .*\(id=([^)]+)\)') { $current = $Matches[1] }
        elseif ($line -match "^\s+$PackageId \[installed" -and $current -like "$RepoId*") { $installed = $true }
    }
    # --online-mode allows network access for this command only; the user's setting is unchanged.
    if ($installed) {
        $run = Invoke-Blender $exe @('--online-mode', '--command', 'extension', 'update', '-s')
        if ($run.Code -ne 0) { Write-Host $run.Text; throw 'Update failed.' }
        Write-Host 'Custom Pie Menu is up to date.' -ForegroundColor Green
    } else {
        $run = Invoke-Blender $exe @('--online-mode', '--command', 'extension', 'install', $PackageId, '-s', '-e')
        if ($run.Code -ne 0 -or $run.Text -notmatch 'Installed') { Write-Host $run.Text; throw 'Installation failed.' }
        Write-Host 'Custom Pie Menu installed and enabled. Start Blender and hold Ctrl+Shift+Q in the 3D Viewport.' -ForegroundColor Green
    }
}
