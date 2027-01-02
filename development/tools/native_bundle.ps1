# Build both native packages in an x64 Visual Studio Developer PowerShell.
# No running manager, installed Bridge, personal profiles or game are needed.
param(
    [Parameter(Mandatory)][string]$Sdk,
    [Parameter(Mandatory)][string]$Mo2,
    [Parameter(Mandatory)][string]$SevenZip,
    [string]$Autotest = "$PSScriptRoot/../../../skyrim-autotest",
    [string]$Python = 'python.exe',
    [string]$Previous,
    [string]$StockOpenVR
)
$ErrorActionPreference = 'Stop'
$pythonExe = (Get-Command $Python -CommandType Application).Source
$source = (Resolve-Path -LiteralPath $Sdk).Path
$manager = (Resolve-Path -LiteralPath $Mo2).Path
$readerRepo = (Resolve-Path -LiteralPath $Autotest).Path
$seven = (Resolve-Path -LiteralPath $SevenZip).Path
$earlier = @()
if ($Previous) { $earlier = @('--previous', (Resolve-Path -LiteralPath $Previous).Path) }
$tests = (Resolve-Path -LiteralPath "$PSScriptRoot/../src/test/native").Path
$work = New-Item -ItemType Directory -Force "$PSScriptRoot/../../target"
$previousEnv = $env:Path, $env:TEMP, $env:TMP
try {
    $env:TEMP = $env:TMP = $work.FullName
    $env:Path = "$(Split-Path -Parent $seven);$env:Path"
    & $pythonExe -I -B "$tests/check_modules.py"
    if ($LASTEXITCODE) { throw 'Module boundary check failed' }
    & "$PSScriptRoot/native_research.ps1" -Sdk $source -Autotest $readerRepo -Python $pythonExe
    & "$PSScriptRoot/native_probe.ps1" -Sdk $source -Mo2 $manager -Python $pythonExe -StockOpenVR $StockOpenVR
    $env:Path = "$manager;$manager\dlls;$env:Path"
    & "$work/native/host_config_check.exe"
    if ($LASTEXITCODE) { throw 'Configuration and module layout check failed' }
    & $pythonExe -I -B -X utf8 "$tests/check_reference.py" $readerRepo
    if ($LASTEXITCODE) { throw 'Native reference comparison failed' }
    & $pythonExe -I -B -X utf8 "$PSScriptRoot/pack_native.py" --seven-zip $seven
    if ($LASTEXITCODE) { throw 'Native package build failed' }
    & $pythonExe -I -B -X utf8 "$tests/check_package.py" --seven-zip $seven @earlier
    if ($LASTEXITCODE) { throw 'Native package installation check failed' }
} finally {
    $env:Path, $env:TEMP, $env:TMP = $previousEnv
}
