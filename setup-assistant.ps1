param([switch]$NoStart)
$ErrorActionPreference='Stop'
$repoRoot=[IO.Path]::GetFullPath($PSScriptRoot)
foreach($tool in @('python','node','npm','codex')){
 if(-not(Get-Command $tool -ErrorAction SilentlyContinue)){throw "Install $tool and add it to PATH first. Codex must already be logged in."}
}
$python=Join-Path $repoRoot '.venv/Scripts/python.exe'
if(-not(Test-Path -LiteralPath $python)){
 & python -m venv (Join-Path $repoRoot '.venv')
 if($LASTEXITCODE -ne 0){throw 'Could not create Python environment.'}
}
& $python -m pip install -r (Join-Path $repoRoot 'requirements-assistant.txt') -r (Join-Path $repoRoot 'requirements-market.txt') -r (Join-Path $repoRoot 'requirements-research.txt')
if($LASTEXITCODE -ne 0){throw 'Could not install assistant Python dependencies.'}
Push-Location (Join-Path $repoRoot 'assistant')
try { & npm ci; if($LASTEXITCODE -ne 0){throw 'Could not install channel Node dependencies.'} } finally { Pop-Location }
# The installer discovers an existing instance; never silently relocates it.
$skillHome=if($env:CODEX_HOME){$env:CODEX_HOME}else{Join-Path $env:USERPROFILE '.codex'}
$guide=Join-Path $skillHome 'skills/agent-collaboration-guide'
if(-not(Test-Path -LiteralPath (Join-Path $guide 'SKILL.md'))){
 if(Get-Command git -ErrorAction SilentlyContinue){
  & git clone https://github.com/waxiliwwww/agent-collaboration-guide.git $guide
  if($LASTEXITCODE -ne 0){Write-Warning 'Collaboration skill installation failed; chat remains available without it.'}
 }else{Write-Warning 'Install git or agent-collaboration-guide to enable the collaboration skill; chat remains available.'}
}
& $python -X utf8 (Join-Path $repoRoot 'assistant/install_instance.py') --code-root (Join-Path $repoRoot 'assistant')
if($LASTEXITCODE -ne 0){throw 'Could not prepare assistant instance; inspect the error above.'}
if(-not $NoStart){ & (Join-Path $repoRoot 'start-supervisor.ps1') -NoBrowser }
