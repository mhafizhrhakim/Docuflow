[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$Python = Get-Command python -ErrorAction Stop

& $Python.Source -c "import sys; raise SystemExit(0 if sys.prefix != sys.base_prefix else 1)"
if ($LASTEXITCODE -ne 0) {
    throw "Activate the DocuFlow .venv first, then rerun this script."
}

Write-Host "Installing Spylls into the active Python environment..." -ForegroundColor Cyan
& $Python.Source -m pip install "spylls==0.1.7"
if ($LASTEXITCODE -ne 0) {
    throw "Spylls installation failed. Make sure the intended DocuFlow .venv is activated and internet is available."
}

$DictionaryInstaller = Join-Path $PSScriptRoot "install-hunspell-dictionaries.ps1"
if (-not (Test-Path -LiteralPath $DictionaryInstaller)) {
    throw "Dictionary installer was not found: $DictionaryInstaller"
}

Write-Host "Downloading and verifying offline Hunspell dictionaries..." -ForegroundColor Cyan
& $DictionaryInstaller
if (-not $?) {
    throw "Hunspell dictionary setup failed. Review the installer output above."
}

Write-Host "`nPhase 6 Hunspell setup completed." -ForegroundColor Green
Write-Host "Restart the DocuFlow backend before testing correction suggestions."
