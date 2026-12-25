# Installs Freefall for the person signed in. No administrator rights and nothing to install first.
# The model itself is fetched afterwards by Freefall, which shows its size and asks.
param(
    [string]$Target = (Join-Path $env:LOCALAPPDATA 'Programs\Freefall'),
    [switch]$FilesOnly,   # no shortcuts, no entry in Installed apps, no launch
    [switch]$NoWindow
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
. (Join-Path $PSScriptRoot 'common.ps1')
Add-Type -AssemblyName System.Windows.Forms, System.Drawing, System.Net.Http
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$UvUrl = 'https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip'
$UvHash = '4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f'
$Source = Join-Path (Split-Path $PSScriptRoot -Parent) 'app'
$App = Join-Path $Target 'app'
$Log = Join-Path $Target 'install.log'
$script:Child = $null
$script:Cancelled = $false
$script:Form = $null

function Show-Window {
    # Draw at the display's real size, so text is sharp when Windows is scaled up.
    Add-Type -Namespace Freefall -Name Dpi -MemberDefinition '[DllImport("user32.dll")] public static extern bool SetProcessDPIAware();'
    [void][Freefall.Dpi]::SetProcessDPIAware()
    $g = [System.Drawing.Graphics]::FromHwnd([IntPtr]::Zero)
    $k = $g.DpiX / 96
    $g.Dispose()
    [System.Windows.Forms.Application]::EnableVisualStyles()
    $f = New-Object System.Windows.Forms.Form
    $f.Text = 'Freefall'
    $f.ClientSize = New-Object System.Drawing.Size([int](420 * $k), [int](132 * $k))
    $f.FormBorderStyle = 'FixedDialog'
    $f.MaximizeBox = $false
    $f.StartPosition = 'CenterScreen'
    $f.BackColor = [System.Drawing.Color]::White
    $f.Font = New-Object System.Drawing.Font('Segoe UI', 10)
    $icon = Join-Path $Source 'assets\freefall.ico'
    if (Test-Path $icon) { $f.Icon = New-Object System.Drawing.Icon($icon) }
    $title = New-Object System.Windows.Forms.Label
    $title.Text = 'Installing Freefall'
    $title.Font = New-Object System.Drawing.Font('Segoe UI', 14)
    $title.SetBounds([int](24 * $k), [int](20 * $k), [int](372 * $k), [int](30 * $k))
    $script:Status = New-Object System.Windows.Forms.Label
    $script:Status.ForeColor = [System.Drawing.Color]::FromArgb(81, 84, 89)
    $script:Status.SetBounds([int](26 * $k), [int](54 * $k), [int](370 * $k), [int](22 * $k))
    $bar = New-Object System.Windows.Forms.ProgressBar
    $bar.Style = 'Marquee'
    $bar.MarqueeAnimationSpeed = 25
    $bar.SetBounds([int](26 * $k), [int](88 * $k), [int](368 * $k), [int](8 * $k))
    $f.Controls.AddRange(@($title, $script:Status, $bar))
    $f.Add_FormClosing({ $script:Cancelled = $true })
    $f.Show()
    $script:Form = $f
}

function Set-Status([string]$Text) {
    Add-Content -Path $Log -Value ("{0:HH:mm:ss} {1}" -f (Get-Date), $Text) -Encoding utf8
    if ($script:Form) { $script:Status.Text = $Text }
    Step-Window
}

function Step-Window {
    if ($script:Form) { [System.Windows.Forms.Application]::DoEvents() }
    if ($script:Cancelled) {
        if ($script:Child -and -not $script:Child.HasExited) { $script:Child.Kill() }
        exit 1
    }
}

function Invoke-Quietly([string]$Exe, [string]$Arguments, [string]$Folder) {
    # Output goes to files, because a full pipe nobody reads would stop the program.
    $out = Join-Path $Target 'step.out'
    $err = Join-Path $Target 'step.err'
    $script:Child = Start-Process -FilePath $Exe -ArgumentList $Arguments -WorkingDirectory $Folder -PassThru `
        -WindowStyle Hidden -RedirectStandardOutput $out -RedirectStandardError $err
    $null = $script:Child.Handle   # without this, ExitCode stays empty
    while (-not $script:Child.WaitForExit(50)) { Step-Window }
    Get-Content $out, $err -ErrorAction SilentlyContinue | Add-Content -Path $Log -Encoding utf8
    Remove-Item $out, $err -ErrorAction SilentlyContinue
    return $script:Child.ExitCode
}

function Get-Uv {
    $uv = Join-Path $Target 'uv\uv.exe'
    if (Test-Path $uv) { return $uv }
    $client = New-Object System.Net.Http.HttpClient
    $client.DefaultRequestHeaders.UserAgent.ParseAdd('Freefall')
    $task = $client.GetByteArrayAsync($UvUrl)
    while (-not $task.IsCompleted) { Start-Sleep -Milliseconds 50; Step-Window }
    if ($task.IsFaulted) { throw 'offline' }
    $zip = Join-Path $Target 'uv.zip'
    [IO.File]::WriteAllBytes($zip, $task.Result)
    if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $UvHash) {
        Remove-Item $zip
        throw 'A download arrived damaged.'
    }
    Expand-Archive $zip (Join-Path $Target 'uv') -Force
    Remove-Item $zip
    return $uv
}

function New-Shortcuts([string]$Python) {
    $shell = New-Object -ComObject WScript.Shell
    foreach ($path in Get-ShortcutPaths) {
        $s = $shell.CreateShortcut($path)
        $s.TargetPath = $Python
        $s.Arguments = '-m freefall.main'
        $s.WorkingDirectory = $App
        $s.IconLocation = Join-Path $App 'assets\freefall.ico'
        $s.Description = 'Say it or type it, and it happens on your PC'
        $s.Save()
    }
}

function Register-Uninstall {
    New-Item $UninstallKey -Force | Out-Null
    $script = Join-Path $Target 'installer\uninstall.ps1'
    $values = @{
        DisplayName = 'Freefall'
        DisplayVersion = '0.1.0'
        DisplayIcon = Join-Path $App 'assets\freefall.ico'
        InstallLocation = $Target
        UninstallString = "powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""
    }
    foreach ($k in $values.Keys) { Set-ItemProperty $UninstallKey -Name $k -Value $values[$k] }
    foreach ($k in 'NoModify', 'NoRepair') { Set-ItemProperty $UninstallKey -Name $k -Value 1 -Type DWord }
}

try {
    if (-not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -eq 'ARM64') {
        throw 'Freefall needs a 64-bit Intel or AMD PC.'
    }
    New-Item $Target -ItemType Directory -Force | Out-Null
    Set-Content $Log '' -Encoding utf8
    if (-not $NoWindow) { Show-Window }

    Set-Status 'Copying files'
    if (-not $FilesOnly) { Stop-Freefall $Target }
    New-Item $App -ItemType Directory -Force | Out-Null
    foreach ($old in 'src', 'assets') { Remove-Item (Join-Path $App $old) -Recurse -Force -ErrorAction SilentlyContinue }
    Copy-Item (Join-Path $Source '*') $App -Recurse -Force
    New-Item (Join-Path $Target 'installer') -ItemType Directory -Force | Out-Null
    Copy-Item (Join-Path $PSScriptRoot '*.ps1') (Join-Path $Target 'installer') -Force

    Set-Status 'Getting what Freefall is built on. This takes a minute or two'
    $uv = Get-Uv
    # Its own copy of Python, inside its own folder. Nothing else on the PC changes.
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $Target 'python'
    $env:UV_PYTHON_PREFERENCE = 'only-managed'
    $env:UV_PYTHON_INSTALL_BIN = '0'
    $env:UV_PYTHON_INSTALL_REGISTRY = '0'
    if (-not $env:UV_CACHE_DIR) { $env:UV_CACHE_DIR = Join-Path $Target 'cache' }
    $env:VIRTUAL_ENV = $null
    $code = Invoke-Quietly $uv 'sync --frozen --no-dev --python 3.12' $App
    if ($code -ne 0) { throw 'offline' }

    Set-Status 'Checking that it runs'
    $python = Join-Path $App '.venv\Scripts\pythonw.exe'
    $console = Join-Path $App '.venv\Scripts\python.exe'
    $code = Invoke-Quietly $console '-m freefall.main --help' $App
    if ($code -ne 0) { throw 'Freefall was copied but does not start on this PC.' }
    Remove-Item (Join-Path $Target 'cache') -Recurse -Force -ErrorAction SilentlyContinue

    if (-not $FilesOnly) {
        New-Shortcuts $python
        Register-Uninstall
        Set-Status 'Opening Freefall'
        Start-Process $python -ArgumentList '-m freefall.main' -WorkingDirectory $App
        # Stay until Freefall is up, so there is never a moment with nothing on screen.
        for ($i = 0; $i -lt 150; $i++) {
            Step-Window
            $probe = New-Object System.Net.Sockets.TcpClient
            try { $probe.Connect('127.0.0.1', 47831); break } catch { Start-Sleep -Milliseconds 100 } finally { $probe.Close() }
        }
    }
    Set-Status 'Installed'
    if ($script:Form) { $script:Form.Hide() }
    exit 0
} catch {
    $why = $_.Exception.Message
    try { Add-Content $Log ("Failed: " + ($_ | Out-String)) -Encoding utf8 } catch { }
    if ($why -eq 'offline') { $why = 'A download did not finish. Check your internet connection and that security software is not blocking it.' }
    if ($NoWindow) { Write-Output "Failed: $why" }
    else {
        [void][System.Windows.Forms.MessageBox]::Show(
            "$why`n`nOpen Install Freefall again to carry on. Details are in:`n$Log", 'Freefall', 'OK', 'Warning')
    }
    exit 1
}
