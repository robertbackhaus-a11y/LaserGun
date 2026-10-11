# Copyright (C) 2026 Christian Holz - SPDX-License-Identifier: GPL-3.0-or-later
# LaserGun Installer - Windows (Bootstrap: Python pruefen/installieren, dann installer.py)
param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
Write-Host ("Plattform: Windows {0} ({1})" -f [Environment]::OSVersion.Version, $env:PROCESSOR_ARCHITECTURE)

function Find-Python {
    $cands = @('py|-3', 'python',
        "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe")
    foreach ($c in $cands) {
        $parts = [string[]]($c -split '\|')
        $exe = $parts[0]
        $pre = @($parts | Select-Object -Skip 1)
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        try {
            $p = & $exe @pre -c "import sys, struct; ok = sys.version_info >= (3, 9) and struct.calcsize('P') == 8; print(sys.executable if ok else '')" 2>$null
            if ($LASTEXITCODE -eq 0 -and $p -and "$p".Trim()) { return "$p".Trim() }
        } catch { }
    }
    return $null
}

$py = Find-Python
if (-not $py) {
    Write-Host "-> Python 3.9+ (64-bit) nicht gefunden."
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Write-Host "-> Installiere Python 3.12 ueber winget (Benutzer-Installation) ..."
        winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
        $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
        $py = Find-Python
    }
    if (-not $py) {
        Write-Host "Python konnte nicht automatisch installiert werden."
        Write-Host "Bitte Python 3.12 (64-bit) von https://www.python.org/downloads/windows/ installieren"
        Write-Host "(Haken bei 'Add python.exe to PATH') und install.bat erneut starten."
        Start-Process "https://www.python.org/downloads/windows/"
        exit 1
    }
}
Write-Host "Python: $py"
& $py installer.py @Rest
exit $LASTEXITCODE
