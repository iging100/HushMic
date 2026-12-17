; HushMic installer (Inno Setup 6). Build with build.ps1 (it passes the version).
#ifndef AppVer
  #define AppVer "1.0.2"
#endif
#define AppExe "HushMic.exe"
#define EapoSetup "EqualizerAPO-1.4.2-x64-setup.exe"

[Setup]
AppId={{6F3B2C1E-8A4D-4E9B-B7C2-2020A0F0C0DE}
AppName=HushMic
AppVersion={#AppVer}
AppVerName=HushMic {#AppVer}
AppPublisher=HushMic
AppPublisherURL=https://github.com/iging100/HushMic
AppSupportURL=https://github.com/iging100/HushMic/issues
AppUpdatesURL=https://github.com/iging100/HushMic/releases
DefaultDirName={autopf}\HushMic
DisableProgramGroupPage=yes
DisableDirPage=auto
OutputDir=..\build\installer
OutputBaseFilename=HushMic-{#AppVer}-Setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName=HushMic
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
ChangesAssociations=yes
ShowLanguageDialog=yes
VersionInfoVersion={#AppVer}
VersionInfoDescription=HushMic background noise blocker for any microphone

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
he.Launch=הפעל את HushMic
ar.Launch=تشغيل HushMic
en.Launch=Start HushMic
ru.Launch=Запустить HushMic
he.Desc=חסימת רעשי רקע לכל מיקרופון
ar.Desc=حجب ضجيج الخلفية لأي ميكروفون
en.Desc=Background noise blocker for any microphone
ru.Desc=Подавление фонового шума для любого микрофона

[Files]
Source: "..\build\dist\HushMic\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\third_party\rnnoise_stereo.dll"; DestDir: "{app}\plugins"; Flags: ignoreversion restartreplace uninsrestartdelete
Source: "..\third_party\deep_filter_ladspa.dll"; DestDir: "{app}\plugins"; Flags: ignoreversion restartreplace uninsrestartdelete
Source: "..\dsp\hushmic_df.dll"; DestDir: "{app}\plugins"; Flags: ignoreversion restartreplace uninsrestartdelete
Source: "..\LICENSE"; DestDir: "{app}\licenses"; DestName: "HushMic-LICENSE.txt"
Source: "..\third_party\licenses\*"; DestDir: "{app}\licenses"
Source: "..\THIRD-PARTY.md"; DestDir: "{app}\licenses"
Source: "..\third_party\{#EapoSetup}"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: EapoMissing

[Icons]
Name: "{autoprograms}\HushMic"; Filename: "{app}\{#AppExe}"; Comment: "{cm:Desc}"
Name: "{autodesktop}\HushMic"; Filename: "{app}\{#AppExe}"; Comment: "{cm:Desc}"

[Run]
Filename: "{app}\{#AppExe}"; Parameters: "--install-eapo ""{tmp}\{#EapoSetup}"""; StatusMsg: "{cm:EapoStatus}"; Flags: runhidden waituntilterminated; Check: EapoMissing
Filename: "{app}\{#AppExe}"; Parameters: "--fix"; StatusMsg: "{cm:RegStatus}"; Flags: runhidden waituntilterminated
Filename: "{sys}\ie4uinit.exe"; Parameters: "-show"; Flags: runhidden runasoriginaluser skipifdoesntexist
Filename: "{app}\{#AppExe}"; Parameters: "--lang {language} --fresh"; Description: "{cm:Launch}"; Flags: nowait postinstall runasoriginaluser; Check: not IsUpgrade
Filename: "{app}\{#AppExe}"; Parameters: "--lang {language}"; Description: "{cm:Launch}"; Flags: nowait postinstall runasoriginaluser; Check: IsUpgrade

[InstallDelete]
Type: files; Name: "{app}\*.exe"
Type: files; Name: "{app}\plugins\*limiter*.dll"
Type: files; Name: "{app}\plugins\*deess*.dll"

[UninstallRun]
Filename: "{app}\{#AppExe}"; Parameters: "--uninstall"; Flags: runhidden waituntilterminated; RunOnceId: "HushMicUninstall"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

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
end;

function InitializeSetup: Boolean;
begin
  WasEapoMissing := not RegValueExists(HKLM64, 'SOFTWARE\EqualizerAPO', 'InstallPath');
  WasInstalled := RegKeyExists(HKLM64, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{6F3B2C1E-8A4D-4E9B-B7C2-2020A0F0C0DE}_is1');
  Result := True;

end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  KillApp;
  { an older version: stop Equalizer APO from using our plugins so they can be replaced }
  if FileExists(ExpandConstant('{app}\{#AppExe}')) then
  begin
    Exec(ExpandConstant('{app}\{#AppExe}'), '--unload', '', SW_HIDE, ewWaitUntilTerminated, Code);
    Sleep(1500);
    { Windows' audio engine keeps the plugins loaded even after --unload. Then they can't be replaced,
      setup asks for a Windows restart and does not start HushMic again. Restarting the audio service
      (a short break in sound) lets go of them. }
    Exec(ExpandConstant('{sys}\net.exe'), 'stop audiosrv /y', '', SW_HIDE, ewWaitUntilTerminated, Code);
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

function InitializeUninstall: Boolean;
begin
  KillApp;
  Result := True;
end;
