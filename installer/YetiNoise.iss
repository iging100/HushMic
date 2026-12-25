; YetiNoise installer (Inno Setup 6). Build with build.ps1 (it passes the version).
#ifndef AppVer
  #define AppVer "1.2.1"
#endif
#define AppExe "YetiNoise.exe"
; Until 1.0.8 the program was called HushMic. Never change AppId (here and in InitializeSetup) or RunOnceId "HushMicUninstall":
; they are how setup finds the installed HushMic and updates it. An update stays in the folder it was installed in.
#define OldExe "HushMic.exe"
; Put in third_party\ before building (the GitHub build downloads and checks it there).
#define EapoSetup "EqualizerAPO-1.4.2-x64-setup.exe"
; The window needs Microsoft's WebView2, which Windows 11 has. Setup does not check or download it: if it is missing, the program
; says so when the window is opened and offers Microsoft's page. Noise blocking works without it.

[Setup]
AppId={{6F3B2C1E-8A4D-4E9B-B7C2-2020A0F0C0DE}
AppName=YetiNoise
AppVersion={#AppVer}
AppVerName=YetiNoise {#AppVer}
AppPublisher=YetiNoise
AppPublisherURL=https://github.com/iging100/YetiNoise
AppSupportURL=https://github.com/iging100/YetiNoise/issues
AppUpdatesURL=https://github.com/iging100/YetiNoise/releases
DefaultDirName={autopf}\YetiNoise
DisableProgramGroupPage=yes
DisableDirPage=auto
OutputDir=..\build\installer
; the site and the README download it by exactly this name
OutputBaseFilename=YetiNoise-Setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName=YetiNoise
PrivilegesRequired=admin
; not x64compatible: on an ARM computer Windows' sound service cannot load Equalizer APO and our engine, which are x64
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
ChangesAssociations=yes
ShowLanguageDialog=yes
VersionInfoVersion={#AppVer}
VersionInfoDescription=YetiNoise background noise blocker for any microphone

[Languages]
Name: "he"; MessagesFile: "compiler:Languages\Hebrew.isl"
Name: "ar"; MessagesFile: "compiler:Languages\Arabic.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[CustomMessages]
he.EapoStatus=מתקין את רכיב המסננים (Equalizer APO)...
ar.EapoStatus=جارٍ تثبيت مكوّن المرشحات (Equalizer APO)...
en.EapoStatus=Installing the filter engine (Equalizer APO)...
ru.EapoStatus=Установка модуля фильтров (Equalizer APO)...
he.RegStatus=מחבר את התוכנה למיקרופון...
ar.RegStatus=جارٍ ربط البرنامج بالميكروفون...
en.RegStatus=Attaching to the microphone...
ru.RegStatus=Подключение к микрофону...
he.Launch=הפעל את YetiNoise
ar.Launch=تشغيل YetiNoise
en.Launch=Start YetiNoise
ru.Launch=Запустить YetiNoise
he.Desc=חסימת רעשי רקע לכל מיקרופון
ar.Desc=حجب ضجيج الخلفية لأي ميكروفون
en.Desc=Background noise blocker for any microphone
ru.Desc=Подавление фонового шума для любого микрофона

[Files]
Source: "..\build\dist\YetiNoise\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\third_party\yetinoise_engine.dll"; DestDir: "{app}\plugins"; Flags: ignoreversion restartreplace uninsrestartdelete
Source: "..\LICENSE"; DestDir: "{app}\licenses"; DestName: "YetiNoise-LICENSE.txt"
Source: "..\third_party\licenses\*"; DestDir: "{app}\licenses"
Source: "..\THIRD-PARTY.md"; DestDir: "{app}\licenses"
Source: "..\third_party\{#EapoSetup}"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: EapoMissing

[Icons]
Name: "{autoprograms}\YetiNoise"; Filename: "{app}\{#AppExe}"; Comment: "{cm:Desc}"
Name: "{autodesktop}\YetiNoise"; Filename: "{app}\{#AppExe}"; Comment: "{cm:Desc}"

[Run]
Filename: "{app}\{#AppExe}"; Parameters: "--install-eapo ""{tmp}\{#EapoSetup}"""; StatusMsg: "{cm:EapoStatus}"; Flags: runhidden waituntilterminated; Check: EapoMissing
Filename: "{app}\{#AppExe}"; Parameters: "--fix"; StatusMsg: "{cm:RegStatus}"; Flags: runhidden waituntilterminated
; Equalizer APO was just installed, so Windows must restart, and then the "Start YetiNoise" lines below never run
Filename: "{app}\{#AppExe}"; Parameters: "--prepare --lang {language}"; Flags: runhidden runasoriginaluser; Check: EapoMissing and not IsUpgrade
Filename: "{sys}\ie4uinit.exe"; Parameters: "-show"; Flags: runhidden runasoriginaluser skipifdoesntexist
Filename: "{app}\{#AppExe}"; Parameters: "--lang {language} --fresh"; Description: "{cm:Launch}"; Flags: nowait postinstall runasoriginaluser; Check: not IsUpgrade
Filename: "{app}\{#AppExe}"; Parameters: "--lang {language}"; Description: "{cm:Launch}"; Flags: nowait postinstall runasoriginaluser; Check: IsUpgrade

[InstallDelete]
; Only our own files: the folder may be one the user picked. _internal goes too, or libraries of the older version
; (HushMic's Tcl/Tk, another Python or NumPy) would stay there and mix with the new ones.
Type: files; Name: "{app}\{#OldExe}"
Type: files; Name: "{app}\{#AppExe}"
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\plugins"
Type: filesandordirs; Name: "{app}\licenses"
Type: files; Name: "{autoprograms}\HushMic.lnk"
Type: files; Name: "{autodesktop}\HushMic.lnk"

[UninstallRun]
Filename: "{app}\{#AppExe}"; Parameters: "--uninstall"; Flags: runhidden waituntilterminated; RunOnceId: "HushMicUninstall"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\plugins"

[Code]
var
  WasEapoMissing: Boolean;
  WasInstalled: Boolean;

function IsUpgrade: Boolean;
begin
  Result := WasInstalled;
end;

function EapoMissing: Boolean;
begin
  Result := WasEapoMissing;
end;

procedure KillApp;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /im "{#AppExe}"', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /im "{#OldExe}"', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

function InitializeSetup: Boolean;
var
  EapoDir: String;
begin
  { Equalizer APO counts as installed only if its files are really there: after a manual delete or a
    partial uninstall the registry value can stay behind while the program itself is gone. }
  WasEapoMissing := not (RegQueryStringValue(HKLM64, 'SOFTWARE\EqualizerAPO', 'InstallPath', EapoDir)
    and FileExists(AddBackslash(EapoDir) + 'EqualizerAPO.dll'));
  WasInstalled := RegKeyExists(HKLM64, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{6F3B2C1E-8A4D-4E9B-B7C2-2020A0F0C0DE}_is1');
  Result := True;

end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
  Exe: String;
begin
  KillApp;
  Exe := ExpandConstant('{app}\{#AppExe}');
  if not FileExists(Exe) then
    Exe := ExpandConstant('{app}\{#OldExe}');
  { an older version: stop Equalizer APO from using our plugins so they can be replaced }
  if FileExists(Exe) then
  begin
    Exec(Exe, '--unload', '', SW_HIDE, ewWaitUntilTerminated, Code);
    Sleep(1500);
    { Windows' audio engine keeps the plugins loaded even after --unload. Then they can't be replaced,
      setup asks for a Windows restart and does not start YetiNoise again. Restarting the audio service
      (a short break in sound) lets go of them. Services that depend on it (Realtek's, for example) stop with it and
      are started again. The last line is for a PC where PowerShell is blocked. }
    Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      '-NoProfile -Command "$d = @((Get-Service Audiosrv).DependentServices | Where-Object Status -eq Running); ' +
      'Restart-Service Audiosrv -Force; $d | Start-Service"', '', SW_HIDE, ewWaitUntilTerminated, Code);
    Exec(ExpandConstant('{sys}\net.exe'), 'start audiosrv', '', SW_HIDE, ewWaitUntilTerminated, Code);
    Sleep(1000);
  end;
  Result := '';
end;

function NeedRestart: Boolean;
begin
  { Equalizer APO was just installed: Windows needs one restart }
  Result := WasEapoMissing;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  { after the user said yes, and before the program's own --uninstall runs }
  if CurUninstallStep = usUninstall then
    KillApp;
end;
