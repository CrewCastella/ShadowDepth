; ShadowDepth の .exe インストーラ（NSIS 3）。installer\build.ps1 で作る。
;
; PyTorch は GPU ごとに違って大きいので同梱しない。アプリのファイルを置いてから install.ps1 を実行し、
; この PC に合うものをダウンロードする。管理者権限は使わず、ユーザーごとに入れる。
;
; 引数: /S（画面を出さない） /NODESKTOP（デスクトップにショートカットを作らない）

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
ShowInstDetails show

VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1041 "ProductName" "${NAME}"
VIAddVersionKey /LANG=1041 "FileDescription" "${NAME} セットアップ"
VIAddVersionKey /LANG=1041 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1041 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1041 "LegalCopyright" "${NAME} contributors"

!define MUI_ICON "..\shadowdepth\shadowdepth.ico"
!define MUI_UNICON "..\shadowdepth\shadowdepth.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "ShadowDepth をこの PC にインストールします。$\r$\n$\r$\n\
途中で黒いウィンドウが開き、この PC の GPU に合う部品（PyTorch）と深度推定のモデルを\
ダウンロードします。数 GB の通信と空き容量が必要で、時間がかかります。$\r$\n$\r$\n\
黒いウィンドウは、終わるまで閉じないでください。"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchApp
!define MUI_FINISHPAGE_RUN_TEXT "ShadowDepth を起動する"

!insertmacro MUI_PAGE_WELCOME
!if /FileExists "..\LICENSE"
  !insertmacro MUI_PAGE_LICENSE "..\LICENSE"
!endif
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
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
  ; 失敗したときに理由を読めるように、画面があるときは黒いウィンドウを閉じずに待つ
  StrCpy $2 ""
  ${IfNot} ${Silent}
    StrCpy $2 "-PauseOnError"
  ${EndIf}
  CreateShortcut "${REPAIR_LINK}" "$INSTDIR\install.cmd" "$1" "$INSTDIR\shadowdepth\shadowdepth.ico"

  DetailPrint "黒いウィンドウで必要な部品を導入しています。終わるまでお待ちください…"
  ExecWait '"${POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\install.ps1" $1 $2' $0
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

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecMain} "アプリ本体と、この PC の GPU に合う部品を入れます。"
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} "スタートメニューに加えて、デスクトップにもショートカットを作ります。"
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Function .onInit
  Call WaitForAppToClose
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/NODESKTOP" $1
  ${IfNot} ${Errors}
    SectionSetFlags ${SecDesktop} 0
  ${EndIf}
FunctionEnd

Function LaunchApp
  ExecShell "" "$INSTDIR\ShadowDepth.lnk"
FunctionEnd

Function un.onInit
  ; 目印の無いフォルダは消さない
  ${IfNot} ${FileExists} "$INSTDIR\${MARKER}"
    MessageBox MB_OK|MB_ICONSTOP "$INSTDIR は ShadowDepth のインストール先ではないため、削除を中止します。" /SD IDOK
    SetErrorLevel 4
    Abort
  ${EndIf}
  Call un.WaitForAppToClose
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
  Delete "$INSTDIR\LICENSE"
  Delete "$INSTDIR\${MARKER}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
SectionEnd
