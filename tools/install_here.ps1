# Installs the built YetiNoise on this PC (Windows asks for permission), then runs the read-only check.
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File tools\install_here.ps1
$setup = Get-ChildItem (Join-Path $PSScriptRoot '..\build\installer') -Filter 'YetiNoise-Setup.exe'
if (@($setup).Count -ne 1) { "Need exactly one setup file in build\installer, found $(@($setup).Count)"; exit 1 }
$log = Join-Path $PSScriptRoot '..\build\setup.log'
Remove-Item $log -ErrorAction SilentlyContinue
try { $p = Start-Process $setup.FullName -ArgumentList '/SILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/LANG=he', "/LOG=`"$log`"" -PassThru -ErrorAction Stop }
catch { "START FAILED: $_"; exit 1 }
# not -Wait: it would also wait for the program that setup starts
if ($p.WaitForExit(300000)) { "setup exit code: $($p.ExitCode)" } else { "TIMEOUT" }
Start-Sleep 8
& (Join-Path $PSScriptRoot 'verify_install.ps1')
