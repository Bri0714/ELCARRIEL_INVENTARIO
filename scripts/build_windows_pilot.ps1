param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string]$Version
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = (Get-Command python -ErrorAction Stop).Source
$release = Join-Path $repo "build\windows-pilot\$Version"
if (Test-Path -LiteralPath $release) {
    throw "La versión $Version ya tiene una carpeta de compilación. Usa una versión nueva."
}

$stage = Join-Path $release 'source'
New-Item -ItemType Directory -Path $stage -Force | Out-Null
foreach ($name in @('assets', 'controllers', 'migrations', 'repositories', 'services', 'views',
                   'database.py', 'history_errors.py', 'history_models.py', 'main.py', 'models.py', 'pilot_windows.py')) {
    Copy-Item -LiteralPath (Join-Path $repo $name) -Destination $stage -Recurse
}
Set-Content -LiteralPath (Join-Path $stage 'pilot_version.txt') -Value $Version -Encoding ASCII

Push-Location $stage
try {
    & $python -B -c 'from flet_cli.cli import main; main()' pack pilot_windows.py --onedir --yes `
        --name EL-CARRIEL-Piloto --icon assets/carriel.ico --product-name 'EL CARRIEL Piloto' `
        --company-name 'EL CARRIEL' --product-version $Version --file-version "$Version.0" `
        --distpath '../dist' --add-data 'assets:assets' 'pilot_version.txt:.' --hidden-import xlsxwriter
    $exe = Join-Path $release 'dist\EL-CARRIEL-Piloto\EL-CARRIEL-Piloto.exe'
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $exe)) {
        throw 'No se pudo generar el ejecutable piloto.'
    }
    Write-Output $exe
}
finally {
    Pop-Location
}
