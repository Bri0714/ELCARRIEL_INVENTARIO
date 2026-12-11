param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string]$Version
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = (Get-Command python -ErrorAction Stop).Source
$release = Join-Path $repo "build\windows-production\$Version"
if (Test-Path -LiteralPath $release) {
    throw "La versión $Version ya tiene una carpeta de compilación. Usa una versión nueva."
}

$stage = Join-Path $release 'source'
New-Item -ItemType Directory -Path $stage -Force | Out-Null
foreach ($name in @('assets', 'controllers', 'migrations', 'repositories', 'services', 'views',
                   'database.py', 'history_errors.py', 'history_models.py', 'main.py', 'models.py', 'production_windows.py')) {
    Copy-Item -LiteralPath (Join-Path $repo $name) -Destination $stage -Recurse
}

Push-Location $stage
try {
    & $python -B -c 'from flet_cli.cli import main; main()' pack production_windows.py --onedir --yes `
        --name EL-CARRIEL --icon assets/carriel.ico --product-name 'EL CARRIEL' `
        --company-name 'EL CARRIEL' --product-version $Version --file-version "$Version.0" `
        --distpath '../dist' --add-data 'assets:assets' --hidden-import xlsxwriter
    $exe = Join-Path $release 'dist\EL-CARRIEL\EL-CARRIEL.exe'
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $exe)) {
        throw 'No se pudo generar el ejecutable de produccion.'
    }
    Write-Output $exe
}
finally {
    Pop-Location
}

