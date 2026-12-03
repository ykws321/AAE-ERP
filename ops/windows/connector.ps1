<#
Коннектор 1С по расписанию (T15, D-108). Запуск из папки системы:
  powershell -ExecutionPolicy Bypass -File ops\windows\connector.ps1 -Plan       показать задания
  powershell -ExecutionPolicy Bypass -File ops\windows\connector.ps1 -Register   создать задания
  powershell -ExecutionPolicy Bypass -File ops\windows\connector.ps1 -Changes    1 чтение изменений

Задание «AAE CRM 1С изменения» каждые 5 минут читает изменения товаров, контрагентов, срез цен, склады и остатки (D-115).
Задание «AAE CRM 1С ночью» в 20:00 читает документы за окно и раз в 7 дней всё целиком.
Настройки: data\connector.env (CRM_URL, CRM_TOKEN, ONEC_ODATA_URL) и переменные пользователя
ONEC_USER, ONEC_PASSWORD. Журнал без секретов: data\connector.log, больше 1 МБ — в connector.log.1.
2 запуска сразу не идут: второй пишет в журнал «пропущен».
#>
param([switch]$Changes, [switch]$Register, [switch]$Plan)

$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'AaeCrm.psm1') -Force
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Data = Join-Path $Root 'data'
$Log = Join-Path $Data 'connector.log'

function Note([string]$Text) {
    Add-Content -LiteralPath $Log -Value ("{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $Text) -Encoding UTF8
}

if ($Register -or $Plan) {
    $tasks = Get-ConnectorTasks -Script $PSCommandPath
    foreach ($task in $tasks) { Write-Host "Задание «$($task.Name)»: $($task.Description)." }
    if ($Plan) { Write-Host 'Ключ -Plan: ничего не изменено.'; return }
    foreach ($task in $tasks) {
        Register-ScheduledTask -TaskName $task.Name -Action $task.Action -Trigger $task.Trigger `
            -Settings $task.Settings -Description $task.Description -Force | Out-Null
    }
    Write-Host "Задания готовы для учётной записи $env:USERNAME: она должна входить в Windows на этом ПК."
    return
}

New-Item -ItemType Directory -Force -Path $Data | Out-Null
if (Test-LogTooBig -Path $Log) { Move-Item -LiteralPath $Log -Destination "$Log.1" -Force }
$mutex = New-Object System.Threading.Mutex($false, 'AaeCrmConnector')
if (-not $mutex.WaitOne(0)) { Note 'Прошлый запуск коннектора ещё идёт: этот пропущен.'; exit 0 }
$code = 1
try {
    $settings = Get-ConnectorEnv -Path (Join-Path $Data 'connector.env')
    foreach ($name in $settings.Keys) { Set-Item -Path "env:$name" -Value $settings[$name] }
    # Процесс мог начаться до того, как пользователь задал имя и пароль 1С: берём их из профиля.
    foreach ($name in @('ONEC_USER', 'ONEC_PASSWORD')) {
        if (-not [Environment]::GetEnvironmentVariable($name)) {
            $value = [Environment]::GetEnvironmentVariable($name, 'User')
            if ($value) { Set-Item -Path "env:$name" -Value $value }
        }
    }
    $missing = @('CRM_URL', 'CRM_TOKEN', 'ONEC_ODATA_URL', 'ONEC_USER') |
        Where-Object { -not [Environment]::GetEnvironmentVariable($_) }
    if ($missing) {
        Note "Нет настройки: $($missing -join ', '). Запуск остановлен."
    } else {
        $env:PYTHONIOENCODING = 'utf-8'
        Note ('Запуск: ' + $(if ($Changes) { 'изменения' } else { 'окно документов и полное чтение' }))
        # Вывод Python идёт в файлы байтами UTF-8: кодировка консоли Windows его не портит.
        $out = Join-Path $Data 'connector-out.txt'
        $err = Join-Path $Data 'connector-err.txt'
        $process = Start-Process -FilePath 'py' -ArgumentList (Get-ConnectorArguments -Root $Root -Changes:$Changes) `
            -RedirectStandardOutput $out -RedirectStandardError $err -NoNewWindow -Wait -PassThru
        $code = $process.ExitCode
        foreach ($file in @($out, $err)) {
            $lines = if (Test-Path -LiteralPath $file) { Get-Content -LiteralPath $file -Encoding UTF8 }
            if ($lines) { Add-Content -LiteralPath $Log -Value $lines -Encoding UTF8 }
        }
        Note "Код выхода: $code"
    }
} finally {
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
exit $code
