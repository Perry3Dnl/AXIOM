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
cl /nologo /std:c11 /O2 /W4 /WX /D_CRT_SECURE_NO_WARNINGS /I..\axiom_memory axiom_runtime.c axiom_vm2.c axiom_num.c axiom_trace.c axiom_net.c axiom_dhmp.c axiom_dhmp_carrier.c axiom_dhmp_session.c console_host.c ..\axiom_memory\axiom_memory.c /Fe:WindowsAdapter.exe /link /SUBSYSTEM:CONSOLE bcrypt.lib ws2_32.lib
exit /b %errorlevel%
