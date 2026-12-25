# Removes Freefall. Asks separately about the model and your settings.
param(
    [string]$Target = (Split-Path $PSScriptRoot -Parent),
    [switch]$Moved
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')
Add-Type -AssemblyName System.Windows.Forms

if (-not (Test-Path (Join-Path $Target 'app\src\freefall\main.py'))) { exit 1 }  # not a Freefall folder: leave it alone

if (-not $Moved) {
    if ([System.Windows.Forms.MessageBox]::Show('Remove Freefall from this PC?', 'Freefall', 'OKCancel', 'Question') -ne 'OK') { exit 0 }
    # A script cannot delete the folder it runs from, so carry on from a copy.
    $copy = Join-Path $env:TEMP ('freefall-remove-' + [guid]::NewGuid().ToString('N'))
    New-Item $copy -ItemType Directory | Out-Null
    Copy-Item (Join-Path $PSScriptRoot '*.ps1') $copy
    Start-Process powershell -WindowStyle Hidden -WorkingDirectory $env:TEMP -ArgumentList `
        "-NoProfile -ExecutionPolicy Bypass -File `"$copy\uninstall.ps1`" -Target `"$Target`" -Moved"
    exit 0
}

Stop-Freefall $Target
Get-ShortcutPaths | Where-Object { Test-Path $_ } | Remove-Item -Force
Remove-ItemProperty $RunKey -Name Freefall -ErrorAction SilentlyContinue
Remove-Item $UninstallKey -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item $Target -Recurse -Force -ErrorAction SilentlyContinue

$data = Join-Path $env:USERPROFILE '.freefall'
if (Test-Path $data) {
    $answer = [System.Windows.Forms.MessageBox]::Show(
        'Also delete the downloaded model and your Freefall settings? Keep them if you might install it again.',
        'Freefall', 'YesNo', 'Question', 'Button2')
    if ($answer -eq 'Yes') { Remove-Item $data -Recurse -Force -ErrorAction SilentlyContinue }
}
$text = if (Test-Path $Target) { "Freefall is removed. A few files were in use and are left in:`n$Target" } else { 'Freefall is removed.' }
[void][System.Windows.Forms.MessageBox]::Show($text, 'Freefall')
