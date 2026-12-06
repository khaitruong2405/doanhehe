param(
 [string]$CydIP='192.168.1.196',
 [ValidateSet('Status','Silence','Beep')][string]$Mode='Status'
)
$ErrorActionPreference='Stop'
$taskRoot=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\..'))
$taskConfig=Get-Content -LiteralPath (Join-Path $taskRoot 'mang_chung\config\gateway.local.json') -Raw | ConvertFrom-Json
$taskHeaders=@{'X-ADAS-Key'=$taskConfig.token}
$taskUri="http://$CydIP/api/voice"
if($Mode -ne 'Status') {
 $taskAction=@{Silence='test_silence';Beep='test_beep'}[$Mode]
 $taskBody=@{protocol=1;action=$taskAction}|ConvertTo-Json -Compress
 Invoke-RestMethod -Uri $taskUri -Method Post -Headers $taskHeaders -ContentType 'application/json' -Body $taskBody -TimeoutSec 3
}
Invoke-RestMethod -Uri $taskUri -Headers $taskHeaders -TimeoutSec 3
