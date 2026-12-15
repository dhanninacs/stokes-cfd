; The Windows installer (ADR-0009), compiled by installer/build.py, which gives AppVersion,
; Numbers and Source. Installs for the current user, so it asks for no administrator rights.
[Setup]
AppId={{6E0B7C1C-8C0B-4C0A-9B53-6B1B8F3E5A21}
AppName=Stokes
AppVersion={#AppVersion}
VersionInfoVersion={#Numbers}
DefaultDirName={autopf}\Stokes
DefaultGroupName=Stokes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LICENSE
SetupIconFile=..\stokes\app\assets\stokes.ico
UninstallDisplayIcon={app}\Stokes.exe
Compression=lzma2
SolidCompression=yes
CloseApplications=yes

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"; Flags: unchecked

[InstallDelete]
; An update replaces these folders whole: a file left from an older version could load. Only folders
; Stokes itself makes are named, never all of {app}, which a user may have pointed at their own files.
Type: filesandordirs; Name: "{app}\stokes"
Type: filesandordirs; Name: "{app}\web"
Type: filesandordirs; Name: "{app}\remote-agent"
Type: filesandordirs; Name: "{app}\licenses"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Stokes"; Filename: "{app}\Stokes.exe"; AppUserModelID: "Stokes.Desktop"
Name: "{autodesktop}\Stokes"; Filename: "{app}\Stokes.exe"; AppUserModelID: "Stokes.Desktop"; Tasks: desktopicon

[Run]
Filename: "{app}\Stokes.exe"; Description: "Start Stokes"; Flags: postinstall nowait skipifsilent unchecked
