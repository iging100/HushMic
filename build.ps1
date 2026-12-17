# Builds HushMic : the plugins (zig), the program (PyInstaller) and the installer (Inno Setup).
# Usage:  powershell -ExecutionPolicy Bypass -File build.ps1
# Result: build\installer\HushMic-<version>-Setup.exe
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$py   = if ($env:HUSHMIC_PYTHON) { $env:HUSHMIC_PYTHON } else { Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe' }
$iscc = Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'
$env:Path = [Environment]::GetEnvironmentVariable('Path','User') + ';' + [Environment]::GetEnvironmentVariable('Path','Machine')

$ver = (& $py (Join-Path $root 'src\hushmic.py') --version).Trim()
Write-Host "Version $ver"

# 1. our own audio plugins (DeepFilterNet wrapper)
Push-Location (Join-Path $root 'dsp')
foreach ($p in @(,@('df_wrapper.c','hushmic_df.dll'))) {
    zig cc -shared -O2 -target x86_64-windows-gnu $p[0] -o $p[1] -lm -lwinmm
    if ($LASTEXITCODE) { throw "$($p[0]) build failed" }
}
Pop-Location

# 2. program
& $py -m PyInstaller --noconfirm --clean --windowed --name 'HushMic' `
    --icon (Join-Path $root 'assets\icon.ico') `
    --add-data "$(Join-Path $root 'assets\icon.ico');." --add-data "$(Join-Path $root 'assets\icon.png');." `
    --distpath (Join-Path $root 'build\dist') --workpath (Join-Path $root 'build\work') `
    --specpath (Join-Path $root 'build') (Join-Path $root 'src\hushmic.py')
if ($LASTEXITCODE) { throw 'PyInstaller failed' }

# 3. installer
& $iscc "/DAppVer=$ver" (Join-Path $root 'installer\HushMic.iss')
if ($LASTEXITCODE) { throw 'Inno Setup failed' }
Get-Item (Join-Path $root "build\installer\HushMic-$ver-Setup.exe")
