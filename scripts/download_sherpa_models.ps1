param(
    [string]$ModelsDir = $(if ($env:VOICEBRIDGE_MODELS_DIR) { $env:VOICEBRIDGE_MODELS_DIR } else { Join-Path (Split-Path -Parent $PSScriptRoot) "models" }),
    [switch]$IncludeWhisper = $true,
    [switch]$IncludeParakeet = $true
)

$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $ModelsDir | Out-Null

$downloads = @()
if ($IncludeParakeet) {
    $downloads += @{
        Name = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
        File = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8.tar.bz2"
        Url  = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8.tar.bz2"
    }
}
if ($IncludeWhisper) {
    $downloads += @{
        Name = "sherpa-onnx-whisper-turbo"
        File = "sherpa-onnx-whisper-turbo.tar.bz2"
        Url  = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-turbo.tar.bz2"
    }
}

foreach ($item in $downloads) {
    $targetDir = Join-Path $ModelsDir $item.Name
    if (Test-Path $targetDir) {
        Write-Host "Уже скачано: $targetDir" -ForegroundColor Green
        continue
    }
    $archive = Join-Path $ModelsDir $item.File
    Write-Host "Скачиваю $($item.File)..." -ForegroundColor Cyan
    curl.exe -L --fail --retry 3 -o $archive $item.Url
    if ($LASTEXITCODE -ne 0) {
        throw "Ошибка загрузки: $($item.Url)"
    }
    Write-Host "Распаковываю $($item.File)..." -ForegroundColor Cyan
    $py = Join-Path (Split-Path -Parent $PSScriptRoot) ".venv\Scripts\python.exe"
    if (-not (Test-Path $py)) { $py = "python" }
    & $py -c "import sys, tarfile; tf = tarfile.open(sys.argv[1], 'r:bz2'); tf.extractall(sys.argv[2], filter='data'); tf.close()" $archive $ModelsDir
    if ($LASTEXITCODE -ne 0) {
        throw "Ошибка распаковки: $archive"
    }
    Remove-Item $archive -Force
    Write-Host "Готово: $targetDir" -ForegroundColor Green
}
