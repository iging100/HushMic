# Builds YetiNoise : the noise engine (Rust), the program (PyInstaller) and the installer (Inno Setup).
# Usage:  powershell -ExecutionPolicy Bypass -File build.ps1
# YETINOISE_ENGINE_READY=1 : take third_party\yetinoise_engine.dll as it is, without Rust.
# Result: build\installer\YetiNoise-Setup.exe
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$py   = if ($env:YETINOISE_PYTHON) { $env:YETINOISE_PYTHON } else { Join-Path $env:LOCALAPPDATA 'Programs\Python\Python315\python.exe' }
$iscc = if ($env:YETINOISE_ISCC) { $env:YETINOISE_ISCC } else { Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe' }
$env:Path = [Environment]::GetEnvironmentVariable('Path','User') + ';' + [Environment]::GetEnvironmentVariable('Path','Machine')

$ver = (& $py (Join-Path $root 'src\yetinoise.py') --version).Trim()
Write-Host "Version $ver"

# 0. noise engine (Rust, DeepFilterNet3; the model is built in). Own target folder: audiodg may keep an older dll locked.
$engine = Join-Path $root 'third_party\yetinoise_engine.dll'
if ($env:YETINOISE_ENGINE_READY -ne '1') {
    $cargo = (Get-Command cargo -ErrorAction Stop).Source
    Push-Location (Join-Path $root 'engine')
    & $cargo build --release --locked --target-dir target_b
    if ($LASTEXITCODE) { Pop-Location; throw 'Noise engine build failed' }
    Pop-Location
    Copy-Item (Join-Path $root 'engine\target_b\release\yetinoise_engine.dll') $engine -Force
}
if (-not (Test-Path $engine)) { throw "The noise engine is missing: $engine" }

# 1. program (the window is src\web shown by pywebview; tkinter would only come along through Pillow)
& $py -m PyInstaller --noconfirm --clean --windowed --name 'YetiNoise' `
    --icon (Join-Path $root 'assets\icon.ico') `
    --add-data "$(Join-Path $root 'assets\icon.ico');." --add-data "$(Join-Path $root 'src\web');web" `
    --exclude-module tkinter --exclude-module _tkinter `
    --distpath (Join-Path $root 'build\dist') --workpath (Join-Path $root 'build\work') `
    --specpath (Join-Path $root 'build') (Join-Path $root 'src\yetinoise.py')
if ($LASTEXITCODE) { throw 'PyInstaller failed' }

# 2. installer
& $iscc "/DAppVer=$ver" (Join-Path $root 'installer\YetiNoise.iss')
if ($LASTEXITCODE) { throw 'Inno Setup failed' }
Get-Item (Join-Path $root 'build\installer\YetiNoise-Setup.exe')
