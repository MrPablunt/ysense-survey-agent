@echo off
setlocal
title Agente ySense - consola
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo El entorno virtual no existe. Ejecuta INICIAR.bat primero.
    pause
    exit /b 1
)

if "%~1"=="" (
    echo.
    echo Uso: CONSOLA.bat ^<url-de-encuesta^> [ruta-de-persona.json]
    echo.
    echo Ejemplo: CONSOLA.bat https://www.ysense.com/survey/abc123
    echo.
    pause
    exit /b 1
)

set "URL=%~1"
set "PERSONA=%~2"

if "%PERSONA%"=="" (
    .venv\Scripts\python.exe -m app.cli "%URL%"
) else (
    .venv\Scripts\python.exe -m app.cli "%URL%" --persona "%PERSONA%"
)

echo.
pause
