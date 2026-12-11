param([switch]$Remove,[switch]$Preview,[Parameter(DontShow)][string]$StartupDirectory='',[Parameter(DontShow)][string]$Python='')
$ErrorActionPreference='Stop'
$repoRoot=[IO.Path]::GetFullPath($PSScriptRoot)
if(-not $StartupDirectory){$StartupDirectory=[Environment]::GetFolderPath('Startup')}
$shortcutPath=Join-Path $StartupDirectory 'Guance Assistant.lnk'
$shell=New-Object -ComObject WScript.Shell
if(-not $Python){$Python=Join-Path $repoRoot '.venv/Scripts/python.exe'}
$target=Join-Path (Split-Path $Python -Parent) 'pythonw.exe'
$arguments='"'+(Join-Path $repoRoot 'assistant/supervisor.py')+'" --python "'+$Python+'"'
if(Test-Path -LiteralPath $shortcutPath){
 $existing=$shell.CreateShortcut($shortcutPath)
 if($existing.TargetPath -ne $target -or $existing.Arguments -ne $arguments){throw 'Existing startup shortcut belongs to another source; no overwrite or removal was performed.'}
}
if($Preview){Write-Output (@{startup_shortcut=$shortcutPath;target=$target;arguments=$arguments;remove=[bool]$Remove}|ConvertTo-Json);exit 0}
if($Remove){
 if(Test-Path -LiteralPath $shortcutPath){Remove-Item -LiteralPath $shortcutPath}
 $state=Join-Path $repoRoot 'data/assistant/supervisor';New-Item -ItemType Directory -Force $state | Out-Null
 [IO.File]::WriteAllText((Join-Path $state 'login-startup.json'),(@{enabled=$false;shortcut=$shortcutPath;source_root=$repoRoot;updated=[DateTimeOffset]::Now.ToUnixTimeSeconds()}|ConvertTo-Json),[Text.UTF8Encoding]::new($false))
 Write-Output 'Current-user login startup removed. Running services were not stopped.';exit 0
}
New-Item -ItemType Directory -Force $StartupDirectory | Out-Null
if(-not(Test-Path -LiteralPath $Python) -or -not(Test-Path -LiteralPath $target)){throw 'Prepare the repository Python/pythonw environment before installing login startup.'}
& $Python (Join-Path $repoRoot 'assistant/supervisor.py') --capture-tools
if($LASTEXITCODE -ne 0){throw 'Could not save local executable locations.'}
$shortcut=$shell.CreateShortcut($shortcutPath);$shortcut.TargetPath=$target;$shortcut.Arguments=$arguments
$shortcut.WorkingDirectory=$repoRoot;$shortcut.WindowStyle=7;$shortcut.Description='Guance local assistant and background recovery';$shortcut.Save()
$state=Join-Path $repoRoot 'data/assistant/supervisor';New-Item -ItemType Directory -Force $state | Out-Null
[IO.File]::WriteAllText((Join-Path $state 'login-startup.json'),(@{enabled=$true;shortcut=$shortcutPath;source_root=$repoRoot;updated=[DateTimeOffset]::Now.ToUnixTimeSeconds()}|ConvertTo-Json),[Text.UTF8Encoding]::new($false))
Write-Output 'Current-user login startup installed. No administrator task or desktop automation was created.'
