<#
Настройка ПК сотрудника (T20, D-071). Запуск из папки staff, которую дала установка:
  powershell -ExecutionPolicy Bypass -File staff.ps1

1. Браузер начинает доверять сертификату CRM: файл crm-root.crt идёт в хранилище «Доверенные
   корневые центры сертификации» текущего пользователя. Windows спросит подтверждение: нажмите «Да».
2. Ярлык CRM появляется на рабочем столе.
Права администратора не нужны.
#>
$ErrorActionPreference = 'Stop'
$cert = Join-Path $PSScriptRoot 'crm-root.crt'
$link = Join-Path $PSScriptRoot 'CRM AlmatyAgroExport.url'
if (-not (Test-Path -LiteralPath $cert)) { throw 'Нет файла crm-root.crt рядом со сценарием.' }
if (-not (Test-Path -LiteralPath $link)) { throw 'Нет ярлыка «CRM AlmatyAgroExport.url» рядом со сценарием.' }

Import-Certificate -FilePath $cert -CertStoreLocation Cert:\CurrentUser\Root | Out-Null
$desktop = [Environment]::GetFolderPath('Desktop')
Copy-Item -Force -LiteralPath $link -Destination $desktop
Write-Host 'Готово: ярлык «CRM AlmatyAgroExport» на рабочем столе. Откройте его в Chrome или Edge.'
