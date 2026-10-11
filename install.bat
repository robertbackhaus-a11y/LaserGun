@echo off
rem Copyright (C) 2026 Christian Holz - SPDX-License-Identifier: GPL-3.0-or-later
setlocal
cd /d "%~dp0"
title LaserGun Installer
echo == LaserGun Installer - Windows ==
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
echo.
pause
