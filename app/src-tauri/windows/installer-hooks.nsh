; Arbor iCloud installer hooks (tauri.conf.json: bundle.windows.nsis.installerHooks).
;
; Why: before installing, Tauri's installer asks Windows' Restart Manager which programs have
; "Arbor iCloud.exe" open, and gives up ("Insufficient permissions to close Arbor iCloud") if any
; of them can't be closed. Antivirus does exactly that: McAfee's firewall service opens the app's
; file while the app is online (as it is right after downloading an update) and keeps it for a few
; seconds after the app closes. Windows won't let an installer close a protected service, so the
; update stopped. (Arbor's own installer logs the same McAfee hold and carries on.)
;
; What: just before that check, close Arbor iCloud itself if it's still open (this user's copy
; only), then wait up to 60 seconds for other programs to let go of the file. Then Tauri's normal
; check runs, and finds nothing in the way.

!define /ifndef ARBOR_ERROR_MORE_DATA 234

!macro ArborLetGoOfAppFile
  !define ArborID ${__LINE__}

  nsis_tauri_utils::FindProcessCurrentUser "${MAINBINARYNAME}.exe"
  Pop $0
  ${If} $0 = 0
    DetailPrint "Closing ${PRODUCTNAME}..."
    nsis_tauri_utils::KillProcessCurrentUser "${MAINBINARYNAME}.exe"
    Pop $0
    Sleep 1000
  ${EndIf}

  StrCpy $9 0
  arbor_check_${ArborID}:
    StrCpy $8 0 ; 1 when some program still has the file open
    System::Call 'RSTRTMGR::RmStartSession(*i .r6, i 0, w .r7) i .r0'
    ${If} $0 = 0
      System::Call 'RSTRTMGR::RmRegisterResources(i r6, i 1, *w "$INSTDIR\${MAINBINARYNAME}.exe", i 0, p 0, i 0, p 0) i .r0'
      ${If} $0 = 0
        System::Call 'RSTRTMGR::RmGetList(i r6, *i .r1, *i 0, p 0, *i .r3) i .r0'
        ${If} $0 = ${ARBOR_ERROR_MORE_DATA}
          StrCpy $8 1
        ${EndIf}
      ${EndIf}
      System::Call 'RSTRTMGR::RmEndSession(i r6)'
    ${EndIf}
    ${If} $8 = 1
    ${AndIf} $9 < 60
      ${If} $9 = 0
        DetailPrint "Waiting for other programs (such as antivirus) to let go of ${PRODUCTNAME}..."
      ${EndIf}
      IntOp $9 $9 + 1
      Sleep 1000
      Goto arbor_check_${ArborID}
    ${EndIf}

  !undef ArborID
!macroend

!macro NSIS_HOOK_PREINSTALL
  !insertmacro ArborLetGoOfAppFile
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  !insertmacro ArborLetGoOfAppFile
!macroend
