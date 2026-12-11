$ErrorActionPreference='Stop'
& (Join-Path $PSScriptRoot 'stop-supervisor.ps1') -StopServices -Drain
if(-not $?){throw 'Maintenance stopped without restarting.'}
& (Join-Path $PSScriptRoot 'start-supervisor.ps1') -NoBrowser
