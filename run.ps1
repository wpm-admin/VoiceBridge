$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Py = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $Py)) {
    throw "Virtualenv not found at $Py. Run: python -m venv .venv"
}
Set-Location $Root
& $Py -m voicebridge @args
