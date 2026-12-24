param(
    [string]$Url = 'https://huggingface.co/tencent/HY-MT1.5-1.8B-GGUF/resolve/main/HY-MT1.5-1.8B-Q8_0.gguf',
    [string]$OutFile = (Join-Path (Split-Path -Parent $PSScriptRoot) 'models\HY-MT1.5-1.8B-Q8_0.gguf')
)

$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $OutFile
New-Item -ItemType Directory -Force -Path $dir | Out-Null

Write-Host "Downloading Tencent HY-MT1.5-1.8B-Q8_0 (~1.78 GiB)..." -ForegroundColor Cyan
Write-Host "  From: $Url"
Write-Host "  To  : $OutFile"

curl.exe -L -C - --retry 5 --retry-delay 3 -o $OutFile $Url
if ($LASTEXITCODE -ne 0) {
    throw "Download failed with exit code $LASTEXITCODE"
}

$item = Get-Item -LiteralPath $OutFile
Write-Host ("Done: {0} ({1:N2} GiB)" -f $item.FullName, ($item.Length / 1GB)) -ForegroundColor Green
