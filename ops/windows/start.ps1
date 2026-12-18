# Запуск CRM после входа в Windows: задание «AAE CRM» планировщика (T20, D-071).
# Сценарий убирает залипший сокет Docker (T53), запускает закрытый Docker Desktop, ждёт его до 5 минут
# и поднимает службы. Журнал: data\start.log без секретов.
$ErrorActionPreference = 'Continue'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Log = Join-Path $Root 'data\start.log'
New-Item -ItemType Directory -Force -Path (Split-Path $Log) | Out-Null

function Note([string]$Text) {
    Add-Content -LiteralPath $Log -Value ("{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $Text) -Encoding UTF8
}

# Сокет секретов Docker с прошлой загрузки: Docker Desktop закрывается и не стартует (T46, T53).
# Сокет нынешней загрузки держит запущенный Docker: его не трогаем.
Import-Module (Join-Path $PSScriptRoot 'AaeCrm.psm1') -Force
$sock = Join-Path $env:LOCALAPPDATA 'docker-secrets-engine\engine.sock'
$boot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime
if (Test-StaleFile -Path $sock -Boot $boot) {
    try {
        Remove-Item -LiteralPath $sock -Force -ErrorAction Stop
        Note 'Удалён engine.sock прошлой загрузки Windows (T53).'
    } catch { Note "engine.sock прошлой загрузки не удалён: $($_.Exception.Message)" }
}
& docker info --format '{{.ServerVersion}}' *> $null
$desktop = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
if ($LASTEXITCODE -ne 0 -and -not (Get-Process -Name 'Docker Desktop' -ErrorAction SilentlyContinue) -and
    (Test-Path -LiteralPath $desktop)) {
    Start-Process -FilePath $desktop
    Note 'Docker Desktop не был запущен: запускаю.'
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
