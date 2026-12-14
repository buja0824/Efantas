; Native Windows app-only installer. Build via windows_installer.py after build.py.
; Local Windows inference remains unavailable until the server's Windows port is ready.
#ifndef LocalizedInstallerData
  #error Use windows_installer.py to prepare the language data before compiling.
#endif
#ifndef BundleDir
  #error BundleDir is required
#endif
#ifndef AppVersion
  #error AppVersion is required
#endif

[Setup]
AppId=com.efantas.desktop
AppName=Efantas Desktop
AppVersion={#AppVersion}
AppPublisher=Efantas
DefaultDirName={localappdata}\Programs\EfantasDesktop
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0.17763
OutputBaseFilename=EfantasDesktop-{#AppVersion}-windows-x64-setup
SetupIconFile={#BundleDir}\dist\EfantasDesktop\_internal\desktop-ui\assets\app-icon.ico
UninstallDisplayIcon={app}\EfantasDesktop.exe
WizardStyle=modern
ShowLanguageDialog=yes
UsePreviousLanguage=yes
Compression=lzma2
SolidCompression=yes
CloseApplications=no
RestartApplications=no
LicenseFile={#BundleDir}\dist\EfantasDesktop\_internal\licenses\Efantas\LICENSE

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[CustomMessages]
; @EFANTAS_KOREAN_CUSTOM_MESSAGES@
english.AppOnly=This installer includes the desktop app. Connect an analysis server in the app. Local Windows server installation is still being prepared.
english.CreateShortcut=Create a desktop shortcut
english.OpenApp=Open Efantas Desktop
english.LanguageNote=The selected language is used when the app first opens. Your existing app language is kept. Change it later in app settings.
english.LanguageSaveError=The app language could not be saved. Choose your language in app settings after opening the app.

[Tasks]
Name: desktopicon; Description: "{cm:CreateShortcut}"; Flags: unchecked

[Files]
Source: "{#BundleDir}\dist\EfantasDesktop\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Efantas Desktop"; Filename: "{app}\EfantasDesktop.exe"; WorkingDir: "{app}"; IconFilename: "{app}\EfantasDesktop.exe"; AppUserModelID: "com.efantas.desktop"
Name: "{autodesktop}\Efantas Desktop"; Filename: "{app}\EfantasDesktop.exe"; WorkingDir: "{app}"; IconFilename: "{app}\EfantasDesktop.exe"; AppUserModelID: "com.efantas.desktop"; Tasks: desktopicon

[Run]
Filename: "{app}\EfantasDesktop.exe"; Description: "{cm:OpenApp}"; Flags: nowait postinstall skipifsilent unchecked

[Code]
procedure InitializeWizard;
begin
  WizardForm.WelcomeLabel2.Caption := CustomMessage('AppOnly') + #13#10#13#10 + CustomMessage('LanguageNote');
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  AppDataDir, Marker, LanguageCode: String;
begin
  if CurStep <> ssPostInstall then Exit;
  { Match Qt AppLocalDataLocation: Efantas / DesktopPreview. App preferences
    take precedence, and reinstall/uninstall never rewrites desktop.json. }
  AppDataDir := ExpandConstant('{localappdata}\Efantas\DesktopPreview');
  Marker := AppDataDir + '\installer-language.json';
  if FileExists(Marker) then Exit;
  LanguageCode := 'en';
  if ActiveLanguage = 'korean' then LanguageCode := 'ko';
  if not ForceDirectories(AppDataDir) then begin
    MsgBox(CustomMessage('LanguageSaveError'), mbError, MB_OK);
    Exit;
  end;
  { This document is ASCII and therefore valid UTF-8, with no BOM. }
  if not SaveStringToFile(Marker, '{"version":1,"language":"' + LanguageCode + '"}' + #13#10, False) then
    MsgBox(CustomMessage('LanguageSaveError'), mbError, MB_OK);
end;
