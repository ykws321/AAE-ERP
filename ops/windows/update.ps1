<#
Обновление CRM на офисном ПК (T20, D-071). Запуск из папки системы:
  powershell -ExecutionPolicy Bypass -File ops\windows\update.ps1
  powershell -ExecutionPolicy Bypass -File ops\windows\update.ps1 -Bundle data\main.bundle

0. Проверяет место на диске: меньше 5 ГБ — обновление не начинается (D-246).
1. Спрашивает GitHub о новом коде, до 3 попыток. Связи нет — копия базы не тратится.
2. Делает резервную копию (служба backup, команда once) и ставит новый код: из GitHub или из
   файла пакета git (ключ -Bundle).
3. Дописывает в .env строки, которых нет у прежней установки (Get-EnvUpgrade), и переводит
   коннектор 1С этого ПК на HTTPS CRM (Update-ConnectorFiles, D-185).
4. Пересобирает и запускает CRM: docker compose up -d --build --wait.
Ошибка любого шага останавливает обновление. Работающая CRM остаётся прежней до шага 4.
#>
[CmdletBinding()]
param([string]$Bundle = '', [switch]$NoBackup)

$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
Import-Module (Join-Path $PSScriptRoot 'AaeCrm.psm1') -Force

Push-Location $Root
try {
    # Диск CRM и диск Docker Desktop: сборка на полном диске останавливает и работающую базу.
    $free = Get-FreeGb -Paths $Root, $env:LOCALAPPDATA
    if (-not (Test-UpdateRoom -FreeGb $free)) {
        throw ("На диске свободно {0:N1} ГБ, обновлению нужно 5 ГБ. CRM работает в прежней версии. Освободите место и запустите снова." -f $free)
    }
    if (-not $Bundle) {
        Write-Host '== Связь с GitHub'
        try { Invoke-Retry { Invoke-Native git @('fetch') } } catch {
            throw "Нет связи с GitHub. CRM работает в прежней версии. Проверьте интернет и запустите снова. $($_.Exception.Message)"
        }
    }
    if (-not $NoBackup) {
        Write-Host '== Резервная копия'
        Invoke-Native docker @('compose', 'run', '--rm', '-T', 'backup', 'once')
    }
    Write-Host '== Новый код'
    $before = (& git rev-parse --short HEAD)
    if ($Bundle) {
        $file = (Resolve-Path -LiteralPath $Bundle).Path
        Invoke-Native git @('bundle', 'verify', $file)
        Invoke-Native git @('pull', '--ff-only', $file, 'main')
    } else {
        Invoke-Native git @('merge', '--ff-only', '@{u}')
    }
    $after = (& git rev-parse --short HEAD)
    Write-Host "Версия: $before → $after"
    # Новые строки .env прежней установки (D-184). Модуль берём заново: git pull мог его обновить.
    Import-Module (Join-Path $PSScriptRoot 'AaeCrm.psm1') -Force
    $envPath = Join-Path $Root '.env'
    $extra = Get-EnvUpgrade -Values (Read-EnvFile -Path $envPath)
    foreach ($key in $extra.Keys) {
        $text = [IO.File]::ReadAllText($envPath)
        $line = "$key=$($extra[$key])`n"
        if ($text -and -not $text.EndsWith("`n")) { $line = "`n" + $line }
        [IO.File]::AppendAllText($envPath, $line, (New-Object Text.UTF8Encoding $false))
        Write-Host "Файл .env: добавлена строка $key."
    }
    # Коннектор 1С этого ПК — в CRM по HTTPS со своим корнем Caddy (D-185).
    $settings = Read-EnvFile -Path $envPath
    $ca = Join-Path $Root 'data\staff\crm-root.crt'
    if ($settings['CADDY_CERTS'] -ceq 'local_certs' -and (Test-Path -LiteralPath $ca)) {
        $port = if ($settings['HTTPS_PORT']) { [int]$settings['HTTPS_PORT'] } else { 443 }
        foreach ($name in @(Update-ConnectorFiles -Root $Root -HttpsPort $port -CaPath $ca)) {
            Write-Host "Файл data\$($name): коннектор 1С идёт в CRM по HTTPS."
        }
    }
    Write-Host '== Запуск'
    Invoke-Native docker @('compose', 'up', '-d', '--build', '--wait')
    Write-Host 'Готово.'
} finally { Pop-Location }
