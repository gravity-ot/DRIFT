Unicode true
!include "MUI2.nsh"
!include "x64.nsh"
!include "WinVer.nsh"
!include "LogicLib.nsh"
Name "DRIFT FPV Studio 4.0"
OutFile "build\DRIFT-4.0-Setup.exe"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\Programs\DRIFT Studio 4"
SetCompressor /SOLID lzma
BrandingText "Made by Oded Terner"
VIProductVersion "4.0.0.0"
VIAddVersionKey "ProductName" "DRIFT FPV Studio"
VIAddVersionKey "ProductVersion" "4.0.0"
VIAddVersionKey "FileVersion" "4.0.0"
VIAddVersionKey "FileDescription" "DRIFT FPV Studio Setup"
VIAddVersionKey "CompanyName" "Oded Terner"
VIAddVersionKey "LegalCopyright" "Made by Oded Terner"
!define MUI_ICON "Drift.ico"
!define MUI_UNICON "Drift.ico"
!define MUI_WELCOMEPAGE_TITLE "Welcome to DRIFT"
!define MUI_WELCOMEPAGE_TEXT "A live video studio for DJI digital FPV systems with compatible goggles.$\r$\n$\r$\nMade by Oded Terner$\r$\n$\r$\nSetup downloads about 205 MB of components from PyPI and checks them before installation. Allow 650 MB of free space.$\r$\n$\r$\nClose DRIFT first. Your recordings stay in place."
!define MUI_FINISHPAGE_TITLE "DRIFT is installed"
!define MUI_FINISHPAGE_TEXT "Open DRIFT and choose Try demo, or select Connect goggles to set up your first feed.$\r$\n$\r$\nSpectator video has a delay. Always fly using your goggles."
!define MUI_FINISHPAGE_RUN "$INSTDIR\Drift.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Open DRIFT"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\DriftStudio40"
Function .onInit
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_OK|MB_ICONSTOP "DRIFT requires 64-bit Windows 10 or 11."
    Abort
  ${EndIf}
FunctionEnd
!macro Component number component size
retry${number}:
  DetailPrint "Downloading and verifying ${component}  (${size} MB)"
  ClearErrors
  StrCpy $0 1
  ExecWait '"$INSTDIR\runtime\pythonw.exe" -B "$INSTDIR\app\packages.py" "${component}"' $0
  IfErrors error${number}
  IntCmp $0 0 done${number} error${number} error${number}
error${number}:
  MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Could not install ${component}. Check your connection and free space and close DRIFT, then retry." IDRETRY retry${number}
  Abort "Setup was interrupted. Rerun it to finish or remove DRIFT in Windows Settings."
done${number}:
!macroend
Section "DRIFT"
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r "build\stage\*.*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "DRIFT FPV Studio 4.0"
  WriteRegStr HKCU "${UNKEY}" "DisplayVersion" "4.0.0"
  WriteRegStr HKCU "${UNKEY}" "Publisher" "Oded Terner"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\Drift.exe"
  WriteRegStr HKCU "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegDWORD HKCU "${UNKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNKEY}" "NoRepair" 1
  !include "build\install.nsh"
  Delete "$INSTDIR\setup-error.txt"
  CreateShortcut "$DESKTOP\DRIFT Studio 4.lnk" "$INSTDIR\Drift.exe" "" "$INSTDIR\Drift.exe"
  CreateShortcut "$SMPROGRAMS\DRIFT Studio 4.lnk" "$INSTDIR\Drift.exe" "" "$INSTDIR\Drift.exe"
SectionEnd
Section "Uninstall"
  SetShellVarContext current
  !include "build\remove.nsh"
  Delete "$DESKTOP\DRIFT Studio 4.lnk"
  Delete "$SMPROGRAMS\DRIFT Studio 4.lnk"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNKEY}"
SectionEnd
