@echo off
setlocal
title Agente ySense - instalador
cd /d "%~dp0"

echo ==========================================================
echo   Agente ySense - instalacion automatica
echo ==========================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] No se encontro Python en este equipo.
    echo.
    echo Descarga Python 3.12 desde https://www.python.org/downloads/
    echo Durante la instalacion marca "Add python.exe to PATH".
    echo.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/2] Creando entorno virtual e instalando dependencias...
    echo       esto puede tardar unos minutos la primera vez.
    echo.
    python install.py --no-pause
    if errorlevel 1 (
        echo.
        echo [ERROR] La instalacion fallo. Revisa el mensaje de arriba.
        pause
        exit /b 1
    )
) else (
    echo [1/2] Entorno virtual ya existe, actualizando dependencias...
    .venv\Scripts\python.exe -m pip install -r requirements.txt --quiet
    if errorlevel 1 (
        echo [ERROR] No se pudieron actualizar las dependencias.
        pause
        exit /b 1
    )
)

echo.
echo [2/2] Abriendo la aplicacion...
echo.
start "" ".venv\Scripts\pythonw.exe" "%~dp0app\gui.py"
exit /b 0
