#requires -Version 5.1
<#
Builds ExifFold Organizer release artifacts:
  dist\ExifFold.exe                       single-file portable exe (PyInstaller)
  dist\ExifFold-<ver>-portable\           portable folder (exe + portable.txt + README.txt)
  dist\ExifFold-<ver>-portable.zip        zipped portable folder
  dist\ExifFold-<ver>-Setup.exe           installer (Inno Setup; per-user, no admin)

Prerequisites:
  pip install -r requirements-build.txt   (PyInstaller)
  Inno Setup 7 or 6 (ISCC.exe) - optional; installer step is skipped if missing.
#>
param(
    [switch]$SkipInstaller,
    [string]$InnoSetupCompiler = ""
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$initText = Get-Content (Join-Path $Root "exiffold\__init__.py") -Raw
$m = [regex]::Match($initText, '__version__\s*=\s*"([^"]+)"')
if (-not $m.Success) { throw "Could not read __version__ from exiffold\__init__.py" }
$version = $m.Groups[1].Value
Write-Host "=== Building ExifFold Organizer $version ==="

python -m PyInstaller --noconfirm --clean packaging\exiffold.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

# ---- portable folder + zip
$portableName = "ExifFold-$version-portable"
$portableDir = Join-Path $Root "dist\$portableName"
$stageDir = $portableDir
$folderBusy = $false
if (Test-Path $portableDir) {
    try {
        Remove-Item $portableDir -Recurse -Force -ErrorAction Stop
    } catch {
        # e.g. the portable exe is currently running from that folder
        $folderBusy = $true
        $stageDir = Join-Path $env:TEMP ("exiffold-portable-stage-" + [guid]::NewGuid().ToString("N"))
        Write-Warning "Portable folder is in use (close the running ExifFold.exe to refresh it); building the zip from a temporary folder."
    }
}
New-Item -ItemType Directory -Path $stageDir -Force | Out-Null
Copy-Item "dist\ExifFold.exe" (Join-Path $stageDir "ExifFold.exe") -Force
Set-Content -Path (Join-Path $stageDir "portable.txt") -Encoding ASCII -Value "Portable mode marker: keep next to ExifFold.exe. Data is stored in ExifFoldData beside the exe."
Copy-Item "packaging\PORTABLE_README.txt" (Join-Path $stageDir "README.txt") -Force
$zipPath = Join-Path $Root "dist\$portableName.zip"
if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
Compress-Archive -Path (Join-Path $stageDir "*") -DestinationPath $zipPath
if ($folderBusy) {
    Remove-Item $stageDir -Recurse -Force -ErrorAction SilentlyContinue
} else {
    Write-Host "Portable folder : $portableDir"
}
Write-Host "Portable zip    : $zipPath"

if ($SkipInstaller) { Write-Host "Installer skipped (-SkipInstaller)."; exit 0 }

# ---- installer (Inno Setup)
$iscc = $InnoSetupCompiler
if (-not $iscc) {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 7\ISCC.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
        "C:\Program Files\Inno Setup 7\ISCC.exe",
        "C:\Program Files (x86)\Inno Setup 7\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe",
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    )
    $iscc = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $iscc) {
        $cmd = Get-Command iscc -ErrorAction SilentlyContinue
        if ($cmd) { $iscc = $cmd.Source }
    }
}
if ($iscc -and (Test-Path $iscc)) {
    & $iscc "/DMyAppVersion=$version" "packaging\installer.iss"
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup compiler failed" }
    Write-Host "Installer       : dist\ExifFold-$version-Setup.exe"
} else {
    Write-Warning "ISCC.exe (Inno Setup) not found - installer skipped. Install Inno Setup or pass -InnoSetupCompiler <path>."
}
