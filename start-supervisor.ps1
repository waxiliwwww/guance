param([switch]$NoBrowser)
$ErrorActionPreference='Stop'
$repoRoot=[IO.Path]::GetFullPath($PSScriptRoot)
$python=Join-Path $repoRoot '.venv/Scripts/python.exe'
$script=Join-Path $repoRoot 'assistant/supervisor.py'
$state=Join-Path $repoRoot 'data/assistant/supervisor'
if(-not(Test-Path -LiteralPath $python)){throw 'Prepare the repository Python environment first.'}
New-Item -ItemType Directory -Force -Path $state | Out-Null
& $python $script --capture-tools
if($LASTEXITCODE -ne 0){throw 'Could not save local executable locations.'}
$listener=Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 18883 -State Listen -ErrorAction SilentlyContinue
if($listener){
 $owner=Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
 $pattern='(?i)^\s*(?:"[^\"]*python(?:w)?\.exe"|[^\s]*python(?:w)?\.exe)\s+(?:-X\s+utf8\s+)?"?'+[regex]::Escape($script)+'"?(?:\s|$)'
 if($owner.CommandLine -notmatch $pattern){throw 'Supervisor port belongs to a different source; it was not stopped.'}
}
# Starting explicitly also clears an earlier deliberate pause.
$intent=Join-Path $state 'intent.json'
[IO.File]::WriteAllText($intent,(@{paused=$false;updated=[DateTimeOffset]::Now.ToUnixTimeSeconds()}|ConvertTo-Json),[Text.UTF8Encoding]::new($false))
if(-not $listener){
 $launchedAt=[DateTimeOffset]::Now.ToUnixTimeSeconds()
 Start-Process -FilePath $python -ArgumentList @('-X','utf8',('"'+$script+'"')) -WorkingDirectory $repoRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $state 'stdout.log') -RedirectStandardError (Join-Path $state 'stderr.log')
 $ready=$false
 for($attempt=0;$attempt -lt 30;$attempt++){
  $statusPath=Join-Path $state 'status.json'
  if(Test-Path -LiteralPath $statusPath){
   try{
    $status=Get-Content -LiteralPath $statusPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if($status.source_root -eq $repoRoot -and $status.running -and $status.updated -ge $launchedAt -and (Get-Process -Id $status.pid -ErrorAction SilentlyContinue)){$ready=$true;break}
   }catch{}
  }
  Start-Sleep -Milliseconds 500
 }
 if(-not $ready){throw 'Supervisor did not become ready; inspect data/assistant/supervisor/stderr.log.'}
}
if(-not $NoBrowser){Start-Process 'http://127.0.0.1:18765/'}
