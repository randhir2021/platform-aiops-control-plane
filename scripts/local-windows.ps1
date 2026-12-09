param([string[]]$Targets = @('check'))

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path $PSScriptRoot -Parent
$workspaceRoot = Split-Path (Split-Path $repoRoot -Parent) -Parent
$python = Join-Path $workspaceRoot '.venv\Scripts\python.exe'
$bash = Join-Path $env:ProgramFiles 'Git\bin\bash.exe'
$dockerBin = Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\resources\bin'
if (-not (Test-Path (Join-Path $dockerBin 'docker.exe'))) {
    $dockerBin = Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin'
}
foreach ($tool in @($python, $bash)) {
    if (-not (Test-Path -LiteralPath $tool)) { throw "Required tool missing: $tool" }
}
$make = (Get-Command make -ErrorAction Stop).Source
$originalPath = $env:PATH
Push-Location $repoRoot
try {
    $env:PATH = (Join-Path $repoRoot '.tools\bin') + ';' + $dockerBin + ';' +
        (Split-Path $bash -Parent) + ';' + $originalPath
    & $make ('SHELL=' + $bash.Replace('\', '/')) ('PYTHON=' + $python.Replace('\', '/')) @Targets
    if ($LASTEXITCODE -ne 0) { throw "GNU Make failed with exit code $LASTEXITCODE" }
} finally {
    $env:PATH = $originalPath
    Pop-Location
}
