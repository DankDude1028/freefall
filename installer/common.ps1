# Shared by install.ps1 and uninstall.ps1.
$RunKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$UninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Freefall'

function Get-ShortcutPaths {
    @(
        (Join-Path ([Environment]::GetFolderPath('Programs')) 'Freefall.lnk'),
        (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Freefall.lnk')
    )
}

function Stop-Freefall([string]$Target) {
    # Ask the running copy to close, so its files can be replaced.
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $client.Connect('127.0.0.1', 47831)
        $bytes = [Text.Encoding]::ASCII.GetBytes("QUIT`n")
        $client.GetStream().Write($bytes, 0, $bytes.Length)
        $client.Close()
    } catch { return }
    $python = Join-Path $Target 'app\.venv'
    for ($i = 0; $i -lt 40; $i++) {
        $left = Get-Process -Name pythonw, python -ErrorAction SilentlyContinue |
            Where-Object { $_.Path -and $_.Path.StartsWith($python, [StringComparison]::OrdinalIgnoreCase) }
        if (-not $left) { return }
        Start-Sleep -Milliseconds 250
    }
}
