# Тесты функций установки на Windows (T20). Запуск: pwsh -File ops/windows/tests.ps1
# CI запускает файл в PowerShell 7 и в Windows PowerShell 5.1 на windows-latest.
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'AaeCrm.psm1') -Force
$script:Failed = 0
$script:Count = 0

function Check([string]$Name, [scriptblock]$Test) {
    $script:Count += 1
    try {
        $ok = & $Test
        if ($ok -ne $true) { throw 'условие ложно' }
        Write-Host "ok   $Name"
    } catch {
        $script:Failed += 1
        Write-Host "FAIL $Name — $($_.Exception.Message)"
    }
}

Check 'ключ: base64url без знаков = + /, каждый раз новый' {
    $a = New-Secret; $b = New-Secret
    ($a -cmatch '^[A-Za-z0-9_-]{43}$') -and ($a -cne $b)
}

Check 'адрес ПК: сеть офиса, а не Docker, WSL и 169.254' {
    $rows = @(
        [pscustomobject]@{ IPAddress = '172.20.0.1'; InterfaceAlias = 'vEthernet (WSL)'; PrefixOrigin = 'Manual'; InterfaceMetric = 5 },
        [pscustomobject]@{ IPAddress = '169.254.10.2'; InterfaceAlias = 'Ethernet 2'; PrefixOrigin = 'WellKnown'; InterfaceMetric = 1 },
        [pscustomobject]@{ IPAddress = '192.168.1.40'; InterfaceAlias = 'Wi-Fi'; PrefixOrigin = 'Dhcp'; InterfaceMetric = 50 },
        [pscustomobject]@{ IPAddress = '192.168.1.10'; InterfaceAlias = 'Ethernet'; PrefixOrigin = 'Dhcp'; InterfaceMetric = 25 },
        [pscustomobject]@{ IPAddress = '8.8.8.8'; InterfaceAlias = 'Ethernet 3'; PrefixOrigin = 'Manual'; InterfaceMetric = 1 }
    )
    (Select-LanAddress -Rows $rows) -eq '192.168.1.10'
}

Check 'адрес ПК: Wi-Fi офиса, а не туннель VPN (ПК 18.12: NordLynx 10.5.0.2 и Wi-Fi 192.168.2.145)' {
    $rows = @(
        # Адаптер не ответил (Virtual нет), туннель держит весь трафик: отсекает только имя.
        [pscustomobject]@{ IPAddress = '10.5.0.2'; InterfaceAlias = 'NordLynx'; PrefixOrigin = 'Manual'; InterfaceMetric = 5; Gateway = $true },
        [pscustomobject]@{ IPAddress = '192.168.2.145'; InterfaceAlias = 'Беспроводная сеть'; PrefixOrigin = 'Dhcp'; InterfaceMetric = 35; Virtual = $false; Gateway = $true }
    )
    (Select-LanAddress -Rows $rows) -eq '192.168.2.145'
}

Check 'адрес ПК: виртуальный адаптер с обычным именем не идёт; адаптер со шлюзом впереди' {
    $vpn = @(
        [pscustomobject]@{ IPAddress = '10.8.0.6'; InterfaceAlias = 'Ethernet 5'; PrefixOrigin = 'Manual'; InterfaceMetric = 1; Virtual = $true; Gateway = $true },
        [pscustomobject]@{ IPAddress = '192.168.0.20'; InterfaceAlias = 'Ethernet'; PrefixOrigin = 'Dhcp'; InterfaceMetric = 25; Virtual = $false; Gateway = $true }
    )
    $two = @(
        [pscustomobject]@{ IPAddress = '192.168.50.2'; InterfaceAlias = 'Ethernet 2'; PrefixOrigin = 'Manual'; InterfaceMetric = 5; Virtual = $false; Gateway = $false },
        [pscustomobject]@{ IPAddress = '192.168.0.20'; InterfaceAlias = 'Wi-Fi'; PrefixOrigin = 'Dhcp'; InterfaceMetric = 40; Virtual = $false; Gateway = $true }
    )
    ((Select-LanAddress -Rows $vpn) -eq '192.168.0.20') -and ((Select-LanAddress -Rows $two) -eq '192.168.0.20')
}

Check 'адреса сети офиса нет — пусто' {
    $rows = @([pscustomobject]@{ IPAddress = '172.20.0.1'; InterfaceAlias = 'vEthernet (Default Switch)'; PrefixOrigin = 'Manual'; InterfaceMetric = 5 })
    $null -eq (Select-LanAddress -Rows $rows)
}

Check 'файл .env: комментарии и пустые строки не идут, «=» в значении остаётся' {
    $path = Join-Path ([IO.Path]::GetTempPath()) ("aae-env-" + [guid]::NewGuid() + '.txt')
    Set-Content -LiteralPath $path -Value "# заметка`n`nA=1`nB = x=y `nплохая строка" -Encoding UTF8
    $values = Read-EnvFile -Path $path
    Remove-Item -LiteralPath $path
    ($values.Count -eq 2) -and ($values['A'] -eq '1') -and ($values['B'] -eq 'x=y')
}

Check 'повторная установка: ключи прежние, адрес новый' {
    $old = [ordered]@{ SECRET_KEY = 'old-secret'; DB_PASSWORD = 'old-db'; SITE_ADDRESS = '192.168.1.5'; EXTRA = 'keep' }
    $new = New-EnvValues -Address '192.168.1.10' -ComputerName 'OFFICE-PC' -HttpPort 8080 -HttpsPort 8443 -BackupPath 'D:\AAE-CRM-backups'
    $merged = Merge-EnvValues -Old $old -New $new
    ($merged['SECRET_KEY'] -eq 'old-secret') -and ($merged['DB_PASSWORD'] -eq 'old-db') -and
    ($merged['SITE_ADDRESS'] -eq '192.168.1.10, office-pc, localhost') -and ($merged['EXTRA'] -eq 'keep') -and
    ($merged['GATEWAY_KEY'].Length -ge 40) -and (-not $merged.Contains('SETUP_CODE'))
}

Check 'первая установка: код первого запуска и все ключи' {
    $new = New-EnvValues -Address '10.0.0.7' -ComputerName 'PC' -HttpPort 80 -HttpsPort 443 -BackupPath 'C:\AAE-CRM-backups'
    $merged = Merge-EnvValues -Old ([ordered]@{}) -New $new
    $keys = 'SECRET_KEY', 'DB_PASSWORD', 'GATEWAY_KEY', 'GATEWAY_HOOK_KEY', 'GATEWAY_DB_PASSWORD', 'TRANSCRIBER_KEY', 'SETUP_CODE'
    $all = $true
    foreach ($key in $keys) { if (-not $merged[$key]) { $all = $false } }
    $all -and ($merged['SECRET_KEY'] -cne $merged['DB_PASSWORD'])
}

Check 'адреса для CSRF: порт 443 без номера, другой порт с номером' {
    ((Get-Origins -Hosts @('10.0.0.7', 'pc') -HttpsPort 443) -eq 'https://10.0.0.7,https://pc') -and
    ((Get-Origins -Hosts @('10.0.0.7') -HttpsPort 8443) -eq 'https://10.0.0.7:8443')
}

Check 'значения .env для сети офиса' {
    $values = New-EnvValues -Address '192.168.1.10' -ComputerName 'OFFICE-PC' -HttpPort 8080 -HttpsPort 8443 -BackupPath 'D:\b'
    ($values['APP_ENV'] -eq 'prod') -and ($values['CADDY_CERTS'] -eq 'local_certs') -and
    ($values['ALLOWED_HOSTS'] -eq '192.168.1.10,office-pc,localhost') -and
    ($values['CSRF_TRUSTED_ORIGINS'] -eq 'https://192.168.1.10:8443,https://office-pc:8443,https://localhost:8443') -and
    ($values['COMPOSE_PROFILES'] -ceq 'whatsapp') -and (-not $values.Contains('COOKIE_SECURE'))
}

Check 'вход по адресу IP: Caddy берёт сертификат адреса ПК без имени в TLS (ПК 18.12: обрыв рукопожатия)' {
    $values = New-EnvValues -Address '192.168.2.145' -ComputerName 'HEY' -HttpPort 8080 -HttpsPort 8443 -BackupPath 'C:\b'
    $alone = New-EnvValues -Address '' -ComputerName 'HEY' -HttpPort 8080 -HttpsPort 8443 -BackupPath 'C:\b'
    ($values['CADDY_DEFAULT_SNI'] -ceq 'default_sni 192.168.2.145') -and ($alone['CADDY_DEFAULT_SNI'] -ceq 'default_sni hey')
}

Check 'коннектор 1С: HTTP этого ПК → HTTPS и корень Caddy; чужой адрес и готовый файл не трогаем (ПК 18.12: код 308)' {
    $ca = 'C:\CRM\data\staff\crm-root.crt'
    $old = Get-ConnectorUpgrade -Values ([ordered]@{ CRM_URL = '"http://localhost:8080"'; CRM_TOKEN = 't' }) -HttpsPort 8443 -CaPath $ca
    $ip = Get-ConnectorUpgrade -Values ([ordered]@{ CRM_URL = 'http://127.0.0.1:8080/' }) -HttpsPort 443 -CaPath $ca
    $far = Get-ConnectorUpgrade -Values ([ordered]@{ CRM_URL = 'https://crm.example.kz' }) -HttpsPort 8443 -CaPath $ca
    $lan = Get-ConnectorUpgrade -Values ([ordered]@{ CRM_URL = 'http://192.168.2.145:8080' }) -HttpsPort 8443 -CaPath $ca
    $done = Get-ConnectorUpgrade -Values ([ordered]@{ CRM_URL = 'https://localhost:8443'; CRM_CA = $ca }) -HttpsPort 8443 -CaPath $ca
    $half = Get-ConnectorUpgrade -Values ([ordered]@{ CRM_URL = 'https://localhost:8443' }) -HttpsPort 8443 -CaPath $ca
    ($old['CRM_URL'] -ceq 'https://localhost:8443') -and ($old['CRM_CA'] -ceq $ca) -and ($old.Count -eq 2) -and
        ($ip['CRM_URL'] -ceq 'https://localhost') -and ($far.Count -eq 0) -and ($lan.Count -eq 0) -and
        ($done.Count -eq 0) -and ($half.Count -eq 1) -and ($half['CRM_CA'] -ceq $ca)
}

Check 'файл настроек: строка ключа меняется на месте, новый ключ в конце, комментарии остаются' {
    $text = Set-EnvFileText -Text "# ключ CRM`r`nCRM_URL=http://localhost:8080`r`nCRM_TOKEN=abc`r`n" `
        -Values ([ordered]@{ CRM_URL = 'https://localhost:8443'; CRM_CA = 'C:\ca.crt' })
    $text -ceq "# ключ CRM`nCRM_URL=https://localhost:8443`nCRM_TOKEN=abc`nCRM_CA=C:\ca.crt`n"
}

Check 'коннектор 1С: файлы обеих баз на диске переходят на HTTPS 1 раз, ключ остаётся' {
    $root = Join-Path ([IO.Path]::GetTempPath()) "aae-root-$PID-$([guid]::NewGuid().ToString('N'))"
    New-Item -ItemType Directory -Path (Join-Path $root 'data') | Out-Null
    $main = Join-Path $root 'data\connector.env'
    [IO.File]::WriteAllText($main, "CRM_URL=http://localhost:8080`nCRM_TOKEN=probe-token`nONEC_ODATA_URL=http://localhost/InfoBase/odata/standard.odata`n")
    try {
        $first = @(Update-ConnectorFiles -Root $root -HttpsPort 8443 -CaPath 'C:\ca.crt')
        $second = @(Update-ConnectorFiles -Root $root -HttpsPort 8443 -CaPath 'C:\ca.crt')
        $values = Get-ConnectorEnv -Path $main
    } finally { Remove-Item -Recurse -Force -LiteralPath $root }
    ($first -join ',') -ceq 'connector.env' -and $second.Count -eq 0 -and
        $values['CRM_URL'] -ceq 'https://localhost:8443' -and $values['CRM_CA'] -ceq 'C:\ca.crt' -and
        $values['CRM_TOKEN'] -ceq 'probe-token'
}

Check 'обновление: .env прежней установки получает default_sni, новый и HTTP — нет' {
    $old = [ordered]@{ CADDY_CERTS = 'local_certs'; SITE_ADDRESS = '192.168.2.145, hey, localhost' }
    $add = Get-EnvUpgrade -Values $old
    $done = Get-EnvUpgrade -Values ([ordered]@{ CADDY_CERTS = 'local_certs'; SITE_ADDRESS = '10.0.0.7'; CADDY_DEFAULT_SNI = 'default_sni 10.0.0.7' })
    $http = Get-EnvUpgrade -Values ([ordered]@{ SITE_ADDRESS = ':80' })
    ($add.Count -eq 1) -and ($add['CADDY_DEFAULT_SNI'] -ceq 'default_sni 192.168.2.145') -and
        ($done.Count -eq 0) -and ($http.Count -eq 0)
}

Check 'текст .env: строки по порядку, перевод строки в значении запрещён' {
    $text = Format-EnvText -Values ([ordered]@{ A = '1'; B = '2' })
    $bad = $false
    try { Format-EnvText -Values ([ordered]@{ A = "1`nB=2" }) | Out-Null } catch { $bad = $true }
    $text.EndsWith("A=1`nB=2`n") -and $bad
}

Check 'папка копий: другой диск, иначе диск Windows с предупреждением' {
    $other = Select-BackupFolder -Drives @('C:', 'E:', 'D:') -SystemDrive 'C:'
    $same = Select-BackupFolder -Drives @('C:') -SystemDrive 'C:'
    ($other.Path -eq 'D:\AAE-CRM-backups') -and (-not $other.SameDisk) -and
    ($same.Path -eq 'C:\AAE-CRM-backups') -and $same.SameDisk
}

Check 'порт: первый свободный' {
    ((Select-Port -Wanted @(80, 8080) -Busy @(80, 135)) -eq 8080) -and
    ($null -eq (Select-Port -Wanted @(80) -Busy @(80)))
}

Check 'ярлык и адрес CRM' {
    ((Get-ShortcutText -Url 'https://10.0.0.7/') -eq "[InternetShortcut]`r`nURL=https://10.0.0.7/`r`n") -and
    ((Get-CrmUrl -Address '10.0.0.7' -HttpsPort 443) -eq 'https://10.0.0.7/') -and
    ((Get-CrmUrl -Address '10.0.0.7' -HttpsPort 8443) -eq 'https://10.0.0.7:8443/')
}

Check 'программа: строка в потоке ошибок при выводе в файл — не сбой; код 3 — сбой' {
    # Обновление 02.12.2026 упало на первой строке хода docker compose (Windows PowerShell 5.1).
    $shell = if ($env:OS -eq 'Windows_NT') { 'cmd' } else { 'sh' }
    $noisy = if ($shell -eq 'cmd') { @('/c', 'echo progress 1>&2') } else { @('-c', 'echo progress >&2') }
    $fail = if ($shell -eq 'cmd') { @('/c', 'exit 3') } else { @('-c', 'exit 3') }
    $log = Join-Path ([IO.Path]::GetTempPath()) "aae-native-test-$PID.log"
    Invoke-Native $shell $noisy *> $log
    $text = Get-Content -LiteralPath $log -Raw
    $plain = ($text -match 'progress') -and ($text -notmatch 'NativeCommandError')
    $stopped = $false
    try { Invoke-Native $shell $fail *> $log } catch { $stopped = $_.Exception.Message -match 'кодом 3' }
    Remove-Item $log -ErrorAction SilentlyContinue
    $plain -and $stopped
}

Check 'коннектор: из connector.env — только адрес и ключ CRM, адрес 1С и база COM, без кавычек' {
    $path = Join-Path ([IO.Path]::GetTempPath()) "aae-connector-test-$PID.env"
    Set-Content -LiteralPath $path -Encoding UTF8 -Value @('# ключ', 'CRM_URL="http://localhost:8080"',
        'CRM_TOKEN=abc', 'ONEC_PASSWORD=не отсюда', 'ONEC_ODATA_URL=', 'ONEC_COM=File="C:\1C\Base"')
    $values = Get-ConnectorEnv -Path $path
    Remove-Item -LiteralPath $path
    ($values.Keys -join ',') -ceq 'CRM_URL,CRM_TOKEN,ONEC_COM' -and
        $values['CRM_URL'] -ceq 'http://localhost:8080' -and $values['ONEC_COM'] -ceq 'File="C:\1C\Base"' -and
        (Get-ConnectorEnv -Path $path).Count -eq 0
}

Check 'коннектор: аргументы py, режим изменений — только с ключом' {
    $plain = Get-ConnectorArguments -Root 'C:\CRM'
    $changes = Get-ConnectorArguments -Root 'C:\CRM' -Changes
    ($plain -join ' ') -ceq '-3.12 "C:\CRM\connector-1c\agent.py" --state "C:\CRM\data\connector-state.json"' -and
        $changes[-1] -ceq '--changes' -and $changes.Count -eq 5
}

Check 'коннектор второй базы: свои файлы, состояние и замок; ONEC_USER из файла' {
    $main = Get-ConnectorPaths -Root 'C:\CRM'
    $second = Get-ConnectorPaths -Root 'C:\CRM' -Base second
    $arguments = Get-ConnectorArguments -Root 'C:\CRM' -Base second -Changes
    $path = Join-Path ([IO.Path]::GetTempPath()) "aae-connector-second-$PID.env"
    Set-Content -LiteralPath $path -Encoding UTF8 -Value @('ONEC_USER=Продажи', 'ONEC_PASSWORD=не отсюда')
    $values = Get-ConnectorEnv -Path $path
    Remove-Item -LiteralPath $path
    $bad = $true
    try { Get-ConnectorPaths -Root 'C:\CRM' -Base third | Out-Null } catch { $bad = $false }
    $main.Env -ceq 'C:\CRM\data\connector.env' -and $main.Mutex -ceq 'AaeCrmConnector' -and
        $second.Env -ceq 'C:\CRM\data\connector-second.env' -and
        $second.Log -ceq 'C:\CRM\data\connector-second.log' -and $second.Mutex -ceq 'AaeCrmConnector-second' -and
        ($arguments -join ' ') -ceq '-3.12 "C:\CRM\connector-1c\agent.py" --state "C:\CRM\data\connector-state-second.json" --changes' -and
        ($values.Keys -join ',') -ceq 'ONEC_USER' -and $values['ONEC_USER'] -ceq 'Продажи' -and -not $bad
}

Check 'коннектор: журнал больше предела переносится, меньше — нет' {
    $path = Join-Path ([IO.Path]::GetTempPath()) "aae-connector-test-$PID.log"
    Set-Content -LiteralPath $path -Value ('x' * 20) -NoNewline
    $small = Test-LogTooBig -Path $path -Limit 20
    $big = Test-LogTooBig -Path $path -Limit 19
    Remove-Item -LiteralPath $path
    (-not $small) -and $big -and -not (Test-LogTooBig -Path $path)
}

Check 'Docker: engine.sock прошлой загрузки — старый, нынешней загрузки и отсутствующий — нет (ПК 18.12: файл от 09.12)' {
    $path = Join-Path ([IO.Path]::GetTempPath()) "aae-engine-$PID-$([guid]::NewGuid().ToString('N')).sock"
    New-Item -ItemType File -Path $path | Out-Null
    $boot = [datetime]'2026-12-18T01:00:55'
    (Get-Item -LiteralPath $path).LastWriteTime = [datetime]'2026-12-09T14:00:00'
    $before = Test-StaleFile -Path $path -Boot $boot
    (Get-Item -LiteralPath $path).LastWriteTime = [datetime]'2026-12-18T01:03:00'
    $after = Test-StaleFile -Path $path -Boot $boot
    Remove-Item -LiteralPath $path
    $before -and (-not $after) -and -not (Test-StaleFile -Path $path -Boot $boot)
}

if (Get-Command New-ScheduledTaskTrigger -ErrorAction SilentlyContinue) {
    Check 'коннектор: задания — изменения каждые 5 минут весь день, ночное чтение в 20:00' {
        $tasks = Get-ConnectorTasks -Script 'C:\CRM\ops\windows\connector.ps1'
        $every, $night = $tasks
        # Начало задания Windows хранит в UTC («…T15:00:00Z» при +05): сравниваем местное время.
        $tasks.Count -eq 2 -and $every.Trigger.Repetition.Interval -ceq 'PT5M' -and
            $every.Trigger.Repetition.Duration -ceq 'P1D' -and $every.Action.Arguments -cmatch ' -Changes$' -and
            $night.Action.Arguments -cnotmatch 'Changes' -and
            [DateTimeOffset]::Parse($night.Trigger.StartBoundary).ToLocalTime().TimeOfDay -eq '20:00:00' -and
            $every.Settings.MultipleInstances -ceq 'IgnoreNew'
    }
    Check 'коннектор второй базы: свои задания с -Base second, ночью в 20:30' {
        $main = Get-ConnectorTasks -Script 'C:\CRM\ops\windows\connector.ps1'
        $tasks = Get-ConnectorTasks -Script 'C:\CRM\ops\windows\connector.ps1' -Base second
        $every, $night = $tasks
        $names = @($main.Name) + @($tasks.Name)
        $tasks.Count -eq 2 -and $every.Name -ceq 'AAE CRM 1С вторая база изменения' -and
            $night.Name -ceq 'AAE CRM 1С вторая база ночью' -and
            ($names | Select-Object -Unique).Count -eq 4 -and
            $every.Action.Arguments -cmatch ' -Base second -Changes$' -and
            $night.Action.Arguments -cmatch ' -Base second$' -and
            $main[1].Action.Arguments -cnotmatch 'Base' -and
            [DateTimeOffset]::Parse($night.Trigger.StartBoundary).ToLocalTime().TimeOfDay -eq '20:30:00'
    }
    Check 'задания без окна: conhost --headless, а не голый powershell.exe' {
        $tasks = Get-ConnectorTasks -Script 'C:\CRM\ops\windows\connector.ps1'
        $start = (Get-StartTask -Script 'C:\CRM\ops\windows\start.ps1' -User 'PC\office').Action
        $all = @($tasks.Action) + $start
        $good = @($all | Where-Object { $_.Execute -ceq 'conhost.exe' -and
            $_.Arguments -cmatch '^--headless powershell\.exe -NoProfile -WindowStyle Hidden ' })
        # Отрицательная проверка: действие без conhost правило не проходит.
        $bare = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument '-File x.ps1'
        $good.Count -eq 3 -and -not ($bare.Execute -ceq 'conhost.exe') -and
            $tasks[0].Action.Arguments -cmatch ' -Changes$' -and
            $start.Arguments -cmatch '"C:\\CRM\\ops\\windows\\start\.ps1"$'
    }
    Check 'запуск после входа: учётная запись, пауза 2 минуты, без прав администратора' {
        $task = Get-StartTask -Script 'C:\CRM\ops\windows\start.ps1' -User 'PC\office'
        $task.Name -ceq 'AAE CRM' -and $task.Trigger.UserId -ceq 'PC\office' -and
            $task.Trigger.Delay -ceq 'PT2M' -and $task.Settings.ExecutionTimeLimit -ceq 'PT15M'
    }
}

Check 'память WSL: половина памяти и больше остаётся Windows и 1С' {
    ((Get-WslMemoryGb -TotalGb 7.9) -eq 4) -and ((Get-WslMemoryGb -TotalGb 8.5) -eq 4) -and
        ((Get-WslMemoryGb -TotalGb 8.6) -eq 5) -and ((Get-WslMemoryGb -TotalGb 15.8) -eq 6) -and
        ((Get-WslMemoryGb -TotalGb 16.6) -eq 8) -and ((Get-WslMemoryGb -TotalGb 63.7) -eq 8)
}

Check 'место на диске: 5 ГБ хватает на обновление, меньше — нет, диск без ответа не мешает (D-246)' {
    (Test-UpdateRoom -FreeGb 5) -and -not (Test-UpdateRoom -FreeGb 4.9) -and (Test-UpdateRoom -FreeGb $null)
}

Check 'место на диске: берётся диск, где свободно меньше' {
    $here = [IO.Path]::GetPathRoot((Resolve-Path $PSScriptRoot).Path)
    $free = (New-Object IO.DriveInfo $here).AvailableFreeSpace / 1GB
    $found = Get-FreeGb -Paths $PSScriptRoot, '', $PSScriptRoot
    ([Math]::Abs($found - $free) -lt 1) -and ($null -eq (Get-FreeGb -Paths @('')))
}

Check 'обновление: место проверяется до копии и до нового кода' {
    $text = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'update.ps1'))
    $room = $text.IndexOf('Test-UpdateRoom -FreeGb $free')
    ($room -gt 0) -and ($room -lt $text.IndexOf("'backup', 'once'")) -and ($room -lt $text.IndexOf("'pull'"))
}

Check 'связь: 2 обрыва и успех — шаг прошёл; 3 обрыва — отказ с причиной' {
    $script:tries = 0
    Invoke-Retry -WaitSec 0 { $script:tries++; if ($script:tries -lt 3) { throw 'нет сети' } } *> $null
    $passed = $script:tries -eq 3
    $script:tries = 0
    $why = ''
    try { Invoke-Retry -WaitSec 0 { $script:tries++; throw 'нет сети' } *> $null } catch { $why = $_.Exception.Message }
    $passed -and ($script:tries -eq 3) -and ($why -ceq 'нет сети')
}

Check 'обновление: связь с GitHub проверяется до копии базы, новый код ставится после неё' {
    $text = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'update.ps1'))
    $link = $text.IndexOf("Invoke-Retry { Invoke-Native git @('fetch') }")
    $copy = $text.IndexOf("'backup', 'once'")
    ($link -gt 0) -and ($link -lt $copy) -and ($copy -lt $text.IndexOf("'merge', '--ff-only'"))
}

Check '.wslconfig: пустой файл получает предел и возврат памяти' {
    $text = Merge-WslConfig -Text '' -MemoryGb 4
    $text -ceq "[wsl2]`r`nmemory=4GB`r`nswap=2GB`r`n`r`n[experimental]`r`nautoMemoryReclaim=gradual`r`nsparseVhd=true`r`n"
}

Check '.wslconfig: чужие строки остаются, прежний предел заменён, ключ не дублируется' {
    $old = "[wsl2]`nprocessors=4`nMemory = 12GB`n`n[network]`nmode=nat`n"
    $text = Merge-WslConfig -Text $old -MemoryGb 6
    $again = Merge-WslConfig -Text $text -MemoryGb 6
    $rows = $text -split "`r`n"
    ($rows -ccontains 'processors=4') -and ($rows -ccontains 'mode=nat') -and ($rows -ccontains 'memory=6GB') -and
        -not ($text -match '12GB') -and @($rows | Where-Object { $_ -match '^memory=' }).Count -eq 1 -and
        ([array]::IndexOf($rows, 'memory=6GB') -lt [array]::IndexOf($rows, '[network]')) -and
        ($again -ceq $text)
}

Check 'имя CRM: домен из 3 частей строчными буквами; адрес IP, порт и чужие знаки — нет' {
    $good = @('crm.almatyagroexport.kz', 'a-1.b.example.com')
    $bad = @('', 'localhost', 'example.kz', '192.168.2.145', 'CRM.example.kz', 'crm.example.kz:8443',
        'https://crm.example.kz', '-crm.example.kz', 'crm..example.kz', 'crm.example.kz ', "crm.example.kz`n", 'crm.example.kz}')
    @($good | Where-Object { -not (Test-CrmName -Name $_) }).Count -eq 0 -and
        @($bad | Where-Object { Test-CrmName -Name $_ }).Count -eq 0
}

Check 'ключ Cloudflare: прежний и новый вид; кавычки, пробел и обрезанный ключ — нет' {
    $good = @(('a' * 40), ('cfut_' + 'B' * 40), ('cfat_' + '0' * 32))
    $bad = @('', ('a' * 34), ('"' + 'a' * 40 + '"'), ('a' * 20 + ' ' + 'a' * 20), ('a' * 40 + "`n"), ('cfxx_' + 'B' * 60))
    @($good | Where-Object { -not (Test-DnsToken -Token $_) }).Count -eq 0 -and
        @($bad | Where-Object { Test-DnsToken -Token $_ }).Count -eq 0
}

function Test-Throws([scriptblock]$Code, [string]$Like) {
    try { & $Code | Out-Null; return $false } catch { return $_.Exception.Message -like $Like }
}

Check 'домен ключа: ровно 1 и тот, где лежит имя CRM' {
    $one = [pscustomobject]@{ id = 'z1'; name = 'example.kz' }
    $two = [pscustomobject]@{ id = 'z2'; name = 'other.kz' }
    ((Select-DnsZone -Zones @($one) -Name 'crm.example.kz').id -ceq 'z1') -and
        (Test-Throws { Select-DnsZone -Zones @() -Name 'crm.example.kz' } '*ни одного домена*') -and
        (Test-Throws { Select-DnsZone -Zones @($one, $two) -Name 'crm.example.kz' } '*доменов: 2*') -and
        (Test-Throws { Select-DnsZone -Zones @($two) -Name 'crm.example.kz' } '*other.kz*') -and
        (Test-Throws { Select-DnsZone -Zones @($one) -Name 'crm.badexample.kz' } '*example.kz*')
}

Check 'запись DNS: новая, прежняя, новый адрес ПК; сайт и внешний адрес не трогаем' {
    $row = { param($Type, $Content, $Proxied) [pscustomobject]@{ id = 'r1'; type = $Type; content = $Content; proxied = $Proxied } }
    $pc = '192.168.2.145'
    $taken = '*уже занято*'
    ((Get-DnsChange -Records @() -Address $pc).Action -ceq 'create') -and
        ((Get-DnsChange -Records @(& $row 'TXT' 'x' $false) -Address $pc).Action -ceq 'create') -and
        ((Get-DnsChange -Records @(& $row 'A' $pc $false) -Address $pc).Action -ceq 'keep') -and
        ((Get-DnsChange -Records @(& $row 'A' $pc $true) -Address $pc).Action -ceq 'update') -and
        ((Get-DnsChange -Records @(& $row 'A' '10.0.0.7' $false) -Address $pc).Id -ceq 'r1') -and
        (Test-Throws { Get-DnsChange -Records @(& $row 'A' '104.21.51.66' $true) -Address $pc } $taken) -and
        (Test-Throws { Get-DnsChange -Records @(& $row 'CNAME' 'site.example.kz' $false) -Address $pc } $taken) -and
        (Test-Throws { Get-DnsChange -Records @((& $row 'A' $pc $false), (& $row 'AAAA' '::1' $false)) -Address $pc } $taken) -and
        (Test-Throws { Get-DnsChange -Records @() -Address '172.32.0.1' } '*не из сети офиса*') -and
        (Test-Throws { Get-DnsChange -Records @() -Address '95.56.1.1' } '*не из сети офиса*')
}

Check 'адрес для сотрудников: имя только вместе с ключом, иначе адрес ПК' {
    $both = [ordered]@{ CRM_NAME = 'crm.example.kz'; CF_DNS_TOKEN = 't' }
    ((Get-StaffUrl -Values $both -Address '10.0.0.7' -HttpsPort 8443) -ceq 'https://crm.example.kz/') -and
        ((Get-StaffUrl -Values ([ordered]@{ CRM_NAME = 'crm.example.kz' }) -Address '10.0.0.7' -HttpsPort 8443) -ceq 'https://10.0.0.7:8443/') -and
        ((Get-StaffUrl -Values ([ordered]@{}) -Address '10.0.0.7' -HttpsPort 443) -ceq 'https://10.0.0.7/')
}

Check 'повторная установка: имя CRM и ключ DNS остаются' {
    $old = [ordered]@{ SECRET_KEY = 's'; CRM_NAME = 'crm.example.kz'; CF_DNS_TOKEN = 'tok'; CRM_NAME_PORT = '443' }
    $new = New-EnvValues -Address '10.0.0.7' -ComputerName 'PC' -HttpPort 8080 -HttpsPort 8443 -BackupPath 'C:\b'
    $merged = Merge-EnvValues -Old $old -New $new
    ($merged['CRM_NAME'] -ceq 'crm.example.kz') -and ($merged['CF_DNS_TOKEN'] -ceq 'tok') -and ($merged['CRM_NAME_PORT'] -ceq '443')
}

Check 'ПК сотрудника: сертификат нужен для адреса ПК и имени ПК, для имени в домене — нет' {
    $source = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'staff.ps1'))
    $rule = [regex]::Match($source, "-match '(\(\?m\)\^URL=[^']+)'").Groups[1].Value
    $public = { param($Url) (Get-ShortcutText -Url $Url) -match $rule }
    $rule -and (& $public 'https://crm.almatyagroexport.kz/') -and (& $public 'https://crm.example.kz:8443/') -and
        -not (& $public 'https://192.168.2.145:8443/') -and -not (& $public 'https://hey:8443/') -and
        -not (& $public 'https://localhost/')
}

function Invoke-CrmName {
    # Прогон crm-name.ps1 целиком в отдельном процессе и во временной папке. Подменены только края:
    # права, адрес ПК, порты, Cloudflare, docker, брандмауэр, curl и ожидание. Ответ — вывод, .env и ярлык.
    param([string]$EnvText, [string]$Case = 'new', [string]$Token = ('cfut_' + 'T' * 40))
    $root = Join-Path ([IO.Path]::GetTempPath()) "aae-name-$PID-$([guid]::NewGuid().ToString('N'))"
    $folder = Join-Path $root 'ops\windows'
    New-Item -ItemType Directory -Path $folder | Out-Null
    $utf = New-Object Text.UTF8Encoding $true
    try {
        Copy-Item (Join-Path $PSScriptRoot 'crm-name.ps1'), (Join-Path $PSScriptRoot 'staff.ps1') $folder
        $module = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'AaeCrm.psm1'))
        $edges = "function Test-Admin { `$true }`nfunction Get-LanAddress { '192.168.2.145' }`nfunction Get-BusyPorts { @(80, 8443) }`n"
        [IO.File]::WriteAllText((Join-Path $folder 'AaeCrm.psm1'), $module.Replace('Export-ModuleMember', $edges + 'Export-ModuleMember'), $utf)
        [IO.File]::WriteAllText((Join-Path $root '.env'), $EnvText)
        $runner = Join-Path $root 'run.ps1'
        [IO.File]::WriteAllText($runner, @'
param([string]$Case, [string]$Token)
$global:Log = Join-Path $PSScriptRoot 'out.txt'
function global:Write-Host { param($Object) [IO.File]::AppendAllText($global:Log, "$Object`n") }
$global:Case = $Case; $global:Token = $Token; $global:Up = 0
function global:Read-Host { param($Prompt, [switch]$AsSecureString) Write-Host 'ASK'; $s = New-Object Security.SecureString; $global:Token.ToCharArray() | ForEach-Object { $s.AppendChar($_) }; $s }
function global:Invoke-RestMethod { param($Method, $Uri, $Headers, $ContentType, $TimeoutSec, [switch]$UseBasicParsing, $Body)
    Write-Host "API $Method $(([uri]$Uri).PathAndQuery) auth=$($Headers.Authorization -ceq "Bearer $global:Token") $Body"
    if ($Uri -cmatch '/zones\?') { return [pscustomobject]@{ success = $true; result = @([pscustomobject]@{ id = 'z1'; name = 'example.kz' }) } }
    $rows = @()
    if ($global:Case -ceq 'site') { $rows = @([pscustomobject]@{ id = 'r1'; type = 'A'; content = '104.21.51.66'; proxied = $true }) }
    if ($global:Case -ceq 'moved') { $rows = @([pscustomobject]@{ id = 'r1'; type = 'A'; content = '192.168.2.9'; proxied = $false }) }
    [pscustomobject]@{ success = $true; result = $rows } }
function global:docker { $global:Up += 1; Write-Host "DOCKER $args"; $code = if ($global:Case -ceq 'down' -and $global:Up -eq 1) { 1 } else { 0 }; & cmd.exe /c "exit $code" }
# Все 3 команды: 1 неподменённая загрузит модуль NetSecurity, и он закроет подмены настоящими.
function global:Get-NetFirewallRule { }
function global:Remove-NetFirewallRule { }
function global:New-NetFirewallRule { [CmdletBinding()] param($DisplayName, $Direction, $Protocol, $LocalPort, $Profile, $Action) if ($global:Case -ceq 'rule') {
        # Команда брандмауэра живёт в модуле и не видит «Stop» сценария: ошибка молчит без -ErrorAction.
        $mode = if ($PSBoundParameters.ContainsKey('ErrorAction')) { $PSBoundParameters['ErrorAction'] } else { 'Continue' }
        Write-Error 'правило отклонено' -ErrorAction $mode } else { Write-Host "RULE $LocalPort $Profile" } }
function global:curl.exe { Write-Host "CURL $args"; if ($global:Case -ceq 'nocert') { '000' } else { '200' } }
function global:Start-Sleep { }
function global:Clear-DnsClientCache { }
function global:Resolve-DnsName { [pscustomobject]@{ IPAddress = '192.168.2.145' } }
try { & (Join-Path $PSScriptRoot 'ops\windows\crm-name.ps1') -Name 'crm.example.kz'; Write-Host 'END ok' } catch { Write-Host "END $($_.Exception.Message)" }
'@, $utf)
        $shell = (Get-Process -Id $PID).Path
        $out = (& $shell -NoProfile -ExecutionPolicy Bypass -File $runner -Case $Case -Token $Token 2>&1 | ForEach-Object { [string]$_ }) -join "`n"
        # Строки сценария лежат в файле UTF-8: кодировка консоли у PowerShell 5.1 и CI своя.
        $log = Join-Path $root 'out.txt'
        if (Test-Path -LiteralPath $log) { $out = [IO.File]::ReadAllText($log) + $out }
        $link = Join-Path $root 'data\staff\CRM AlmatyAgroExport.url'
        return [pscustomobject]@{
            Out = $out
            Env = [IO.File]::ReadAllText((Join-Path $root '.env'))
            Link = $(if (Test-Path -LiteralPath $link) { [IO.File]::ReadAllText($link) } else { '' })
        }
    } finally { Remove-Item -Recurse -Force -LiteralPath $root }
}

$script:LanEnv = "SECRET_KEY=keep`nSITE_ADDRESS=192.168.2.145, hey, localhost`nCADDY_CERTS=local_certs`nHTTPS_PORT=8443`n"
$script:Token = 'cfut_' + 'T' * 40

Check 'crm-name.ps1: запись DNS без прокси, .env, порт 443, ярлык на имя; ключа нет в выводе' {
    $run = Invoke-CrmName -EnvText $script:LanEnv
    $ok = $run.Out -cmatch 'END ok' -and $run.Out -cmatch 'ASK' -and
        $run.Out -cmatch 'API Post /client/v4/zones/z1/dns_records auth=True .*"proxied":false' -and
        $run.Out -cmatch '"content":"192\.168\.2\.145"' -and $run.Out -cmatch 'DOCKER compose up -d --wait' -and
        $run.Out -cmatch 'RULE 443 Private' -and $run.Out -cmatch 'CURL .*crm\.example\.kz:443:192\.168\.2\.145' -and
        -not $run.Out.Contains($script:Token) -and
        $run.Env -ceq ($script:LanEnv + "CRM_NAME=crm.example.kz`nCF_DNS_TOKEN=$($script:Token)`nCRM_NAME_PORT=443`n") -and
        $run.Link -ceq "[InternetShortcut]`r`nURL=https://crm.example.kz/`r`n"
    if (-not $ok) { Write-Host $run.Out.Replace($script:Token, '<ключ>') }
    $ok
}

Check 'crm-name.ps1 второй раз: ключ из .env без вопроса, новый адрес ПК меняет запись' {
    $run = Invoke-CrmName -EnvText ($script:LanEnv + "CRM_NAME=crm.example.kz`nCF_DNS_TOKEN=$($script:Token)`nCRM_NAME_PORT=443`n") -Case 'moved'
    $run.Out -cmatch 'END ok' -and $run.Out -cnotmatch 'ASK' -and $run.Out -cmatch 'API Patch /client/v4/zones/z1/dns_records/r1 auth=True'
}

Check 'crm-name.ps1: имя занято сайтом — запись, .env и CRM не тронуты' {
    $run = Invoke-CrmName -EnvText $script:LanEnv -Case 'site'
    $run.Out -cmatch 'END Имя уже занято' -and $run.Out -cnotmatch 'API (Post|Patch)' -and
        $run.Out -cnotmatch 'DOCKER' -and $run.Env -ceq $script:LanEnv
}

Check 'crm-name.ps1: негодный ключ не уходит в сеть и в .env' {
    $run = Invoke-CrmName -EnvText $script:LanEnv -Token 'short key'
    $run.Out -cmatch 'END Это не похоже на ключ' -and $run.Out -cnotmatch 'API' -and $run.Env -ceq $script:LanEnv -and
        -not $run.Out.Contains('short key')
}

Check 'crm-name.ps1: CRM не поднялась — прежний .env и второй запуск без имени' {
    $run = Invoke-CrmName -EnvText $script:LanEnv -Case 'down'
    $run.Out -cmatch 'END CRM не запустилась с именем' -and $run.Env -ceq $script:LanEnv -and
        [regex]::Matches($run.Out, 'DOCKER compose up').Count -eq 2 -and $run.Out -cnotmatch 'RULE' -and $run.Link -ceq ''
}

Check 'crm-name.ps1: сертификата нет — ошибка, 30 попыток, ярлык прежний' {
    $run = Invoke-CrmName -EnvText $script:LanEnv -Case 'nocert'
    $run.Out -cmatch 'END Сертификат не получен' -and [regex]::Matches($run.Out, 'CURL ').Count -eq 30 -and $run.Link -ceq ''
}

Check 'crm-name.ps1: брандмауэр отказал — ошибка, а не «Готово»' {
    $run = Invoke-CrmName -EnvText $script:LanEnv -Case 'rule'
    $run.Out -cmatch 'END правило отклонено' -and $run.Out -cnotmatch 'Готово' -and $run.Out -cnotmatch 'CURL'
}

Check 'crm-name.ps1: CRM без своего HTTPS и смена адреса ПК — сначала install.ps1' {
    $http = Invoke-CrmName -EnvText "SITE_ADDRESS=:80`n"
    $moved = Invoke-CrmName -EnvText "SITE_ADDRESS=192.168.2.9, hey`nCADDY_CERTS=local_certs`nHTTPS_PORT=8443`n"
    $http.Out -cmatch 'END Сначала установите CRM' -and $moved.Out -cmatch 'END Адрес ПК' -and $moved.Out -cnotmatch 'API'
}

Check 'все сценарии читаются без ошибок разбора' {
    $bad = 0
    foreach ($file in Get-ChildItem -Path $PSScriptRoot -Include '*.ps1', '*.psm1' -Recurse) {
        $tokens = $null; $errors = $null
        [System.Management.Automation.Language.Parser]::ParseFile($file.FullName, [ref]$tokens, [ref]$errors) | Out-Null
        if ($errors.Count -gt 0) { $bad += 1; Write-Host "  $($file.Name): $($errors[0].Message)" }
    }
    $bad -eq 0
}

Write-Host "`nТестов: $script:Count, ошибок: $script:Failed"
# Код выхода — только итог тестов: тест программы оставляет $LASTEXITCODE = 3.
if ($script:Failed -gt 0) { exit 1 }
exit 0
