# Read-only check after an installation: what is installed, what runs, and whether the microphone is really filtered.
# No sound is recorded or played. Run: powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify_install.ps1
$ErrorActionPreference = 'SilentlyContinue'
$mm = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Capture'
$un = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{6F3B2C1E-8A4D-4E9B-B7C2-2020A0F0C0DE}_is1'
$dir = $un.InstallLocation
"installed   : $($un.DisplayName) $($un.DisplayVersion) in $dir"
"files       : " + ((Get-ChildItem $dir).Name -join ', ')
"plugins     : " + ((Get-ChildItem "$dir\plugins").Name -join ', ')
$p = Get-CimInstance Win32_Process -Filter "Name='YetiNoise.exe' or Name='HushMic.exe'"
"running     : " + (($p | ForEach-Object { "$($_.Name) $($_.ProcessId) [$($_.CommandLine)]" }) -join '; ')
"new settings: " + ((Get-Content "$env:APPDATA\YetiNoise\settings.json" -Encoding UTF8) -join ' ')
"error log   : " + ((Get-Content "$env:APPDATA\YetiNoise\error.txt" -Encoding UTF8) -join ' | ')
"tasks       : " + ((Get-ScheduledTask | Where-Object { $_.TaskName -match 'HushMic|YetiNoise' } | ForEach-Object { "$($_.TaskName) -> $($_.Actions[0].Execute) $($_.Actions[0].Arguments)" }) -join '; ')
foreach ($k in 'HushMic', 'YetiNoise') { $r = Get-ItemProperty "HKLM:\SOFTWARE\$k"; "registry    : $k Registered=$($r.Registered) InstalledEAPO=$($r.InstalledEAPO)" }
$links = Get-ChildItem "$env:PUBLIC\Desktop", "$env:USERPROFILE\Desktop", "$env:ProgramData\Microsoft\Windows\Start Menu\Programs" -Filter *.lnk | Where-Object { $_.Name -match 'HushMic|YetiNoise' }
"shortcuts   : " + ($links.FullName -join '; ')
$cfg = (Get-ItemProperty 'HKLM:\SOFTWARE\EqualizerAPO').ConfigPath
"apo files   : " + ((Get-ChildItem $cfg).Name -join ', ')
"config.txt  : " + ((Get-Content "$cfg\config.txt" -Encoding UTF8) -join ' / ')
"filter file : " + ((Get-Content "$cfg\YetiNoise.txt" -Encoding UTF8) -join ' / ')
$guid = ([regex]'Device: (\{[0-9a-fA-F-]+\})').Match((Get-Content "$cfg\YetiNoise.txt" -Raw)).Groups[1].Value
$fx = Get-ItemProperty "$mm\$guid\FxProperties"
"attached    : SFX = $($fx.'{d04e05a6-594b-4fb6-a80d-01af5eed7d1d},5')  (Equalizer APO is {EACD2258-...})"
$f = (Get-ItemProperty "$mm\$guid\Properties").'{f19f064d-082c-4e27-bc73-6882a1bb8e4c},0'
"mic         : state $((Get-ItemProperty "$mm\$guid").DeviceState) (1 = active), $([BitConverter]::ToUInt32($f, 12)) Hz"
"services    : " + ((Get-Service Audiosrv, AudioEndpointBuilder | ForEach-Object { "$($_.Name) $($_.Status)" }) -join ', ')
"INSTALL-DONE"
