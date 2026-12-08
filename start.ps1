param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$appRoot = $PSScriptRoot
$appUrl = 'http://127.0.0.1:18765'
try {
    $existing = Invoke-RestMethod "$appUrl/api/state" -TimeoutSec 2
    if ($existing.version -eq '0.1.0' -and $null -ne $existing.candidates) {
        if (-not $NoBrowser) { Start-Process $appUrl }
        exit 0
    }
    throw 'Port 18765 is used by another application.'
} catch {
    if ($_.Exception.Message -like '*another application*') { throw }
}
$pythonCommand = Get-Command python.exe -ErrorAction SilentlyContinue
if (-not $pythonCommand) { throw 'Python 3.10+ is required. Install Python and enable PATH, then retry.' }
$pythonExe = $pythonCommand.Source
$pythonw = Join-Path (Split-Path $pythonExe) 'pythonw.exe'
if (Test-Path -LiteralPath $pythonw) { $pythonExe = $pythonw }
Start-Process -FilePath $pythonExe -ArgumentList @('-m','etfmonitor.server') -WorkingDirectory $appRoot -WindowStyle Hidden
for ($attempt=0; $attempt -lt 30; $attempt++) {
    Start-Sleep -Milliseconds 500
    try {
        $ready = Invoke-RestMethod "$appUrl/api/state" -TimeoutSec 1
        if ($ready.version -eq '0.1.0') { if (-not $NoBrowser) { Start-Process $appUrl }; exit 0 }
    } catch {}
}
throw 'Startup failed. Run: python -m etfmonitor.server from this directory to see the error.'
