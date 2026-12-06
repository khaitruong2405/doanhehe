param([string]$Port='COM10',[switch]$Confirmed)
$ErrorActionPreference='Stop'
if(-not $Confirmed){throw 'No flash performed. Confirm board/port and explicitly pass -Confirmed to flash.'}
& (Join-Path $PSScriptRoot 'scripts\idf.ps1') -Action flash -Port $Port
exit $LASTEXITCODE
