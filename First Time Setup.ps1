param(
    [string]$PythonPath,
    [switch]$SetupOnly
)

$ErrorActionPreference = 'Stop'
$toolRoot = $PSScriptRoot
$pythonDownload = 'https://www.python.org/downloads/release/python-31210/#files'

function Select-Python {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    [System.Windows.Forms.Application]::EnableVisualStyles()

    $form = New-Object System.Windows.Forms.Form
    $form.Text = 'KOC Tool | First-time setup'
    $form.ClientSize = New-Object System.Drawing.Size(565, 177)
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedDialog'
    $form.MaximizeBox = $false
    $form.MinimizeBox = $false
    $form.AutoScaleMode = 'Dpi'

    $instructions = New-Object System.Windows.Forms.Label
    $instructions.SetBounds(16, 16, 533, 40)
    $instructions.Text = "Choose python.exe from your 64-bit Python 3.12 installation." +
        [Environment]::NewLine + 'Setup will install the packages KOC Tool needs.'
    $form.Controls.Add($instructions)

    $pathBox = New-Object System.Windows.Forms.TextBox
    $pathBox.SetBounds(16, 62, 430, 24)
    $form.Controls.Add($pathBox)

    $browse = New-Object System.Windows.Forms.Button
    $browse.Text = 'Browse...'
    $browse.SetBounds(455, 60, 94, 27)
    $browse.Add_Click({
        $picker = New-Object System.Windows.Forms.OpenFileDialog
        try {
            $picker.Title = 'Select python.exe'
            $picker.Filter = 'Python executable (python.exe)|python.exe'
            $picker.CheckFileExists = $true
            $common = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312'
            if (Test-Path -LiteralPath $common) { $picker.InitialDirectory = $common }
            if ($picker.ShowDialog($form) -eq 'OK') { $pathBox.Text = $picker.FileName }
        } finally {
            $picker.Dispose()
        }
    })
    $form.Controls.Add($browse)

    $download = New-Object System.Windows.Forms.LinkLabel
    $download.Text = 'Need Python? Download it from Python.org'
    $download.SetBounds(16, 101, 450, 24)
    $download.Add_LinkClicked({ Start-Process $pythonDownload })
    $form.Controls.Add($download)

    $install = New-Object System.Windows.Forms.Button
    $install.Text = 'Install and launch'
    $install.SetBounds(297, 135, 151, 28)
    $install.Add_Click({
        try {
            $form.Tag = Get-BasePython $pathBox.Text
            $form.DialogResult = 'OK'
        } catch {
            [void][System.Windows.Forms.MessageBox]::Show($form, $_.Exception.Message,
                'Choose Python', 'OK', 'Information')
        }
    })
    $form.Controls.Add($install)
    $form.AcceptButton = $install

    $cancel = New-Object System.Windows.Forms.Button
    $cancel.Text = 'Cancel'
    $cancel.SetBounds(455, 135, 94, 28)
    $cancel.DialogResult = 'Cancel'
    $form.CancelButton = $cancel
    $form.Controls.Add($cancel)

    try {
        if ($form.ShowDialog() -eq 'OK') { return $form.Tag }
    } finally {
        $form.Dispose()
    }
}

function Get-BasePython([string]$Path) {
    $Path = $Path.Trim().Trim('"')
    if (-not $Path -or [IO.Path]::GetFileName($Path) -ine 'python.exe' -or
        -not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw 'Click Browse and select python.exe from your Python installation.'
    }
    $resolved = (Resolve-Path -LiteralPath $Path).ProviderPath
    if ($resolved -like '*\Microsoft\WindowsApps\*') {
        throw 'This is a Windows shortcut to Python. Select python.exe from the installed Python folder.'
    }
    $probe = "import sys, struct, platform, venv, ensurepip; print(sys.version_info[:2] == (3, 12) and struct.calcsize('P') == 8 and platform.machine().lower() in ('amd64', 'x86_64')); print(sys._base_executable)"
    $result = @(& $resolved -I -B -c $probe)
    if ($LASTEXITCODE -ne 0 -or $result.Count -ne 2 -or $result[0] -ne 'True' -or
        -not (Test-Path -LiteralPath $result[1] -PathType Leaf)) {
        throw 'Select a full 64-bit Python 3.12 installation for Windows. The Python.org link is in the setup window.'
    }
    return (Resolve-Path -LiteralPath $result[1]).ProviderPath
}

function Invoke-Python([string]$Executable, [string[]]$Arguments, [string]$Failure) {
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Failure (exit code $LASTEXITCODE)." }
}

try {
    $entry = Join-Path $toolRoot 'KOCTool.py'
    $requirements = Join-Path $toolRoot 'requirements.txt'
    if (-not (Test-Path -LiteralPath $entry -PathType Leaf) -or
        -not (Test-Path -LiteralPath $requirements -PathType Leaf)) {
        throw 'Extract the entire KOC Tool folder and run First Time Setup.cmd from that folder.'
    }

    if ($PythonPath) { $base = Get-BasePython $PythonPath }
    else { $base = Select-Python }
    if (-not $base) { exit 0 }

    $environment = Join-Path $toolRoot '.venv'
    $python = Join-Path $environment 'Scripts\python.exe'
    $backup = $null
    # Serialize setup runs so they cannot both modify the same environment.
    $lockPath = Join-Path $toolRoot '.setup.lock'
    try {
        $setupLock = [IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None')
    } catch {
        throw 'Setup could not lock the KOC Tool folder. Close any other setup window and use a folder you can write to.'
    }
    try {
        if (Test-Path -LiteralPath $environment) {
            $item = Get-Item -LiteralPath $environment -Force
            if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw 'The .venv path must be a normal folder inside KOC Tool.'
            }
            $currentBase = $null
            if (Test-Path -LiteralPath $python -PathType Leaf) {
                try { $currentBase = Get-BasePython $python } catch { }
            }
            if ($currentBase -ine $base) {
                $backup = '.venv-backup-' + [Guid]::NewGuid().ToString('N').Substring(0, 8)
                Rename-Item -LiteralPath $environment -NewName $backup
                Write-Host "Previous environment kept in $backup."
            }
        }
        try {
            if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
                Write-Host 'Creating the KOC Tool Python environment...'
                Invoke-Python $base @('-I', '-m', 'venv', $environment) 'Could not create the Python environment'
            }
            Write-Host 'Installing KOC Tool prerequisites...'
            Invoke-Python $python @('-I', '-m', 'pip', '--isolated', '--disable-pip-version-check',
                'install', '--no-cache-dir', '--only-binary=:all:', '--no-compile', '-r', $requirements) 'Package installation failed. Check the error above and retry setup'

            Write-Host 'Checking the installed packages...'
            $check = @'
import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
import av, numpy, pyopengltk, pywavefront, sounddevice
from PIL import Image
from OpenGL import GL
from PyQt6.QtWidgets import QApplication
app = QApplication([])
'@
            Invoke-Python $python @('-I', '-B', '-c', $check) 'A required package could not load'
        } catch {
            if ($backup) {
                if (Test-Path -LiteralPath $environment) {
                    $failed = '.venv-failed-' + [Guid]::NewGuid().ToString('N').Substring(0, 8)
                    Rename-Item -LiteralPath $environment -NewName $failed
                }
                Rename-Item -LiteralPath (Join-Path $toolRoot $backup) -NewName '.venv'
                Write-Host 'Restored the previous Python environment.'
            }
            throw
        }
    } finally {
        $setupLock.Dispose()
    }
    Write-Host 'KOC Tool setup is complete.'
    if (-not $SetupOnly) {
        Invoke-Python $python @('-B', $entry) 'KOC Tool could not start. See the error above'
    }
    exit 0
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
