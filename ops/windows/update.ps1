<#
Обновление CRM на офисном ПК (T20, D-071). Запуск из папки системы:
  powershell -ExecutionPolicy Bypass -File ops\windows\update.ps1
  powershell -ExecutionPolicy Bypass -File ops\windows\update.ps1 -Bundle data\main.bundle

1. Делает резервную копию: служба backup, команда once.
2. Берёт новый код: git pull из GitHub или из файла пакета git (ключ -Bundle).
3. Пересобирает и запускает CRM: docker compose up -d --build --wait.
Ошибка любого шага останавливает обновление. Работающая CRM остаётся прежней до шага 3.
#>
[CmdletBinding()]
param([string]$Bundle = '', [switch]$NoBackup)

$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program $($Arguments -join ' ') завершился с кодом $LASTEXITCODE" }
}

Push-Location $Root
try {
    if (-not $NoBackup) {
        Write-Host '== Резервная копия'
        Invoke-Checked docker @('compose', 'run', '--rm', '-T', 'backup', 'once')
    }
    Write-Host '== Новый код'
    $before = (& git rev-parse --short HEAD)
    if ($Bundle) {
        $file = (Resolve-Path -LiteralPath $Bundle).Path
        Invoke-Checked git @('bundle', 'verify', $file)
        Invoke-Checked git @('pull', '--ff-only', $file, 'main')
    } else {
        Invoke-Checked git @('pull', '--ff-only')
    }
    $after = (& git rev-parse --short HEAD)
    Write-Host "Версия: $before → $after"
    Write-Host '== Запуск'
    Invoke-Checked docker @('compose', 'up', '-d', '--build', '--wait')
    Write-Host 'Готово.'
} finally { Pop-Location }
