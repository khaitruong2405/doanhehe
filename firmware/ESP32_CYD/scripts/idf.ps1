param(
 [ValidateSet('build','flash','monitor','menuconfig','size','reconfigure')][string]$Action='build',
 [string]$Port='COM10',
 [string]$BuildDirectory='build_watchdog_fix'
)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'activate.ps1')
$taskProject=Split-Path -Parent $PSScriptRoot
$taskArgs=@('-C',$taskProject,'-B',(Join-Path $taskProject $BuildDirectory))
if($Action -in @('flash','monitor')){$taskArgs+=@('-p',$Port)}
$taskArgs+=$Action
& $env:PYTHON (Join-Path $env:IDF_PATH 'tools\idf.py') @taskArgs
exit $LASTEXITCODE
