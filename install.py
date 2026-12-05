"""One-time setup: virtualenv, dependencies and the Playwright browser.

Run through INICIAR.bat; it is safe to re-run.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_DIR = ROOT / ".venv"
REQUIREMENTS = ROOT / "requirements.txt"


def run(command: list[str], label: str) -> int:
    print(f"\n>>> {label}")
    print("    " + " ".join(command))
    result = subprocess.run(command, cwd=str(ROOT))
    if result.returncode != 0:
        print(f"\n[ERROR] Fallo: {label}")
    return result.returncode


def venv_python() -> Path:
    if os_name() == "nt":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def os_name() -> str:
    import os

    return os.name


def chrome_installed() -> bool:
    """True when a real Chrome is available, so Chromium does not need downloading."""
    import os
    import shutil

    if shutil.which("google-chrome") or shutil.which("chrome") or shutil.which("google-chrome-stable"):
        return True
    if os.name != "nt":
        return False
    local = os.environ.get("LOCALAPPDATA", "")
    program_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    program_files_x86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
    candidates = [
        Path(local) / "Google/Chrome/Application/chrome.exe",
        Path(program_files) / "Google/Chrome/Application/chrome.exe",
        Path(program_files_x86) / "Google/Chrome/Application/chrome.exe",
    ]
    return any(path.exists() for path in candidates)


def main() -> int:
    parser = argparse.ArgumentParser(description="Instala todo lo necesario")
    parser.add_argument("--skip-browser", action="store_true")
    parser.add_argument("--no-pause", action="store_true", help="no espera ENTER al terminar")
    args = parser.parse_args()

    print("=" * 58)
    print("  Agente ySense - instalacion")
    print("=" * 58)

    if not VENV_DIR.exists():
        print(f"\nCreando entorno virtual en {VENV_DIR}")
        venv.EnvBuilder(with_pip=True, clear=False).create(VENV_DIR)
    else:
        print(f"\nEntorno virtual ya existe: {VENV_DIR}")

    python = venv_python()
    if not python.exists():
        print(f"[ERROR] No se encontro el interprete en {python}")
        return 1

    if run([str(python), "-m", "pip", "install", "--upgrade", "pip", "--quiet"], "Actualizando pip") != 0:
        return 1

    if run(
        [str(python), "-m", "pip", "install", "-r", str(REQUIREMENTS), "--quiet"],
        "Instalando dependencias",
    ) != 0:
        return 1

    if not args.skip_browser:
        if chrome_installed():
            print("\nChrome ya esta instalado: se usara ese (no hace falta descargar Chromium).")
        else:
            code = run(
                [str(python), "-m", "playwright", "install", "chromium"],
                "Descargando el navegador Chromium",
            )
            if code != 0:
                print("\n[AVISO] No se pudo descargar Chromium. Si tienes Chrome instalado, el agente lo usara igual.")

    print("\n" + "=" * 58)
    print("  Instalacion completa")
    print("=" * 58)
    if not args.no_pause:
        print("\nPresiona ENTER para abrir la aplicacion...")
        try:
            input()
        except (EOFError, KeyboardInterrupt):
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
