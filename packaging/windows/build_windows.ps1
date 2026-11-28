<#
.SYNOPSIS
    Genera la version portable y el instalador de imageWatcher para Windows.

.DESCRIPTION
    Compila una distribucion onedir con PyInstaller, la empaqueta en un ZIP
    portable y, si NSIS esta disponible, crea un instalador .exe.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File packaging\windows\build_windows.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File packaging\windows\build_windows.ps1 -SkipInstaller
#>
param(
    [string]$Python = "python",
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = Resolve-Path (Join-Path $Here "..\..")
Set-Location $Root

$Version = (& $Python -c "from imagewatcher import __version__; print(__version__)").Trim()
if (-not $Version) {
    throw "No se pudo obtener la version desde imagewatcher/__init__.py"
}

Write-Host "==> imageWatcher $Version para Windows" -ForegroundColor Cyan
Write-Host "==> Comprobando dependencias de Python..." -ForegroundColor Cyan
& $Python -c "import sys; print(sys.version)"

$has_gi = $true
& $Python -c "import gi" 2>$null
if ($LASTEXITCODE -ne 0) {
    $has_gi = $false
    Write-Warning "No se encontro PyGObject (gi)."
    Write-Warning "El ejecutable se generara, pero no arrancara sin GTK3/PyGObject."
    Write-Warning "Usa MSYS2 o gvsbuild (ver packaging\windows\README.md)."
}

Write-Host "==> Instalando/actualizando PyInstaller y Pillow..." -ForegroundColor Cyan
& $Python -m pip install --upgrade pip pyinstaller pillow

$WorkWindows = Join-Path $Root "build\windows"
$DistWindows = Join-Path $Root "dist\windows"
$AppDir = Join-Path $DistWindows "imageWatcher"
if (Test-Path $DistWindows) {
    Remove-Item -Recurse -Force $DistWindows
}
New-Item -ItemType Directory -Force -Path $DistWindows | Out-Null
New-Item -ItemType Directory -Force -Path $WorkWindows | Out-Null

# ffmpeg.exe se incluye junto al ejecutable para la grabacion (gdigrab).
$Ffmpeg = $null
$cmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
if ($cmd) {
    $Ffmpeg = $cmd.Source
}
if (-not $Ffmpeg) {
    Write-Host "==> Buscando ffmpeg para empaquetar con imageio-ffmpeg..." -ForegroundColor Cyan
    try {
        & $Python -m pip install --upgrade imageio-ffmpeg
        $Ffmpeg = (& $Python -c "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())").Trim()
    } catch {
        Write-Warning "No se pudo obtener ffmpeg; la grabacion no estara disponible."
    }
}
if ($Ffmpeg -and (Test-Path $Ffmpeg)) {
    $BundledFfmpeg = Join-Path $WorkWindows "ffmpeg.exe"
    Copy-Item -Force $Ffmpeg $BundledFfmpeg
    $env:IMAGEWATCHER_FFMPEG = $BundledFfmpeg
    Write-Host "==> ffmpeg incluido: $Ffmpeg" -ForegroundColor Cyan
} else {
    Write-Warning "ffmpeg.exe no encontrado; el paquete no podra grabar video."
}

Write-Host "==> Compilando distribucion onedir con PyInstaller..." -ForegroundColor Cyan
& $Python -m PyInstaller --noconfirm --clean `
    --distpath $DistWindows `
    --workpath $WorkWindows `
    (Join-Path $Here "imagewatcher_dir.spec")

$Exe = Join-Path $AppDir "imageWatcher.exe"
if (-not (Test-Path $Exe)) {
    throw "No se genero $Exe"
}

# Documentacion junto al ejecutable portable.
Copy-Item (Join-Path $Root "README.md") (Join-Path $AppDir "README.md") -Force
Copy-Item (Join-Path $Here "README.md") (Join-Path $AppDir "README-windows.md") -Force

$PortableZip = Join-Path $Root "dist\imageWatcher-$Version-portable.zip"
if (Test-Path $PortableZip) {
    Remove-Item -Force $PortableZip
}
Write-Host "==> Creando ZIP portable..." -ForegroundColor Cyan
Compress-Archive -Path $AppDir -DestinationPath $PortableZip -CompressionLevel Optimal

if (-not $SkipInstaller) {
    $Nsis = Get-Command makensis -ErrorAction SilentlyContinue
    if (-not $Nsis) {
        Write-Warning "makensis no esta disponible; no se genero el instalador."
        Write-Warning "Instala NSIS (por ejemplo con MSYS2: pacman -S mingw-w64-x86_64-nsis)."
    } else {
        Write-Host "==> Generando instalador con NSIS..." -ForegroundColor Cyan
        Push-Location $Here
        try {
            & makensis /DVERSION=$Version "installer.nsi"
            if ($LASTEXITCODE -ne 0) {
                throw "NSIS termino con codigo $LASTEXITCODE"
            }
        } finally {
            Pop-Location
        }
    }
}

Write-Host "==> Resultados:" -ForegroundColor Green
Get-ChildItem (Join-Path $Root "dist") -Filter "imageWatcher-$Version*" |
    Select-Object Name, Length, LastWriteTime |
    Format-Table -AutoSize

if (-not $has_gi) {
    Write-Warning "Recuerda: sin GTK3 + PyGObject el ejecutable no arrancara en Windows."
}
