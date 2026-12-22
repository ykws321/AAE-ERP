<#
Имя CRM в домене компании (T59, D-191). Порядок работы: docs/runbook.md, часть 18.

Запуск в PowerShell от имени администратора из папки системы, после update.ps1:
  powershell -ExecutionPolicy Bypass -File ops\windows\crm-name.ps1 -Name crm.almatyagroexport.kz

1. Спрашивает ключ Cloudflare: на экране его не видно. Ключ уже есть в .env — вопроса нет.
2. Создаёт запись DNS: имя → внутренний адрес этого ПК, без прокси Cloudflare.
3. Пишет имя и ключ в .env и перезапускает CRM. Caddy получает сертификат Let's Encrypt.
4. Открывает порт 443 для сети офиса (профиль «Частная»).
5. Проверяет вход по имени и меняет ярлык в папке data\staff.
Вход по адресу ПК работает как раньше. Адрес ПК сменился: install.ps1, затем этот сценарий.

-NewKey: спросить новый ключ, даже если в .env он есть.
#>
[CmdletBinding()]
param([string]$Name = '', [switch]$NewKey)

$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'AaeCrm.psm1') -Force
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$EnvPath = Join-Path $Root '.env'
$NamePort = 443

function Invoke-Cloudflare {
    # Запрос к API Cloudflare. Ключ идёт только в заголовок запроса.
    param([string]$Method, [string]$Path, [string]$Token, [object]$Body)
    $request = @{
        Method = $Method
        Uri = "https://api.cloudflare.com/client/v4$Path"
        Headers = @{ Authorization = "Bearer $Token" }
        ContentType = 'application/json'
        TimeoutSec = 30
        UseBasicParsing = $true
    }
    if ($Body) { $request['Body'] = ($Body | ConvertTo-Json -Compress) }
    try { $answer = Invoke-RestMethod @request } catch {
        $code = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { 0 }
        if ($code -in @(400, 401, 403)) { throw "Cloudflare не принял ключ (код $code). Проверьте права ключа и срок." }
        throw "Cloudflare не ответил (код $code): $($_.Exception.Message)"
    }
    if (-not $answer.success) { throw 'Cloudflare вернул отказ без кода.' }
    return $answer.result
}

if (-not (Test-Admin)) {
    throw 'Запустите PowerShell от имени администратора: сценарий открывает порт в брандмауэре.'
}
$values = Read-EnvFile -Path $EnvPath
if ($values['CADDY_CERTS'] -cne 'local_certs') { throw 'Сначала установите CRM: ops\windows\install.ps1.' }
if (-not $Name) { $Name = [string]$values['CRM_NAME'] }
$Name = $Name.Trim().ToLowerInvariant()
if (-not (Test-CrmName -Name $Name)) { throw 'Задайте имя CRM ключом -Name, например crm.almatyagroexport.kz.' }

$address = Get-LanAddress
$hosts = @(([string]$values['SITE_ADDRESS']) -split ',' | ForEach-Object { $_.Trim() })
if (-not $address -or $hosts -cnotcontains $address) {
    throw "Адрес ПК ($address) не совпал с адресом CRM в .env. Сначала запустите ops\windows\install.ps1."
}
$ours = $values['HTTPS_PORT'] -ceq "$NamePort" -or $values['CRM_NAME_PORT'] -ceq "$NamePort"
if (-not $ours -and (Get-BusyPorts) -contains $NamePort) { throw "Порт $NamePort занят другой программой." }

$token = [string]$values['CF_DNS_TOKEN']
if ($NewKey -or -not $token) {
    $secure = Read-Host 'Вставьте ключ Cloudflare и нажмите Enter (на экране его не видно)' -AsSecureString
    $token = (New-Object Net.NetworkCredential '', $secure).Password.Trim()
}
if (-not (Test-DnsToken -Token $token)) { throw 'Это не похоже на ключ Cloudflare. Скопируйте его целиком и повторите.' }

Write-Host '== Запись DNS'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$zone = Select-DnsZone -Zones @(Invoke-Cloudflare -Method Get -Path '/zones?per_page=50' -Token $token) -Name $Name
$records = @(Invoke-Cloudflare -Method Get -Path "/zones/$($zone.id)/dns_records?name=$Name" -Token $token)
$change = Get-DnsChange -Records $records -Address $address
$record = @{ type = 'A'; name = $Name; content = $address; ttl = 300; proxied = $false }
if ($change.Action -ceq 'create') {
    Invoke-Cloudflare -Method Post -Path "/zones/$($zone.id)/dns_records" -Token $token -Body $record | Out-Null
} elseif ($change.Action -ceq 'update') {
    Invoke-Cloudflare -Method Patch -Path "/zones/$($zone.id)/dns_records/$($change.Id)" -Token $token -Body $record | Out-Null
}
Write-Host "$Name → $address ($($change.Action))"

Write-Host '== Запуск CRM'
$before = [IO.File]::ReadAllText($EnvPath)
$text = Set-EnvFileText -Text $before -Values ([ordered]@{ CRM_NAME = $Name; CF_DNS_TOKEN = $token; CRM_NAME_PORT = "$NamePort" })
[IO.File]::WriteAllText($EnvPath, $text, (New-Object Text.UTF8Encoding $false))
Push-Location $Root
try {
    try { Invoke-Native docker @('compose', 'up', '-d', '--wait') } catch {
        # CRM важнее имени: прежний .env возвращается, вход по адресу ПК остаётся.
        [IO.File]::WriteAllText($EnvPath, $before, (New-Object Text.UTF8Encoding $false))
        Invoke-Native docker @('compose', 'up', '-d', '--wait')
        throw "CRM не запустилась с именем. Прежние настройки вернулись. Причина: $($_.Exception.Message)"
    }
} finally { Pop-Location }

Write-Host '== Брандмауэр'
Get-NetFirewallRule -DisplayName 'AAE CRM NAME' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName 'AAE CRM NAME' -Direction Inbound -Protocol TCP `
    -LocalPort $NamePort -Profile Private -Action Allow -ErrorAction Stop | Out-Null

Write-Host '== Сертификат (до 5 минут)'
# curl.exe берёт доверенные центры Windows: своему центру Caddy он без staff.ps1 не верит.
$ready = $false
$ErrorActionPreference = 'Continue'
for ($try = 1; $try -le 30 -and -not $ready; $try++) {
    $answer = & curl.exe --silent --max-time 8 --ssl-revoke-best-effort --resolve "${Name}:${NamePort}:$address" `
        --output NUL --write-out '%{http_code}' "https://$Name/api/v1/health" 2>$null
    if ($answer -ceq '200') { $ready = $true } else { Start-Sleep -Seconds 10 }
}
$ErrorActionPreference = 'Stop'
if (-not $ready) {
    throw 'Сертификат не получен за 5 минут. Вход по адресу ПК работает. Причина: docker compose logs web --tail 50'
}

$staff = Join-Path $Root 'data\staff'
New-Item -ItemType Directory -Force -Path $staff | Out-Null
$url = Get-StaffUrl -Values (Read-EnvFile -Path $EnvPath) -Address $address -HttpsPort ([int]$values['HTTPS_PORT'])
Set-Content -LiteralPath (Join-Path $staff 'CRM AlmatyAgroExport.url') -Value (Get-ShortcutText -Url $url) -Encoding ASCII -NoNewline
Copy-Item -Force (Join-Path $PSScriptRoot 'staff.ps1') $staff

Clear-DnsClientCache
$found = @(Resolve-DnsName -Name $Name -Type A -DnsOnly -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress })
if ($found.Count -eq 0 -or $found[0].IPAddress -cne $address) {
    Write-Host "Внимание: роутер этого ПК ещё не отдаёт $Name. Подождите 30 минут. Не помогло — docs/runbook.md, часть 18."
}
Write-Host "Готово: $url"
