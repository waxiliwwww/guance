param([switch]$NoBrowser,[switch]$Research)
$ErrorActionPreference = 'Stop'
$appRoot = [IO.Path]::GetFullPath($PSScriptRoot)
$appUrl = 'http://127.0.0.1:18765'
$openUrl = if ($Research) { "$appUrl/research" } else { $appUrl }
$versionSource = Get-Content -LiteralPath (Join-Path $appRoot 'etfmonitor\__init__.py') -Raw
$appVersion = [regex]::Match($versionSource, "__version__\s*=\s*'([^']+)'").Groups[1].Value
if (-not $appVersion) { throw 'Application version is missing.' }
function Test-Identity($state) {
    return ($state.app_id -eq 'local.etf.observer' -and $state.source_root -eq $appRoot -and $state.data_dir -eq (Join-Path $appRoot 'data') -and $state.version -eq $appVersion)
}
try {
    $existing = $null
    try { $existing = Invoke-RestMethod "$appUrl/api/state" -TimeoutSec 2 } catch {}
    if ($null -ne $existing) {
        if (-not (Test-Identity $existing)) { throw 'Port 18765 belongs to another service or another version. Close the previous ETF Observer from its Settings page, then try again.' }
        if (-not $NoBrowser) { Start-Process $openUrl }
        exit 0
    }
    $pythonCommand = Get-Command python.exe -ErrorAction SilentlyContinue
    if (-not $pythonCommand) { throw 'Python 3.10+ is required. Please install Python with PATH enabled, then click again.' }
    $pythonExe = $pythonCommand.Source
    $researchPython = Join-Path $appRoot '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $researchPython) { $pythonExe = $researchPython }
    & $pythonExe -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)'
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.10+ is required.' }
    # Keep the personal-research market adapter inside this application's environment.
    if (-not (Test-Path -LiteralPath $researchPython)) {
        & $pythonExe -m venv (Join-Path $appRoot '.venv')
        if ($LASTEXITCODE -ne 0) { throw 'Could not prepare the local Python environment.' }
        $pythonExe = $researchPython
    }
    & $pythonExe (Join-Path $appRoot 'etfmonitor\check_market_dependency.py')
    if ($LASTEXITCODE -ne 0) {
        & $pythonExe -m pip install --only-binary=:all: -r (Join-Path $appRoot 'requirements-market.txt')
        if ($LASTEXITCODE -ne 0) { throw 'Could not install the free auction adapter. Check network access and click again.' }
    }
    $logDir = Join-Path $appRoot 'data'
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    $launchId = [Guid]::NewGuid().ToString('N')
    $errorLog = Join-Path $logDir "startup-$launchId.log"
    $outputLog = Join-Path $logDir "startup-$launchId.stdout.log"
    $child = Start-Process -FilePath $pythonExe -ArgumentList @('-m','etfmonitor.server') -WorkingDirectory $appRoot -WindowStyle Hidden -RedirectStandardOutput $outputLog -RedirectStandardError $errorLog -PassThru
    for ($attempt=0; $attempt -lt 40; $attempt++) {
        Start-Sleep -Milliseconds 500
        $ready = $null
        try { $ready = Invoke-RestMethod "$appUrl/api/state" -TimeoutSec 1 } catch {}
        if ($null -ne $ready) {
            if (-not (Test-Identity $ready)) { throw 'Port 18765 is occupied by another service. ETF Observer did not take it over.' }
            if (-not $NoBrowser) { Start-Process $openUrl }
            exit 0
        }
        if ($child.HasExited) { break }
    }
    throw "Startup did not finish. Diagnostic log: $errorLog"
} catch {
    if ($NoBrowser) { Write-Error $_.Exception.Message; exit 1 }
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show($_.Exception.Message, 'ETF Observer - startup failed', 'OK', 'Error') | Out-Null
    exit 1
}

