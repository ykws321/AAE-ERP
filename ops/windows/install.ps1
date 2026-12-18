<#
Установка CRM на офисный ПК с Windows (T20, D-071). Порядок работы: docs/runbook.md, часть 18.

Запуск в PowerShell от имени администратора из папки системы:
  powershell -ExecutionPolicy Bypass -File ops\windows\install.ps1

Что делает установка:
  1. Проверяет Docker Desktop и профиль сети.
  2. Создаёт или дополняет файл .env: адрес ПК, порты, папку копий, ключи. Ключи не печатаются.
  3. Запускает CRM: docker compose up -d --build --wait.
  4. Открывает порт HTTPS для сети офиса (правило брандмауэра, профиль «Частная»).
  5. Ставит задание «AAE CRM» в планировщик: запуск CRM после входа в Windows.
  6. По ключу -KeepAwake выключает сон ПК при питании от сети.
  7. Готовит папку data\staff для сотрудников: сертификат, ярлык и сценарий staff.ps1.
  8. Ставит предел памяти WSL в файле %UserProfile%\.wslconfig: Docker не забирает память Windows и 1С.

-Plan: только показать план. Ничего не меняется.
-EnvFrom <путь>: взять ключи из старого файла .env (перенос CRM с другого ПК).
-Voice: поставить свою службу расшифровки голосовых (2,7 ГБ памяти). Без ключа голосовые расшифровывает ElevenLabs.
#>
[CmdletBinding()]
param(
    [switch]$Plan,
    [string]$BackupPath = '',
    [string]$EnvFrom = '',
    [switch]$KeepAwake,
    [switch]$Yes,
    [switch]$Voice
)

$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'AaeCrm.psm1') -Force
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$EnvPath = Join-Path $Root '.env'
$Staff = Join-Path $Root 'data\staff'

function Say([string]$Text) { Write-Host $Text }
function Step([string]$Text) { Write-Host "`n== $Text" -ForegroundColor Cyan }

function Test-Admin {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    return (New-Object Security.Principal.WindowsPrincipal $identity).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
}

Step 'Проверка'
if (-not $Plan -and -not (Test-Admin)) {
    throw 'Запустите PowerShell от имени администратора: установка меняет брандмауэр и планировщик.'
}
$docker = Get-Command docker -ErrorAction SilentlyContinue
if (-not $docker) {
    if (-not $Plan) { throw 'Docker Desktop не найден. Установите Docker Desktop и запустите его.' }
    Say 'Внимание: Docker Desktop не найден. Установите его до установки CRM.'
}
if (-not $Plan) {
    & docker version --format '{{.Server.Version}}' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Docker Desktop не отвечает. Запустите Docker Desktop и повторите.' }
}

$address = Get-LanAddress
if (-not $address) { throw 'Адрес ПК в сети офиса не найден. Подключите ПК к сети офиса.' }
$profiles = @(Get-NetConnectionProfile -ErrorAction SilentlyContinue)
$public = @($profiles | Where-Object { [string]$_.NetworkCategory -eq 'Public' })
if ($public.Count -gt 0) {
    Say 'Внимание: сеть имеет профиль «Общедоступная». Сотрудники не откроют CRM.'
    Say 'Сделайте сеть «Частной»: Параметры → Сеть и Интернет → свойства сети.'
}

$busy = Get-BusyPorts
$old = Read-EnvFile -Path $EnvPath
if ($EnvFrom) { $old = Merge-EnvValues -Old (Read-EnvFile -Path $EnvFrom) -New $old }
# Порты прошлой установки остаются за CRM: их держит сама CRM.
$httpPort = if ($old.Contains('HTTP_PORT')) { [int]$old['HTTP_PORT'] } else { Select-Port -Wanted @(80, 8080, 8081) -Busy $busy }
$httpsPort = if ($old.Contains('HTTPS_PORT')) { [int]$old['HTTPS_PORT'] } else { Select-Port -Wanted @(443, 8443, 9443) -Busy $busy }
if (-not $httpPort -or -not $httpsPort) { throw 'Нет свободных портов для CRM: 80, 8080, 8081 и 443, 8443, 9443 заняты.' }

if (-not $BackupPath) {
    if ($old.Contains('BACKUP_PATH') -and $old['BACKUP_PATH']) {
        $BackupPath = $old['BACKUP_PATH']
    } else {
        $drives = @(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | ForEach-Object { $_.DeviceID })
        $choice = Select-BackupFolder -Drives $drives -SystemDrive $env:SystemDrive
        $BackupPath = $choice.Path
        if ($choice.SameDisk) {
            Say 'Внимание: второго диска нет. Копии лежат на диске Windows: поломка диска унесёт и копии.'
        }
    }
}

# Голосовые по умолчанию расшифровывает ElevenLabs (D-155). Ключ -Voice ставит свои модели: 2,7 ГБ памяти.
$profilesText = if ($Voice) { 'whatsapp,voice' } else { 'whatsapp' }
$values = New-EnvValues -Address $address -ComputerName $env:COMPUTERNAME -HttpPort $httpPort `
    -HttpsPort $httpsPort -BackupPath $BackupPath -Profiles $profilesText
$values = Merge-EnvValues -Old $old -New $values
$url = Get-CrmUrl -Address $address -HttpsPort $httpsPort
$totalGb = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB
$wslGb = Get-WslMemoryGb -TotalGb $totalGb
$wslPath = Join-Path $env:USERPROFILE '.wslconfig'
$wslOld = if (Test-Path -LiteralPath $wslPath) { [IO.File]::ReadAllText($wslPath) } else { '' }
$wslNew = Merge-WslConfig -Text $wslOld -MemoryGb $wslGb

Step 'План'
Say "Папка системы:    $Root"
Say "Адрес CRM:        $url"
Say "Порты:            HTTP $httpPort, HTTPS $httpsPort"
Say "Папка копий:      $BackupPath"
Say "Службы:           $profilesText"
Say "Файл .env:        $(if (Test-Path $EnvPath) { 'дополнить' } else { 'создать' }) (ключи не печатаются)"
Say "Брандмауэр:       правило «AAE CRM HTTPS», порт $httpsPort, профиль «Частная»"
Say 'Планировщик:      задание «AAE CRM» — запуск CRM после входа в Windows'
Say "Память WSL:       $wslGb ГБ из $([math]::Round($totalGb)) ГБ ПК, свободная память возвращается Windows"
Say "Сон ПК:           $(if ($KeepAwake) { 'выключить при питании от сети' } else { 'не менять (ключ -KeepAwake)' })"
if ($Plan) { Say "`nКлюч -Plan: ничего не изменено."; return }
if (-not $Yes) {
    $answer = Read-Host 'Продолжить? Введите Д и нажмите Enter'
    if ($answer -notmatch '^(д|Д|y|Y)$') { Say 'Установка остановлена.'; return }
}

Step 'Файл .env'
New-Item -ItemType Directory -Force -Path $BackupPath | Out-Null
$text = Format-EnvText -Values $values
[System.IO.File]::WriteAllText($EnvPath, $text, (New-Object System.Text.UTF8Encoding $false))
# Файл читает только администратор и сам Windows: в нём пароли.
& icacls $EnvPath /inheritance:r /grant:r '*S-1-5-32-544:F' '*S-1-5-18:F' "${env:USERNAME}:F" | Out-Null
Say 'Файл .env готов.'

Step 'Память WSL'
if ($wslNew -ceq $wslOld) {
    Say "Предел памяти WSL уже стоит: $wslGb ГБ."
} else {
    [System.IO.File]::WriteAllText($wslPath, $wslNew, (New-Object System.Text.UTF8Encoding $false))
    Say "Файл $wslPath готов: $wslGb ГБ. Предел действует после перезагрузки ПК."
}
if ($totalGb -le 8.5 -and $Voice) {
    Say "Внимание: у ПК $([math]::Round($totalGb)) ГБ памяти, у WSL $wslGb ГБ. Модели голосовых берут 2,7 ГБ."
    Say 'Ставьте CRM без ключа -Voice или задайте в .env WHISPER_MODEL=small.'
}

Step 'Запуск CRM'
Push-Location $Root
try { Invoke-Native docker @('compose', 'up', '-d', '--build', '--wait') } finally { Pop-Location }

Step 'Брандмауэр'
Get-NetFirewallRule -DisplayName 'AAE CRM HTTPS' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName 'AAE CRM HTTPS' -Direction Inbound -Protocol TCP `
    -LocalPort $httpsPort -Profile Private -Action Allow | Out-Null
Say "Порт $httpsPort открыт для сети офиса."

Step 'Запуск после входа в Windows'
$task = Get-StartTask -Script (Join-Path $PSScriptRoot 'start.ps1')
Register-ScheduledTask -TaskName $task.Name -Action $task.Action -Trigger $task.Trigger `
    -Settings $task.Settings -Description $task.Description -Force | Out-Null
Say "Задание «AAE CRM» готово для учётной записи $env:USERNAME: она должна входить в Windows на этом ПК."
Say 'В Docker Desktop включите «Start Docker Desktop when you sign in».'

if ($KeepAwake) {
    Step 'Сон ПК'
    & powercfg /change standby-timeout-ac 0
    & powercfg /change hibernate-timeout-ac 0
    Say 'Сон и гибернация при питании от сети выключены.'
}

Step 'Папка для сотрудников'
New-Item -ItemType Directory -Force -Path $Staff | Out-Null
# Корень центра сертификации Caddy появляется после первого выпуска сертификата: ждём до 60 секунд.
Push-Location $Root
try {
    $copied = $false
    # Windows PowerShell 5.1 при «Stop» превращает вывод ошибки программы в исключение: здесь «Continue».
    $ErrorActionPreference = 'Continue'
    for ($try = 1; $try -le 12 -and -not $copied; $try++) {
        & docker compose cp 'web:/data/caddy/pki/authorities/local/root.crt' (Join-Path $Staff 'crm-root.crt') 2>$null
        if ($LASTEXITCODE -eq 0) { $copied = $true } else { Start-Sleep -Seconds 5 }
    }
    $ErrorActionPreference = 'Stop'
    if (-not $copied) { throw 'Сертификат Caddy не найден за 60 секунд. Проверьте: docker compose logs web' }
} finally { Pop-Location }
# Коннектор 1С этого ПК ходил в CRM по HTTP: теперь HTTPS и корень Caddy (D-185).
foreach ($name in @(Update-ConnectorFiles -Root $Root -HttpsPort $httpsPort -CaPath (Join-Path $Staff 'crm-root.crt'))) {
    Say "Файл data\$($name): коннектор 1С идёт в CRM по HTTPS."
}
Set-Content -LiteralPath (Join-Path $Staff 'CRM AlmatyAgroExport.url') -Value (Get-ShortcutText -Url $url) -Encoding ASCII -NoNewline
Copy-Item -Force (Join-Path $PSScriptRoot 'staff.ps1') $Staff
Say "Папка $Staff готова: скопируйте её на ПК сотрудника и запустите staff.ps1."

Step 'Готово'
Say "CRM: $url"
if ($old.Count -eq 0) {
    Say 'Код первого запуска лежит в файле .env, строка SETUP_CODE. Создайте первого пользователя и удалите строку.'
}
