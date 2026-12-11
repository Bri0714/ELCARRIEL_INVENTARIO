param(
    [Parameter(Mandatory)]
    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string]$Version,
    [Parameter(Mandatory)]
    [string]$Database,
    [string]$Backups = (Join-Path $env:LOCALAPPDATA 'ElCarriel\Respaldos')
)

$ErrorActionPreference = 'Stop'
$package = Join-Path (Split-Path -Parent $PSScriptRoot) "build\windows-production\$Version\dist\EL-CARRIEL"
$root = Join-Path $env:LOCALAPPDATA 'ElCarriel\Produccion'
$installed = Join-Path $root "versiones\$Version"
$config = Join-Path $root 'config.json'
$task = 'EL CARRIEL - Respaldo SQLite'
$shortcut = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'EL CARRIEL.lnk'
if (Test-Path -LiteralPath $config) { throw 'Producción ya está configurada.' }
if (Test-Path -LiteralPath $installed) { throw 'Esta carpeta de versión ya existe.' }
if (Test-Path -LiteralPath $shortcut) { throw 'Ya existe un acceso EL CARRIEL en el escritorio.' }
if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) { throw 'La tarea de respaldo ya existe.' }
if (!(Test-Path -LiteralPath (Join-Path $package 'EL-CARRIEL.exe') -PathType Leaf)) { throw 'Compila primero la versión.' }
if (!(Test-Path -LiteralPath $Database -PathType Leaf)) { throw 'No se encuentra la base oficial.' }
if (![IO.Path]::IsPathRooted($Backups)) { throw 'Indica la ruta completa de los respaldos.' }
$Database = (Get-Item -LiteralPath $Database).FullName
New-Item -Path (Split-Path -Parent $installed) -ItemType Directory -Force | Out-Null
Copy-Item -LiteralPath $package -Destination $installed -Recurse
$exe = Join-Path $installed 'EL-CARRIEL.exe'
@{ database = $Database; backups = $Backups } | ConvertTo-Json | Set-Content -LiteralPath $config -Encoding UTF8
$backup = Start-Process -FilePath $exe -ArgumentList '--backup' -PassThru -Wait -WindowStyle Hidden
if ($backup.ExitCode -ne 0) { throw "Falló el primer respaldo (código $($backup.ExitCode))." }
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $exe -Argument '--backup' -WorkingDirectory $installed
$trigger = New-ScheduledTaskTrigger -Daily -At '18:00'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Settings $settings -User $user -Description 'Respaldo diario de la base oficial de EL CARRIEL.' | Out-Null
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
$link.TargetPath = $exe
$link.WorkingDirectory = $installed
$link.IconLocation = "$exe,0"
$link.Save()
Write-Output $shortcut

