# Запуск CRM после входа в Windows: задание «AAE CRM» планировщика (T20, D-071).
# Сценарий ждёт Docker Desktop до 5 минут и поднимает службы. Журнал: data\start.log без секретов.
$ErrorActionPreference = 'Continue'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Log = Join-Path $Root 'data\start.log'
New-Item -ItemType Directory -Force -Path (Split-Path $Log) | Out-Null

function Note([string]$Text) {
    Add-Content -LiteralPath $Log -Value ("{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $Text) -Encoding UTF8
}

$deadline = (Get-Date).AddMinutes(5)
do {
    & docker info --format '{{.ServerVersion}}' *> $null
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Seconds 10
} while ((Get-Date) -lt $deadline)
if ($LASTEXITCODE -ne 0) { Note 'Docker Desktop не ответил за 5 минут. CRM не запущена.'; exit 1 }

Push-Location $Root
try {
    & docker compose up -d *> $null
    if ($LASTEXITCODE -eq 0) { Note 'CRM запущена.' } else { Note "docker compose up: код $LASTEXITCODE" }
    exit $LASTEXITCODE
} finally { Pop-Location }
