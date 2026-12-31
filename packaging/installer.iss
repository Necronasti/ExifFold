; Inno Setup script for ExifFold Organizer (per-user install, no admin required).
; Build: ISCC.exe /DMyAppVersion=1.1.0 packaging\installer.iss

#ifndef MyAppVersion
  #define MyAppVersion "1.1.0"
#endif

#define MyAppName "ExifFold Organizer"
#define MyAppExeName "ExifFold.exe"
#define MyAppPublisher "ExifFold"

[Setup]
AppId={{B6C1D7F2-5A0E-4D3B-9F6C-8E2A4C9D1B77}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\ExifFold
DefaultGroupName=ExifFold Organizer
DisableProgramGroupPage=yes
DisableStartupPrompt=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=ExifFold-{#MyAppVersion}-Setup
SetupIconFile=..\assets\icons\exiffold.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
MinVersion=10.0
VersionInfoVersion={#MyAppVersion}
VersionInfoProductName={#MyAppName}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=Setup for {#MyAppName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\ExifFold.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\ExifFold Organizer"; Filename: "{app}\{#MyAppExeName}"
Name: "{userdesktop}\ExifFold Organizer"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent
