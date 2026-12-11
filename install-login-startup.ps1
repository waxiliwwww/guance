param([switch]$Remove,[switch]$Preview,[Parameter(DontShow)][string]$StartupDirectory='',[Parameter(DontShow)][string]$Python='')
$ErrorActionPreference='Stop'
$repoRoot=[IO.Path]::GetFullPath($PSScriptRoot)
if(-not $StartupDirectory){$StartupDirectory=[Environment]::GetFolderPath('Startup')}
$shortcutPath=Join-Path $StartupDirectory 'Guance Assistant.lnk'
$shell=New-Object -ComObject WScript.Shell
$powerShell=Join-Path ([Environment]::GetFolderPath('System')) 'WindowsPowerShell/v1.0/powershell.exe'
$arguments='-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -WindowStyle Hidden -File "'+(Join-Path $repoRoot 'start-supervisor.ps1')+'" -NoBrowser'
if(Test-Path -LiteralPath $shortcutPath){
 $existing=$shell.CreateShortcut($shortcutPath)
 if($existing.TargetPath -ne $powerShell -or $existing.Arguments -ne $arguments){throw 'Existing startup shortcut belongs to another source; no overwrite or removal was performed.'}
}
if($Preview){Write-Output (@{startup_shortcut=$shortcutPath;target=$powerShell;arguments=$arguments;remove=[bool]$Remove}|ConvertTo-Json);exit 0}
if($Remove){
 if(Test-Path -LiteralPath $shortcutPath){Remove-Item -LiteralPath $shortcutPath}
 $state=Join-Path $repoRoot 'data/assistant/supervisor';New-Item -ItemType Directory -Force $state | Out-Null
 [IO.File]::WriteAllText((Join-Path $state 'login-startup.json'),(@{enabled=$false;shortcut=$shortcutPath;source_root=$repoRoot;updated=[DateTimeOffset]::Now.ToUnixTimeSeconds()}|ConvertTo-Json),[Text.UTF8Encoding]::new($false))
 Write-Output 'Current-user login startup removed. Running services were not stopped.';exit 0
}
New-Item -ItemType Directory -Force $StartupDirectory | Out-Null
if(-not $Python){$Python=Join-Path $repoRoot '.venv/Scripts/python.exe'}
if(-not(Test-Path -LiteralPath $Python)){throw 'Prepare the repository Python environment before installing login startup.'}
& $Python (Join-Path $repoRoot 'assistant/supervisor.py') --capture-tools
if($LASTEXITCODE -ne 0){throw 'Could not save local executable locations.'}
$shortcut=$shell.CreateShortcut($shortcutPath);$shortcut.TargetPath=$powerShell;$shortcut.Arguments=$arguments
$shortcut.WorkingDirectory=$repoRoot;$shortcut.WindowStyle=7;$shortcut.Description='Guance local assistant and background recovery';$shortcut.Save()
$state=Join-Path $repoRoot 'data/assistant/supervisor';New-Item -ItemType Directory -Force $state | Out-Null
[IO.File]::WriteAllText((Join-Path $state 'login-startup.json'),(@{enabled=$true;shortcut=$shortcutPath;source_root=$repoRoot;updated=[DateTimeOffset]::Now.ToUnixTimeSeconds()}|ConvertTo-Json),[Text.UTF8Encoding]::new($false))
Write-Output 'Current-user login startup installed. No administrator task or desktop automation was created.'
