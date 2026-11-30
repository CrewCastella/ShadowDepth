; ShadowDepth の .exe インストーラ（NSIS 3）。installer\build.ps1 で作る。
;
; PyTorch は GPU ごとに違って大きいので同梱しない。アプリのファイルを置いてから install.ps1 を実行し、
; この PC に合うものをダウンロードする。管理者権限は使わず、ユーザーごとに入れる。
;
; 画面はアプリと同じ見た目の wizard\（WPF）が出す。ダブルクリックで起動した exe は wizard を取り出して実行し、
; wizard が同じ exe を /S /FILESONLY で呼んでファイルを置いてから、install.ps1 を実行する。
; アンインストーラも同じで、wizard が一時フォルダのアンインストーラを /S _?=インストール先 で呼んで削除する。
;
; 引数: /S（画面を出さない） /NODESKTOP（デスクトップにショートカットを作らない）
;       /FILESONLY（/S と一緒に使う。ファイルの配置と登録だけをする。wizard 用）

Unicode True
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"

!ifndef VERSION
  !define VERSION "0.1.0"
!endif
!define NAME "ShadowDepth" ; 画面に出す名前
!define ID "ShadowDepth" ; フォルダ名や登録に使う、空白の無い名前
!define MARKER ".shadowdepth-install" ; このインストーラが作ったフォルダの目印（install.ps1 と同じ名前）
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${ID}"
!define REPAIR_LINK "$SMPROGRAMS\ShadowDepth の再セットアップ.lnk"
; NSIS は 32bit なので、そのまま呼ぶと 32bit の PowerShell になる。Sysnative で 64bit を呼ぶ
!define POWERSHELL "$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe"

Name "${NAME}"
OutFile "..\dist\ShadowDepth-Setup-${VERSION}.exe"
InstallDir "$LOCALAPPDATA\Programs\${ID}"
RequestExecutionLevel user
SetCompressor /SOLID lzma
ReserveFile "..\dist\wizard\ShadowDepthSetup.exe" ; 起動してすぐ取り出すので、圧縮データの先頭に置く

VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1041 "ProductName" "${NAME}"
VIAddVersionKey /LANG=1041 "FileDescription" "${NAME} セットアップ"
VIAddVersionKey /LANG=1041 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1041 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1041 "LegalCopyright" "${NAME} contributors"

!define MUI_ICON "..\shadowdepth\shadowdepth.ico"
!define MUI_UNICON "..\shadowdepth\shadowdepth.ico"

; 画面は wizard が出すので、ここは /S の実行に必要な分だけ
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Japanese"

; アプリが起動中の間は、ファイルを上書き・削除しない（app.py が同じ名前の目印を作る）
!macro WaitForAppToClose UN
Function ${UN}WaitForAppToClose
  check:
    System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "ShadowDepthAppMutex") p .r0'
    ${If} $0 P<> 0
      System::Call 'kernel32::CloseHandle(p r0)'
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "ShadowDepth が起動中です。終了してから「再試行」を押してください。" /SD IDCANCEL IDRETRY check
      SetErrorLevel 3
      Abort
    ${EndIf}
FunctionEnd
!macroend
!insertmacro WaitForAppToClose ""
!insertmacro WaitForAppToClose "un."

!macro ProtectOutput UN
Function ${UN}ProtectOutput
  ; 以前のバージョンで管理フォルダに保存している場合は、ファイルを移すまで削除を止める。
  ; -Command の中の二重引用符は PowerShell に渡る前に消えるので、文字列は単一引用符で書く
  System::Call 'kernel32::SetEnvironmentVariableW(w "SD_INSTALL_DIR", w "$INSTDIR")'
  nsExec::Exec `"${POWERSHELL}" -NoProfile -NonInteractive -Command "$$root = $$env:SD_INSTALL_DIR; $$settings = Join-Path $$root 'cache\settings.json'; if (Test-Path -LiteralPath $$settings) { try { $$dest = (Get-Content -Raw -LiteralPath $$settings -Encoding UTF8 -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop).out_dir; if ($$dest) { $$dest = [IO.Path]::GetFullPath($$dest).TrimEnd([char]92); foreach ($$name in @('cache', 'shadowdepth', 'installer', '.venv')) { $$dir = Join-Path $$root $$name; if ($$dest.Equals($$dir, [StringComparison]::OrdinalIgnoreCase) -or $$dest.StartsWith($$dir + [char]92, [StringComparison]::OrdinalIgnoreCase)) { exit 1 } } } } catch { exit 2 } }; exit 0"`
  Pop $0
  ${If} $0 == 2
    MessageBox MB_OK|MB_ICONEXCLAMATION "保存先の設定を読み込めませんでした。そのまま続行します。" /SD IDOK
  ${ElseIf} $0 != 0
    MessageBox MB_OK|MB_ICONSTOP "保存先を確認してください。ShadowDepth の管理フォルダに書き出した画像がある場合は移動し、アプリで別の保存先を選んでからやり直してください。" /SD IDOK
    SetErrorLevel 5
    Abort
  ${EndIf}
FunctionEnd
!macroend
!insertmacro ProtectOutput ""
!insertmacro ProtectOutput "un."

Section "ShadowDepth 本体" SecMain
  SectionIn RO
  ; 空でないのに目印の無いフォルダ（利用者の別のフォルダ）には入れない
  ${IfNot} ${FileExists} "$INSTDIR\${MARKER}"
    ${DirState} "$INSTDIR" $0
    ${If} $0 == 1
      MessageBox MB_OK|MB_ICONSTOP "$INSTDIR は空ではないため、インストールできません。" /SD IDOK
      SetErrorLevel 4
      Abort
    ${EndIf}
  ${Else}
    Call ProtectOutput
    ; 更新のときは、古いプログラムのファイルを残さない（.venv と cache は残る）
    RMDir /r "$INSTDIR\shadowdepth"
    RMDir /r "$INSTDIR\installer"
  ${EndIf}

  SetOutPath "$INSTDIR"
  FileOpen $0 "$INSTDIR\${MARKER}" w
  FileWrite $0 "${NAME} ${VERSION}"
  FileClose $0
  File "..\install.ps1"
  File "..\install.cmd"
  File "..\requirements.txt"
  File "..\README.md"
  File "..\AGENTS.md"
  File "..\LICENSE" ; ライセンスの無い exe は作れないようにする
  SetOutPath "$INSTDIR\shadowdepth"
  ; 必ず「フォルダ\*.*」の形で指定する。"..\shadowdepth" と書くと、File /r は下の階層も含めて同じ名前の
  ; ものをすべて取り込み、公開してはいけない backup\...\shadowdepth まで入ってしまう
  File /r /x "__pycache__" /x "*.pyc" /x "capture_window.ps1" /x "local_models.py" "..\shadowdepth\*.*"
  SetOutPath "$INSTDIR\installer"
  File "setup.py"
  SetOutPath "$INSTDIR"

  ; 部品の導入に失敗しても削除できるように、アンインストーラと登録を先に作る
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "${NAME}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\shadowdepth\shadowdepth.ico"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "${NAME} contributors"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNINSTALL_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
SectionEnd

Section "デスクトップにショートカットを作る" SecDesktop
SectionEnd

Section "-setup"
  StrCpy $1 ""
  ${IfNot} ${SectionIsSelected} ${SecDesktop}
    StrCpy $1 "-NoDesktop"
  ${EndIf}
  CreateShortcut "${REPAIR_LINK}" "$INSTDIR\install.cmd" "$1" "$INSTDIR\shadowdepth\shadowdepth.ico"

  ; wizard は、このあとの部品の導入を自分で実行して、進み具合を画面に出す
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/FILESONLY" $2
  ${IfNot} ${Errors}
    Return
  ${EndIf}
  DetailPrint "必要な部品を導入しています。終わるまでお待ちください…"
  ExecWait '"${POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\install.ps1" $1' $0
  ${If} $0 != 0
    DetailPrint "部品の導入に失敗しました（終了コード $0）"
    MessageBox MB_OK|MB_ICONSTOP "必要な部品の導入に失敗しました。$\r$\n$\r$\n\
通信やグラフィックドライバを確認して、スタートメニューの「ShadowDepth の再セットアップ」を実行してください。\
アンインストールは Windows の「インストールされているアプリ」からできます。$\r$\n$\r$\n\
記録: $INSTDIR\cache\setup.log" /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}

  ${GetSize} "$INSTDIR" "/S=0K" $0 $3 $4
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "EstimatedSize" "$0"
SectionEnd

; ダブルクリックで起動したときは、画面を wizard に任せて、終わったら同じ終了コードで終わる
Function RunWizard
  InitPluginsDir
  File "/oname=$PLUGINSDIR\ShadowDepthSetup.exe" "..\dist\wizard\ShadowDepthSetup.exe"
  System::Call 'kernel32::SetEnvironmentVariableW(w "SD_SETUP_EXE", w "$EXEPATH")'
  System::Call 'kernel32::SetEnvironmentVariableW(w "SD_SETUP_DIR", w "$INSTDIR")'
  System::Call 'kernel32::SetEnvironmentVariableW(w "SD_SETUP_VERSION", w "${VERSION}")'
  StrCpy $1 ""
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/NODESKTOP" $2
  ${IfNot} ${Errors}
    StrCpy $1 "--no-desktop"
  ${EndIf}
  ClearErrors
  ExecWait '"$PLUGINSDIR\ShadowDepthSetup.exe" $1' $0
  ${If} ${Errors}
    MessageBox MB_OK|MB_ICONSTOP "インストーラの画面を起動できませんでした。"
    StrCpy $0 2
  ${EndIf}
  SetErrorLevel $0
FunctionEnd

Function .onInit
  ${IfNot} ${Silent}
    Call RunWizard
    Quit
  ${EndIf}
  Call WaitForAppToClose
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/NODESKTOP" $1
  ${IfNot} ${Errors}
    SectionSetFlags ${SecDesktop} 0
  ${EndIf}
FunctionEnd

; アンインストールの画面も wizard に任せる。$EXEPATH は、NSIS が一時フォルダに複製したアンインストーラ
Function un.RunWizard
  InitPluginsDir
  SetOutPath "$TEMP" ; インストール先を作業フォルダにしたままだと、フォルダが消せない
  File "/oname=$PLUGINSDIR\ShadowDepthSetup.exe" "..\dist\wizard\ShadowDepthSetup.exe"
  System::Call 'kernel32::SetEnvironmentVariableW(w "SD_SETUP_EXE", w "$EXEPATH")'
  System::Call 'kernel32::SetEnvironmentVariableW(w "SD_SETUP_DIR", w "$INSTDIR")'
  System::Call 'kernel32::SetEnvironmentVariableW(w "SD_SETUP_VERSION", w "${VERSION}")'
  ClearErrors
  ExecWait '"$PLUGINSDIR\ShadowDepthSetup.exe" --uninstall' $0
  ${If} ${Errors}
    MessageBox MB_OK|MB_ICONSTOP "アンインストールの画面を起動できませんでした。"
    StrCpy $0 2
  ${EndIf}
  SetErrorLevel $0
FunctionEnd

Function un.onInit
  ; 目印の無いフォルダは消さない
  ${IfNot} ${FileExists} "$INSTDIR\${MARKER}"
    MessageBox MB_OK|MB_ICONSTOP "$INSTDIR は ShadowDepth のインストール先ではないため、削除を中止します。" /SD IDOK
    SetErrorLevel 4
    Abort
  ${EndIf}
  ${IfNot} ${Silent}
    Call un.RunWizard
    Quit
  ${EndIf}
  Call un.WaitForAppToClose
  Call un.ProtectOutput
FunctionEnd

; ショートカットは、このインストール先を指しているものだけ消す（別の場所の ShadowDepth のものは残す）
Function un.DeleteOwnShortcut
  Exch $0 ; ショートカットのパス
  ${If} ${FileExists} "$0"
    System::Call 'kernel32::SetEnvironmentVariableW(w "AF_LINK", w r0)'
    System::Call 'kernel32::SetEnvironmentVariableW(w "AF_DIR", w "$INSTDIR")'
    nsExec::Exec '"${POWERSHELL}" -NoProfile -NonInteractive -Command "$$s = (New-Object -ComObject WScript.Shell).CreateShortcut($$env:AF_LINK); if (($$s.Arguments + $$s.TargetPath).IndexOf($$env:AF_DIR + [char]92, [StringComparison]::OrdinalIgnoreCase) -ge 0) { exit 0 } else { exit 1 }"'
    Pop $1
    ${If} $1 == 0
      Delete "$0"
    ${EndIf}
  ${EndIf}
  Pop $0
FunctionEnd

!macro DeleteOwnShortcut PATH
  Push "${PATH}"
  Call un.DeleteOwnShortcut
!macroend

Section "Uninstall"
  !insertmacro DeleteOwnShortcut "$DESKTOP\ShadowDepth.lnk"
  !insertmacro DeleteOwnShortcut "$SMPROGRAMS\ShadowDepth.lnk"
  !insertmacro DeleteOwnShortcut "${REPAIR_LINK}"

  ; このインストーラと install.ps1 が作ったものだけを消す。書き出した画像（out があれば）は残す
  RMDir /r "$INSTDIR\.venv"
  RMDir /r "$INSTDIR\cache"
  RMDir /r "$INSTDIR\shadowdepth"
  RMDir /r "$INSTDIR\installer"
  Delete "$INSTDIR\ShadowDepth.lnk"
  Delete "$INSTDIR\install.ps1"
  Delete "$INSTDIR\install.cmd"
  Delete "$INSTDIR\requirements.txt"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\AGENTS.md"
  Delete "$INSTDIR\LICENSE"
  Delete "$INSTDIR\${MARKER}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
SectionEnd
