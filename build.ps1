# Build RozetkaStudio.exe (single file) into dist\. Used locally and in GitHub Actions.
# ASCII only: Windows PowerShell 5.1 reads BOM-less files in the ANSI code page.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not $env:CI) {
    if (-not (Test-Path .venv)) { python -m venv .venv }
    $py = ".\.venv\Scripts\python.exe"
} else {
    $py = "python"
}
& $py -m pip install --quiet --upgrade pip
& $py -m pip install --quiet -r requirements-dev.txt

& $py -m PyInstaller --noconfirm --clean --onefile --console `
    --name RozetkaStudio `
    --icon "$PSScriptRoot\studio\web\icon.ico" `
    --add-data "$PSScriptRoot\studio\web;studio\web" `
    --add-data "$PSScriptRoot\studio\lookup.ps1;studio" `
    --distpath dist --workpath build --specpath build `
    run.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$hash = (Get-FileHash dist\RozetkaStudio.exe -Algorithm SHA256).Hash.ToLower()
"$hash  RozetkaStudio.exe" | Out-File -Encoding ascii dist\RozetkaStudio.exe.sha256
Write-Host "Done: dist\RozetkaStudio.exe  sha256=$hash"
