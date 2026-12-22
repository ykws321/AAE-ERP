<#
Настройка ПК сотрудника (T20, D-071). Запуск из папки staff, которую дала установка:
  powershell -ExecutionPolicy Bypass -File staff.ps1

1. Браузер начинает доверять сертификату CRM: файл crm-root.crt идёт в хранилище «Доверенные
   корневые центры сертификации» текущего пользователя. Windows спросит подтверждение: нажмите «Да».
   Ярлык ведёт на имя в домене компании (T59) — этот шаг не нужен: браузер верит сертификату сам.
2. Ярлык CRM появляется на рабочем столе.
Права администратора не нужны.
#>
$ErrorActionPreference = 'Stop'
$cert = Join-Path $PSScriptRoot 'crm-root.crt'
$link = Join-Path $PSScriptRoot 'CRM AlmatyAgroExport.url'
if (-not (Test-Path -LiteralPath $link)) { throw 'Нет ярлыка «CRM AlmatyAgroExport.url» рядом со сценарием.' }

# Имя в домене кончается буквами (crm.example.kz), адрес ПК — цифрами, имя ПК точки не имеет.
$public = [IO.File]::ReadAllText($link) -match '(?m)^URL=https://[a-z0-9.-]+\.[a-z]{2,}(:\d+)?/'
if (-not $public) {
    if (-not (Test-Path -LiteralPath $cert)) { throw 'Нет файла crm-root.crt рядом со сценарием.' }
    Import-Certificate -FilePath $cert -CertStoreLocation Cert:\CurrentUser\Root | Out-Null
}
$desktop = [Environment]::GetFolderPath('Desktop')
Copy-Item -Force -LiteralPath $link -Destination $desktop
Write-Host 'Готово: ярлык «CRM AlmatyAgroExport» на рабочем столе. Откройте его в Chrome или Edge.'
