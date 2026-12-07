@echo off
setlocal
cd /d "%~dp0"
where cl >nul 2>nul
if errorlevel 1 (
  echo Open an x64 Native Tools Command Prompt for Visual Studio first.
  exit /b 1
)
if /I not "%VSCMD_ARG_TGT_ARCH%"=="x64" (
  echo This prototype build targets x64. Use the x64 Native Tools prompt.
  exit /b 1
)
cl /nologo /std:c11 /O2 /W4 /WX /D_CRT_SECURE_NO_WARNINGS /I..\axiom_memory axiom_runtime.c axiom_vm2.c axiom_num.c axiom_trace.c axiom_net.c axiom_web.c axiom_dhmp_msg.c axiom_crypto.c axiom_dhmp_psk.c axiom_dhmp_handshake.c axiom_dhmp.c axiom_dhmp_carrier.c axiom_dhmp_session.c axiom_dhmp_mailbox.c console_host.c ..\axiom_memory\axiom_memory.c /Fe:WindowsAdapter.exe /link /SUBSYSTEM:CONSOLE bcrypt.lib ws2_32.lib winhttp.lib
if errorlevel 1 exit /b %errorlevel%
cl /nologo /std:c11 /O2 /W4 /WX /D_CRT_SECURE_NO_WARNINGS axiom_dhmp.c axiom_dhmp_mailbox.c dhmp_mailbox.c /Fe:dhmp_mailbox.exe /link /SUBSYSTEM:CONSOLE
exit /b %errorlevel%
