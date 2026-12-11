param([ValidateSet('all','weixin','qq')][string]$Channel='all')
$ErrorActionPreference='Stop'
$repoRoot=$PSScriptRoot
$python=Join-Path $repoRoot '.venv/Scripts/python.exe'
$privateRoot=Join-Path $repoRoot 'data/assistant'
if(-not(Test-Path $python)){throw 'Prepare the repository Python environment first.'}
& $python (Join-Path $repoRoot 'assistant/prepare_workspace.py')
if($LASTEXITCODE -ne 0){throw 'Assistant workspace preparation failed.'}
foreach($entry in @(@{Name='weixin';Port=18877;Script='text_bridge.py';State='text-state'},@{Name='qq';Port=18878;Script='qq_bridge.py';State='qq-state'},@{Name='monitor';Port=18880;Script='monitor_worker.py';State='monitor-state'})){
 if($Channel -ne 'all' -and $Channel -ne $entry.Name){continue}
 $running=Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $entry.Port -State Listen -ErrorAction SilentlyContinue
 if($running){
  $owner=Get-CimInstance Win32_Process -Filter "ProcessId=$($running.OwningProcess)"
  if(-not $owner.CommandLine.Contains((Join-Path $repoRoot "assistant/$($entry.Script)"))){throw "Channel port belongs to a different source: $($entry.Name)"}
  continue
 }
 $statePath=Join-Path $privateRoot $entry.State
 New-Item -ItemType Directory -Force $statePath | Out-Null
 Start-Process -FilePath $python -ArgumentList @('-X','utf8',('"'+(Join-Path $repoRoot "assistant/$($entry.Script)")+'"')) -WorkingDirectory $repoRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $statePath 'stdout.log') -RedirectStandardError (Join-Path $statePath 'stderr.log')
}
if(($Channel -eq 'all' -or $Channel -eq 'qq') -and -not(Test-Path (Join-Path $privateRoot 'qq-state/credentials.json'))){
 $node=(Get-Command node).Source
 Start-Process -FilePath $node -ArgumentList @(('"'+(Join-Path $repoRoot 'assistant/qq_bind.cjs')+'"')) -WorkingDirectory $repoRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $privateRoot 'qq-state/bind.log') -RedirectStandardError (Join-Path $privateRoot 'qq-state/bind-error.log')
}
