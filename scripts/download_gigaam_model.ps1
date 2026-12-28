param(
    [string]$ModelsDir = $(if ($env:VOICEBRIDGE_MODELS_DIR) { $env:VOICEBRIDGE_MODELS_DIR } else { Join-Path (Split-Path -Parent $PSScriptRoot) "models" }),
    [string]$ModelName = "gigaam-v4-e2e-rnnt",
    [string]$Quantization = "int8"
)

$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $ModelsDir | Out-Null

$targetDir = Join-Path $ModelsDir $ModelName
$py = Join-Path (Split-Path -Parent $PSScriptRoot) ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

Write-Host "Скачиваю модель $ModelName ($Quantization) в $targetDir ..." -ForegroundColor Cyan

$code = @'
import sys
from pathlib import Path
from onnx_asr.loader import create_asr_resolver

model_name = sys.argv[1]
target_dir = Path(sys.argv[2])
quantization = sys.argv[3] or None

resolver = create_asr_resolver(model_name, local_dir=target_dir, offline=False)
files = resolver.resolve_model(quantization=quantization)
total_bytes = sum(p.stat().st_size for p in files.values() if p.is_file())
print(f"OK: {model_name} ({quantization}) -> {target_dir}")
for role, path in sorted(files.items()):
    mb = path.stat().st_size / (1024 * 1024)
    print(f"  {role}: {path.name} ({mb:.1f} MB)")
print(f"Total: {total_bytes / (1024 * 1024):.1f} MB")
'@

$code | & $py -X utf8 - $ModelName $targetDir $Quantization
if ($LASTEXITCODE -ne 0) {
    throw "Ошибка загрузки модели $ModelName ($Quantization)"
}

Write-Host "Готово: $targetDir" -ForegroundColor Green
