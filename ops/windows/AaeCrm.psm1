# Функции установки CRM на офисный ПК с Windows (T20, D-071).
# Модуль работает в Windows PowerShell 5.1 и в PowerShell 7. Тесты: ops/windows/tests.ps1.
# Секреты модуль не печатает: значения ключей уходят только в файл .env.

Set-StrictMode -Version 2.0

# Ключи файла .env, которые установка создаёт сама. Повторная установка их не меняет.
$script:SecretKeys = @('SECRET_KEY', 'DB_PASSWORD', 'GATEWAY_KEY', 'GATEWAY_HOOK_KEY',
    'GATEWAY_DB_PASSWORD', 'TRANSCRIBER_KEY')

function New-Secret {
    # Случайная строка для ключа: 32 байта в base64url, без знаков «=», «+» и «/».
    param([int]$Bytes = 32)
    $buffer = New-Object byte[] $Bytes
    $random = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $random.GetBytes($buffer) } finally { $random.Dispose() }
    return ([Convert]::ToBase64String($buffer)).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

function Select-LanAddress {
    # Адрес ПК в сети офиса из списка адресов IPv4. Адреса Docker, WSL, VPN и 169.254.* не идут.
    # Строка списка: IPAddress, InterfaceAlias, PrefixOrigin, InterfaceMetric, Virtual, Gateway.
    # Virtual: адаптер не железный (туннель VPN с любым именем). Gateway: у адаптера есть шлюз по
    # умолчанию — это сеть роутера офиса. ПК 18.12: NordLynx 10.5.0.2 с метрикой 5 шёл впереди Wi-Fi.
    param([object[]]$Rows)
    $skip = 'vEthernet|WSL|Docker|Hyper-V|VirtualBox|VMware|Loopback|Tailscale|ZeroTier|VPN|NordLynx|WireGuard|Wintun|TAP-'
    $good = @($Rows | Where-Object {
            $_.IPAddress -match '^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)' -and
            $_.InterfaceAlias -notmatch $skip -and
            -not ($_.PSObject.Properties['Virtual'] -and $_.Virtual -eq $true) -and
            ($_.PrefixOrigin -eq 'Dhcp' -or $_.PrefixOrigin -eq 'Manual')
        } | Sort-Object -Property @{
            Expression = { [bool]($_.PSObject.Properties['Gateway'] -and $_.Gateway -eq $true) }
            Descending = $true
        },
        @{ Expression = { [int]$_.InterfaceMetric }; Ascending = $true })
    if ($good.Count -eq 0) { return $null }
    return $good[0].IPAddress
}

function Get-LanAddress {
    $rows = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        ForEach-Object {
            $metric = (Get-NetIPInterface -InterfaceIndex $_.InterfaceIndex -AddressFamily IPv4 `
                    -ErrorAction SilentlyContinue).InterfaceMetric
            $adapter = Get-NetAdapter -InterfaceIndex $_.InterfaceIndex -ErrorAction SilentlyContinue
            $route = Get-NetRoute -InterfaceIndex $_.InterfaceIndex -DestinationPrefix '0.0.0.0/0' `
                -ErrorAction SilentlyContinue
            [pscustomobject]@{ IPAddress = $_.IPAddress; InterfaceAlias = $_.InterfaceAlias;
                PrefixOrigin = [string]$_.PrefixOrigin; InterfaceMetric = $metric;
                Virtual = ($adapter -and $adapter.Virtual -eq $true); Gateway = [bool]$route }
        }
    return Select-LanAddress -Rows $rows
}

function Read-EnvFile {
    # Файл .env в упорядоченный словарь. Строки-комментарии и пустые строки не идут.
    param([string]$Path)
    $values = [ordered]@{}
    if (-not (Test-Path -LiteralPath $Path)) { return $values }
    foreach ($line in Get-Content -LiteralPath $Path -Encoding UTF8) {
        $text = $line.Trim()
        if ($text -eq '' -or $text.StartsWith('#')) { continue }
        $at = $text.IndexOf('=')
        if ($at -lt 1) { continue }
        $values[$text.Substring(0, $at).Trim()] = $text.Substring($at + 1).Trim()
    }
    return $values
}

function Merge-EnvValues {
    # Старые значения остаются: ключи, пароль базы и код первого запуска не меняются.
    # Новые значения адреса и портов заменяют старые: адрес ПК мог смениться.
    param([System.Collections.IDictionary]$Old, [System.Collections.IDictionary]$New)
    $result = [ordered]@{}
    foreach ($key in $New.Keys) { $result[$key] = $New[$key] }
    foreach ($key in $Old.Keys) {
        if ($script:SecretKeys -ccontains $key -and $Old[$key]) {
            $result[$key] = $Old[$key]
        } elseif (-not $result.Contains($key)) {
            $result[$key] = $Old[$key]
        }
    }
    foreach ($key in $script:SecretKeys) {
        if (-not $result.Contains($key) -or -not $result[$key]) { $result[$key] = New-Secret }
    }
    # Код первого запуска нужен 1 раз: только в новом файле .env. Удалённая строка не возвращается.
    if ($Old.Count -eq 0 -and -not $result.Contains('SETUP_CODE')) { $result['SETUP_CODE'] = New-Secret -Bytes 9 }
    return $result
}

function Get-Origins {
    # Адреса, с которых сотрудники открывают CRM: https://адрес[:порт] через запятую.
    param([string[]]$Hosts, [int]$HttpsPort)
    $suffix = if ($HttpsPort -eq 443) { '' } else { ":$HttpsPort" }
    return (($Hosts | Where-Object { $_ }) | ForEach-Object { "https://$_$suffix" }) -join ','
}

function New-EnvValues {
    # Значения .env для работы в сети офиса по HTTPS со своим центром сертификации Caddy.
    param([string]$Address, [string]$ComputerName, [int]$HttpPort, [int]$HttpsPort,
        [string]$BackupPath, [string]$Profiles = 'whatsapp')
    $hosts = @($Address, $ComputerName.ToLowerInvariant(), 'localhost') | Where-Object { $_ }
    $values = [ordered]@{
        APP_ENV = 'prod'
        SITE_ADDRESS = ($hosts -join ', ')
        CADDY_CERTS = 'local_certs'
        ALLOWED_HOSTS = ($hosts -join ',')
        CSRF_TRUSTED_ORIGINS = (Get-Origins -Hosts $hosts -HttpsPort $HttpsPort)
        HTTP_PORT = "$HttpPort"
        HTTPS_PORT = "$HttpsPort"
        BACKUP_PATH = $BackupPath
        COMPOSE_PROFILES = $Profiles
        DB_NAME = 'aae_crm'
        DB_USER = 'aae'
    }
    return $values
}

function Get-WslMemoryGb {
    # Предел памяти WSL для ПК с TotalGb ГБ памяти. CRM без голосовых берёт 0,9 ГБ,
    # модели голосовых ещё 2,7 ГБ на время работы. Windows и 1С остаётся не меньше половины.
    param([double]$TotalGb)
    if ($TotalGb -le 8.5) { return 4 }
    if ($TotalGb -le 12.5) { return 5 }
    if ($TotalGb -le 16.5) { return 6 }
    return 8
}

function Merge-WslConfig {
    # Текст файла %UserProfile%\.wslconfig: предел памяти и возврат свободной памяти Windows.
    # Другие строки файла остаются. Ключ из раздела ставится на место прежнего значения.
    param([string]$Text, [int]$MemoryGb)
    $want = [ordered]@{
        'wsl2' = [ordered]@{ memory = "${MemoryGb}GB"; swap = '2GB' }
        'experimental' = [ordered]@{ autoMemoryReclaim = 'gradual'; sparseVhd = 'true' }
    }
    $lines = New-Object System.Collections.Generic.List[string]
    if ($Text) { foreach ($line in ($Text -split "`r?`n")) { $lines.Add($line) } }
    while ($lines.Count -gt 0 -and $lines[$lines.Count - 1] -eq '') { $lines.RemoveAt($lines.Count - 1) }
    foreach ($section in $want.Keys) {
        $start = -1
        for ($i = 0; $i -lt $lines.Count; $i++) {
            if ($lines[$i].Trim() -ieq "[$section]") { $start = $i; break }
        }
        if ($start -lt 0) {
            if ($lines.Count -gt 0) { $lines.Add('') }
            $lines.Add("[$section]"); $start = $lines.Count - 1
        }
        $end = $lines.Count
        for ($i = $start + 1; $i -lt $lines.Count; $i++) {
            if ($lines[$i].Trim().StartsWith('[')) { $end = $i; break }
        }
        foreach ($key in $want[$section].Keys) {
            $line = "$key=$($want[$section][$key])"
            $found = $false
            for ($i = $start + 1; $i -lt $end; $i++) {
                if ($lines[$i] -match "^\s*$([regex]::Escape($key))\s*=") { $lines[$i] = $line; $found = $true; break }
            }
            if (-not $found) {
                # Новый ключ идёт после последней строки раздела с текстом.
                $at = $end
                while ($at -gt $start + 1 -and $lines[$at - 1].Trim() -eq '') { $at -= 1 }
                $lines.Insert($at, $line); $end += 1
            }
        }
    }
    return ($lines -join "`r`n") + "`r`n"
}

function Format-EnvText {
    # Текст файла .env. Порядок строк постоянный: файл удобно сравнить с прошлым.
    param([System.Collections.IDictionary]$Values)
    $lines = @(
        '# Файл создан установкой ops/windows/install.ps1. В репозиторий не попадает.',
        '# Храните копию файла отдельно от копий базы (docs/runbook.md, часть 16).'
    )
    foreach ($key in $Values.Keys) {
        $value = [string]$Values[$key]
        if ($value -match "[`r`n]") { throw "Значение $key содержит перевод строки" }
        $lines += "$key=$value"
    }
    return ($lines -join "`n") + "`n"
}

function Select-BackupFolder {
    # Папка копий на другом диске, чем Windows. Другого диска нет — папка на диске C и предупреждение.
    param([string[]]$Drives, [string]$SystemDrive = 'C:')
    $other = @($Drives | Where-Object { $_ -and $_.TrimEnd('\') -ne $SystemDrive } | Sort-Object)
    if ($other.Count -gt 0) {
        return [pscustomobject]@{ Path = ($other[0].TrimEnd('\') + '\AAE-CRM-backups'); SameDisk = $false }
    }
    return [pscustomobject]@{ Path = ($SystemDrive + '\AAE-CRM-backups'); SameDisk = $true }
}

function Select-Port {
    # Первый свободный порт из списка. Порт 80 часто держит Apache от 1С.
    param([int[]]$Wanted, [int[]]$Busy)
    foreach ($port in $Wanted) { if ($Busy -notcontains $port) { return $port } }
    return $null
}

function Get-BusyPorts {
    return @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
            Select-Object -ExpandProperty LocalPort -Unique)
}

function Get-ShortcutText {
    # Ярлык сотрудника: файл .url открывает CRM в браузере по умолчанию.
    param([string]$Url)
    return "[InternetShortcut]`r`nURL=$Url`r`n"
}

function Get-CrmUrl {
    param([string]$Address, [int]$HttpsPort)
    if ($HttpsPort -eq 443) { return "https://$Address/" }
    return "https://${Address}:$HttpsPort/"
}

function Invoke-Native {
    # Программа (docker, git) с проверкой кода выхода: ошибка программы останавливает сценарий.
    # Windows PowerShell 5.1 при «Stop» и выводе в файл превращает каждую строку программы в
    # потоке ошибок (ход docker compose) в исключение. Здесь «Continue»: решает только код выхода.
    param([string]$Program, [string[]]$Arguments)
    $saved = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        # Строка потока ошибок идёт в журнал простым текстом, без записи NativeCommandError.
        & $Program @Arguments 2>&1 | ForEach-Object { Write-Host ([string]$_) }
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $saved }
    if ($code -ne 0) { throw "$Program $($Arguments -join ' ') завершился с кодом $code" }
}

function Get-ConnectorEnv {
    # Настройки коннектора 1С из data\connector.env (T15): адрес и ключ CRM, адрес OData 1С,
    # база для печати форм через COM (ONEC_COM, S90). Кавычки снимаются, только если ими
    # обёрнуто всё значение: в ONEC_COM кавычки внутри (File="C:\1C\Base") остаются.
    # Имя и пароль 1С берутся из переменных пользователя.
    # ONEC_USER (имя, не пароль) можно задать в файле: у второй базы 1С бывает свой пользователь.
    param([string]$Path)
    $values = Read-EnvFile -Path $Path
    $result = [ordered]@{}
    foreach ($name in @('CRM_URL', 'CRM_TOKEN', 'ONEC_ODATA_URL', 'ONEC_COM', 'ONEC_USER')) {
        if (-not ($values.Contains($name) -and $values[$name])) { continue }
        $value = $values[$name]
        if ($value.Length -ge 2 -and $value.StartsWith('"') -and $value.EndsWith('"')) {
            $value = $value.Substring(1, $value.Length - 2)
        }
        $result[$name] = $value
    }
    return $result
}

function Get-ConnectorPaths {
    # Файлы коннектора базы 1С (S69, D-169): официальная — data\connector.*, вторая — data\connector-second.*.
    # У каждой базы свои настройки, состояние, журнал и замок: прогоны баз друг друга не пропускают.
    param([string]$Root, [ValidateSet('main', 'second')][string]$Base = 'main')
    $suffix = if ($Base -ceq 'second') { '-second' } else { '' }
    $data = Join-Path $Root 'data'
    return [pscustomobject]@{
        Env = Join-Path $data "connector$suffix.env"
        State = Join-Path $data "connector-state$suffix.json"
        Log = Join-Path $data "connector$suffix.log"
        Out = Join-Path $data "connector$suffix-out.txt"
        Err = Join-Path $data "connector$suffix-err.txt"
        Mutex = "AaeCrmConnector$suffix"
    }
}

function Get-ConnectorArguments {
    # Аргументы py для коннектора: версия Python, сценарий, файл состояния базы, режим изменений.
    param([string]$Root, [switch]$Changes, [ValidateSet('main', 'second')][string]$Base = 'main')
    $state = (Get-ConnectorPaths -Root $Root -Base $Base).State
    $list = @('-3.12', "`"$(Join-Path $Root 'connector-1c\agent.py')`"", '--state', "`"$state`"")
    if ($Changes) { $list += '--changes' }
    return ,$list
}

function Test-LogTooBig {
    # Журнал коннектора больше предела: его пора перенести в .1 (старый .1 заменяется).
    param([string]$Path, [long]$Limit = 1MB)
    return [bool]((Test-Path -LiteralPath $Path) -and ((Get-Item -LiteralPath $Path).Length -gt $Limit))
}

function Test-StaleFile {
    # Файл остался с прошлой загрузки Windows: время записи раньше старта системы (T53).
    # Так залипает engine.sock секретов Docker: Docker Desktop закрывается и не стартует (T46, T53).
    # Файл нынешней загрузки не трогаем: его держит запущенный Docker.
    param([string]$Path, [datetime]$Boot)
    if (-not (Test-Path -LiteralPath $Path)) { return $false }
    return [bool]((Get-Item -LiteralPath $Path -Force).LastWriteTime -lt $Boot)
}

function New-HiddenTaskAction {
    # Действие задания планировщика без окна (T15): conhost --headless не создаёт окно консоли.
    # Только «-WindowStyle Hidden» мигает окном при каждом запуске: PowerShell прячет окно уже после старта.
    param([string]$Script, [string]$Extra = '')
    $line = "--headless powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$Script`""
    if ($Extra) { $line += " $Extra" }
    return New-ScheduledTaskAction -Execute 'conhost.exe' -Argument $line
}

function Get-StartTask {
    # Задание «AAE CRM» (T20, D-071): запуск CRM через 2 минуты после входа этой учётной записи.
    # Права администратора не нужны: docker работает от пользователя. Так задание ставится и без них.
    param([string]$Script, [string]$User = "$env:USERDOMAIN\$env:USERNAME")
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $User
    $trigger.Delay = 'PT2M'
    return [pscustomobject]@{
        Name = 'AAE CRM'
        Action = New-HiddenTaskAction -Script $Script
        Trigger = $trigger
        Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 15)
        Description = 'Запуск CRM AlmatyAgroExport после входа в Windows'
    }
}

function Get-ConnectorTasks {
    # Задания планировщика для коннектора 1С (T15, D-115): изменения каждые 5 минут, ночное чтение в 20:00.
    # Вторая база (S69, D-169): свои задания с ключом -Base second, ночное чтение в 20:30.
    param([string]$Script, [ValidateSet('main', 'second')][string]$Base = 'main')
    $second = $Base -ceq 'second'
    $title = if ($second) { 'AAE CRM 1С вторая база' } else { 'AAE CRM 1С' }
    $extra = if ($second) { '-Base second ' } else { '' }
    $nightAt = if ($second) { '20:30' } else { '20:00' }
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
        -ExecutionTimeLimit (New-TimeSpan -Hours 1)
    $every = New-ScheduledTaskTrigger -Daily -At '00:00'
    $every.Repetition = (New-ScheduledTaskTrigger -Once -At '00:00' `
        -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 1)).Repetition
    return @(
        [pscustomobject]@{
            Name = "$title изменения"
            Action = New-HiddenTaskAction -Script $Script -Extra "$($extra)-Changes"
            Trigger = $every
            Settings = $settings
            Description = 'Коннектор 1С: изменения товаров, контрагентов, цен и остатков каждые 5 минут'
        },
        [pscustomobject]@{
            Name = "$title ночью"
            Action = New-HiddenTaskAction -Script $Script -Extra $extra.Trim()
            Trigger = New-ScheduledTaskTrigger -Daily -At $nightAt
            Settings = $settings
            Description = 'Коннектор 1С: документы за окно, полное чтение раз в 7 дней'
        }
    )
}

Export-ModuleMember -Function New-Secret, Select-LanAddress, Get-LanAddress, Read-EnvFile,
    Merge-EnvValues, Get-Origins, New-EnvValues, Format-EnvText, Select-BackupFolder,
    Select-Port, Get-BusyPorts, Get-ShortcutText, Get-CrmUrl, Invoke-Native, Get-ConnectorEnv,
    Get-ConnectorPaths, Get-ConnectorArguments, Test-LogTooBig, Test-StaleFile, Get-ConnectorTasks, New-HiddenTaskAction, Get-StartTask,
    Get-WslMemoryGb, Merge-WslConfig
