; Arbor iCloud installer hooks (tauri.conf.json: bundle.windows.nsis.installerHooks).
;
; Why: before installing, Tauri's installer asks Windows' Restart Manager which programs have
; "Arbor iCloud.exe" open, and gives up ("Insufficient permissions to close Arbor iCloud") if any
; of them can't be closed. Antivirus and Windows services do exactly that: McAfee's firewall
; service and Windows' InventorySvc open the app's file while it's online and can keep it open for
; well over a minute after it closes. Windows won't let an installer close a protected service.
; Waiting for them (0.2.1) wasn't reliable.
;
; What: close this user's Arbor iCloud and its backend, then move the old program file aside
; (Windows allows renaming a file those services have open). Nothing then holds the path Tauri
; checks, so the install carries on. The old file is deleted right away when possible, otherwise
; after the install or the next time the app starts.

!macro ArborCloseApp
  nsis_tauri_utils::FindProcessCurrentUser "${MAINBINARYNAME}.exe"
  Pop $0
  ${If} $0 = 0
    DetailPrint "Closing ${PRODUCTNAME}..."
    nsis_tauri_utils::KillProcessCurrentUser "${MAINBINARYNAME}.exe"
    Pop $0
    Sleep 1000
  ${EndIf}
  nsis_tauri_utils::FindProcessCurrentUser "arbor-backend.exe"
  Pop $0
  ${If} $0 = 0
    nsis_tauri_utils::KillProcessCurrentUser "arbor-backend.exe"
    Pop $0
    Sleep 500
  ${EndIf}
!macroend

!macro ArborMoveOldAppAside
  !define ArborID ${__LINE__}
  IfFileExists "$INSTDIR\${MAINBINARYNAME}.exe" 0 arbor_done_${ArborID}
  Delete "$INSTDIR\${MAINBINARYNAME}.exe.old"
  StrCpy $9 0
  arbor_try_${ArborID}:
    ClearErrors
    Rename "$INSTDIR\${MAINBINARYNAME}.exe" "$INSTDIR\${MAINBINARYNAME}.exe.old"
    ${If} ${Errors}
    ${AndIf} $9 < 30
      IntOp $9 $9 + 1
      Sleep 1000
      Goto arbor_try_${ArborID}
    ${EndIf}
  ; Best effort: delete it now; if something still has it open, it goes later.
  Delete "$INSTDIR\${MAINBINARYNAME}.exe.old"
  arbor_done_${ArborID}:
  !undef ArborID
!macroend

!macro NSIS_HOOK_PREINSTALL
  !insertmacro ArborCloseApp
  !insertmacro ArborMoveOldAppAside
!macroend

!macro NSIS_HOOK_POSTINSTALL
  Delete "$INSTDIR\${MAINBINARYNAME}.exe.old"
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  !insertmacro ArborCloseApp
  !insertmacro ArborMoveOldAppAside
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  Delete "$INSTDIR\${MAINBINARYNAME}.exe.old"
!macroend
