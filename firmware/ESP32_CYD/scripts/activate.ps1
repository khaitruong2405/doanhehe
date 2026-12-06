param([switch]$e)
$taskProject=Split-Path -Parent $PSScriptRoot
$taskPackages=Join-Path $env:USERPROFILE '.platformio\packages'
$env:IDF_PATH=Join-Path $taskPackages 'framework-espidf'
$env:IDF_TOOLS_PATH=Join-Path (Split-Path -Parent $taskProject) 'ESP_S3_CAMERA\.tools'
$env:IDF_PYTHON_ENV_PATH=Join-Path $env:IDF_TOOLS_PATH 'python_env\idf5.5_py3.11_env'
$env:PYTHON=Join-Path $env:IDF_PYTHON_ENV_PATH 'Scripts\python.exe'
$env:IDF_COMPONENT_MANAGER='0'
$env:ESP_ROM_ELF_DIR=Join-Path $taskPackages 'tool-esp-rom-elfs'
$taskBins=@('toolchain-xtensa-esp-elf\bin','toolchain-esp32ulp\bin','toolchain-riscv32-esp\bin','tool-xtensa-esp-elf-gdb\bin','tool-riscv32-esp-elf-gdb\bin','tool-openocd-esp32\bin','tool-cmake\bin','tool-ninja') | ForEach-Object {Join-Path $taskPackages $_} | Where-Object {Test-Path -LiteralPath $_}
$taskPrefix=(Join-Path $env:IDF_PYTHON_ENV_PATH 'Scripts')+';'+($taskBins -join ';')+';'+(Join-Path $env:IDF_PATH 'tools')
$env:PATH=$taskPrefix+';'+$env:PATH
if(-not (Test-Path -LiteralPath $env:PYTHON)){throw 'Existing ESP-IDF Python environment not found.'}
if($e) {
 foreach($name in @('IDF_PATH','IDF_TOOLS_PATH','IDF_PYTHON_ENV_PATH','PYTHON','ESP_ROM_ELF_DIR','IDF_COMPONENT_MANAGER','PATH')){Write-Output ($name+'='+[Environment]::GetEnvironmentVariable($name))}
} else {
 function global:idf.py { & $env:PYTHON (Join-Path $env:IDF_PATH 'tools\idf.py') @args }
 function global:idf { & $env:PYTHON (Join-Path $env:IDF_PATH 'tools\idf.py') @args }
 Write-Host 'ESP-IDF 5.5.0 activated (existing SDK; LVGL unchanged).'
}
