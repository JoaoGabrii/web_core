@echo off
title WebCore CRM Local
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0INICIAR_WEBCORE_CRM.ps1"
echo.
echo Pressione qualquer tecla para sair.
pause >nul
