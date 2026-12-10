param(
    [ValidateSet('build', 'flash', 'monitor', 'menuconfig', 'size', 'reconfigure')]
    [string]$Action = 'build',
    [string]$Port = 'COM6',
    [string]$BuildDirectory = 'build_dynamic_profile'
)
$ErrorActionPreference = 'Stop'
$taskProject = Split-Path -Parent $PSScriptRoot
$taskPackages = Join-Path $env:USERPROFILE '.platformio\packages'
if (-not $env:IDF_PATH) {
    $env:IDF_PATH = Join-Path $taskPackages 'framework-espidf'
}
if (-not (Test-Path -LiteralPath (Join-Path $env:IDF_PATH 'tools\idf.py'))) {
    throw 'ESP-IDF not found. Open an ESP-IDF terminal or configure IDF_PATH.'
}
if (-not $env:IDF_PYTHON_ENV_PATH) {
    $env:IDF_TOOLS_PATH = Join-Path $taskProject '.tools'
    $env:IDF_PYTHON_ENV_PATH = Join-Path $env:IDF_TOOLS_PATH 'python_env\idf5.5_py3.11_env'
}
$taskPython = Join-Path $env:IDF_PYTHON_ENV_PATH 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $taskPython)) {
    throw 'ESP-IDF Python environment missing. Install ESP-IDF Python dependencies first.'
}
$taskPaths = @(
    (Join-Path $env:IDF_PYTHON_ENV_PATH 'Scripts'),
    (Join-Path $taskPackages 'toolchain-xtensa-esp-elf\bin'),
    (Join-Path $taskPackages 'toolchain-esp32ulp\bin'),
    (Join-Path $taskPackages 'tool-cmake\bin'),
    (Join-Path $taskPackages 'tool-ninja')
) | Where-Object { Test-Path -LiteralPath $_ }
$env:PATH = ($taskPaths -join ';') + ';' + $env:PATH
if (-not $env:ESP_ROM_ELF_DIR) {
    $taskRomElfs = Join-Path $taskPackages 'tool-esp-rom-elfs'
    if (Test-Path -LiteralPath $taskRomElfs) { $env:ESP_ROM_ELF_DIR = $taskRomElfs }
}
$taskArgs = @('-C', $taskProject, '-B', (Join-Path $taskProject $BuildDirectory))
if ($Action -in @('flash', 'monitor')) { $taskArgs += @('-p', $Port) }
$taskArgs += $Action
& $taskPython (Join-Path $env:IDF_PATH 'tools\idf.py') @taskArgs
exit $LASTEXITCODE
