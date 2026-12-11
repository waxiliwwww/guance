param([switch]$StopServices,[switch]$Drain,[int]$DrainTimeoutSeconds=300)
$ErrorActionPreference='Stop'
$repoRoot=[IO.Path]::GetFullPath($PSScriptRoot)
$state=Join-Path $repoRoot 'data/assistant/supervisor'
New-Item -ItemType Directory -Force $state | Out-Null
function Get-SourceOwner([int]$Port,[string]$Script){
 $listener=Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
 if(-not $listener){return $null}
 $owner=Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
 $expected=Join-Path $repoRoot $Script
 $pattern='(?i)^\s*(?:"[^\"]*python(?:w)?\.exe"|[^\s]*python(?:w)?\.exe)\s+(?:-X\s+utf8\s+)?"?'+[regex]::Escape($expected)+'"?(?:\s|$)'
 if($owner.CommandLine -notmatch $pattern){throw "Port $Port belongs to a different source; nothing there was stopped."}
 return $owner
}
# Maintenance drains active turns before touching intake/supervision. New inputs
# remain durably queued until the replacement runtime starts.
if($StopServices -and $Drain){
 $drainOwner=Get-SourceOwner 18882 'assistant/agent_runtime/server.py'
 if($drainOwner){
  $drainSecret=[IO.File]::ReadAllText((Join-Path $repoRoot 'data/assistant/agent-runtime/token')).Trim()
  $drainHeaders=@{Authorization='Bearer '+$drainSecret}
  Invoke-RestMethod 'http://127.0.0.1:18882/maintenance/drain' -Method Post -Headers $drainHeaders -ContentType 'application/json' -Body '{}' -TimeoutSec 5 | Out-Null
  $drained=$false
  for($attempt=0;$attempt -lt $DrainTimeoutSeconds;$attempt++){
   $drainStatus=Invoke-RestMethod 'http://127.0.0.1:18882/status' -Headers $drainHeaders -TimeoutSec 5
   if(-not $drainStatus.active_job_ids.Count){$drained=$true;break}
   Start-Sleep -Seconds 1
  }
  if(-not $drained){
   Invoke-RestMethod 'http://127.0.0.1:18882/maintenance/resume' -Method Post -Headers $drainHeaders -ContentType 'application/json' -Body '{}' -TimeoutSec 5 | Out-Null
   throw 'Active work is still running. Maintenance was not performed; no task was cancelled.'
  }
 }
}
[IO.File]::WriteAllText((Join-Path $state 'intent.json'),(@{paused=$true;updated=[DateTimeOffset]::Now.ToUnixTimeSeconds()}|ConvertTo-Json),[Text.UTF8Encoding]::new($false))
$supervisor=Get-SourceOwner 18883 'assistant/supervisor.py'
if($supervisor){Stop-Process -Id $supervisor.ProcessId}
$statusPath=Join-Path $state 'status.json'
if(Test-Path -LiteralPath $statusPath){
 $status=Get-Content -LiteralPath $statusPath -Raw -Encoding UTF8 | ConvertFrom-Json
 if($status.source_root -eq $repoRoot){
  $status.running=$false;$status.paused=$true;$status.updated=[DateTimeOffset]::Now.ToUnixTimeSeconds()
  [IO.File]::WriteAllText($statusPath,($status|ConvertTo-Json -Depth 8),[Text.UTF8Encoding]::new($false))
 }
}
if(-not $StopServices){Write-Output 'Recovery supervisor paused and stopped. Existing services remain available.';exit 0}
# Stop intake/scheduling first; these scripts only own their exact bound ports.
foreach($entry in @(@{Port=18880;Script='assistant/monitor_worker.py'},@{Port=18877;Script='assistant/text_bridge.py'},@{Port=18878;Script='assistant/qq_bridge.py'})){
 $owner=Get-SourceOwner $entry.Port $entry.Script
 if($owner){Stop-Process -Id $owner.ProcessId}
}
$runtime=Get-SourceOwner 18882 'assistant/agent_runtime/server.py'
if($runtime){
 $secret=[IO.File]::ReadAllText((Join-Path $repoRoot 'data/assistant/agent-runtime/token')).Trim()
 $headers=@{Authorization='Bearer '+$secret}
 $jobs=(Invoke-RestMethod 'http://127.0.0.1:18882/jobs' -Headers $headers -TimeoutSec 5).jobs
 foreach($job in $jobs | Where-Object {-not $Drain -and $_.status -in @('running','queued')}){
  Invoke-RestMethod 'http://127.0.0.1:18882/jobs/cancel' -Method Post -Headers $headers -ContentType 'application/json' -Body (@{id=$job.id}|ConvertTo-Json) -TimeoutSec 5 | Out-Null
 }
 for($attempt=0;$attempt -lt 30;$attempt++){
  $status=Invoke-RestMethod 'http://127.0.0.1:18882/status' -Headers $headers -TimeoutSec 5
  if(-not $status.active_job_ids.Count){break}
  Start-Sleep -Seconds 1
 }
 $currentRuntime=Get-SourceOwner 18882 'assistant/agent_runtime/server.py'
 if($currentRuntime -and $currentRuntime.ProcessId -eq $runtime.ProcessId){Stop-Process -Id $runtime.ProcessId}
}
$guance=Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 18765 -State Listen -ErrorAction SilentlyContinue
if($guance){
 $identity=Invoke-RestMethod 'http://127.0.0.1:18765/api/state' -TimeoutSec 5
 if($identity.app_id -ne 'local.etf.observer' -or $identity.source_root -ne $repoRoot -or $identity.data_dir -ne (Join-Path $repoRoot 'data') -or $identity.pid -ne $guance.OwningProcess){throw 'Guance source identity mismatch; it was not stopped.'}
 Invoke-RestMethod 'http://127.0.0.1:18765/api/shutdown' -Method Post -Headers @{'X-App-Token'=$identity.csrf} -ContentType 'application/json' -Body '{}' -TimeoutSec 5 | Out-Null
}
Write-Output 'Repository services stopped; sessions, messages and bindings retained. Login startup is configured separately.'
