<#
.SYNOPSIS
    Compatibilidad: genera la version portable de imageWatcher en Windows.

.DESCRIPTION
    Este script se conserva por compatibilidad. El empaquetado completo
    (portable + instalador NSIS) esta en build_windows.ps1.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File packaging\windows\build_exe.ps1
#>
param(
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
& (Join-Path $Here "build_windows.ps1") -Python $Python -SkipInstaller
