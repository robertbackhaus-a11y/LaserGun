#!/bin/sh
# Copyright (C) 2026 Christian Holz – SPDX-License-Identifier: GPL-3.0-or-later
# LaserGun Installer – macOS / Linux
# Aufruf im Terminal:  sh install.sh      (Optionen: siehe  python3 installer.py --help)
set -e
cd "$(dirname "$0")"
OS=$(uname -s)
echo "== LaserGun Installer – Plattform: $OS $(uname -m) =="

py_ok() {
  command -v python3 >/dev/null 2>&1 && \
  python3 -c 'import sys, venv, ensurepip; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1
}

case "$OS" in
  Darwin)
    if ! py_ok; then
      if command -v brew >/dev/null 2>&1; then
        echo "-> Python 3 fehlt – installiere über Homebrew …"
        brew install python
      else
        echo "-> Python 3 fehlt. Installiere Xcode Command Line Tools (Dialog bestätigen) …"
        xcode-select --install 2>/dev/null || true
        echo "   Nach Abschluss der Installation 'sh install.sh' erneut starten."
        exit 1
      fi
    fi ;;
  Linux)
    if ! py_ok; then
      echo "-> Python 3 / venv fehlt – installiere über Paketverwaltung (sudo) …"
      SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"
      if command -v apt-get >/dev/null 2>&1; then
        $SUDO apt-get update && $SUDO apt-get install -y python3 python3-venv python3-pip
      elif command -v dnf >/dev/null 2>&1; then
        $SUDO dnf install -y python3 python3-pip
      elif command -v pacman >/dev/null 2>&1; then
        $SUDO pacman -S --noconfirm --needed python python-pip
      elif command -v zypper >/dev/null 2>&1; then
        $SUDO zypper --non-interactive install python3 python3-pip
      else
        echo "Keine bekannte Paketverwaltung. Bitte Python >= 3.9 mit venv installieren."; exit 1
      fi
    fi ;;
  *)
    echo "Nicht unterstützt: $OS – unter Windows install.bat verwenden."; exit 1 ;;
esac

exec python3 installer.py "$@"
