$ErrorActionPreference='Stop'
& (Join-Path $PSScriptRoot 'scripts\idf.ps1') -Action build
exit $LASTEXITCODE
