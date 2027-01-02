# Build, package and verify only Vortex Bridge. No game or manager is started.
param([Parameter(Mandatory)][string]$Sdk, [string]$Python = "python.exe",
      [string]$Autotest = "$PSScriptRoot/../../../skyrim-autotest",
      [string]$Node = "node.exe")
$ErrorActionPreference = 'Stop'
$pythonExe = (Get-Command $Python -CommandType Application | Select-Object -First 1).Source
$nodeExe = (Get-Command $Node -CommandType Application | Select-Object -First 1).Source
$source = (Resolve-Path -LiteralPath $Sdk).Path
$archive = Join-Path $source 'qtbase-everywhere-src-6.7.1.tar.xz'
$previous = $env:TEMP, $env:TMP
try {
    $work = New-Item -ItemType Directory -Force "$PSScriptRoot/../../target"
    $env:TEMP = $env:TMP = $work.FullName
    & "$PSScriptRoot/vortex_build.ps1" -Sdk $source -Autotest $Autotest -Python $pythonExe
    & $pythonExe -I -B -X utf8 "$PSScriptRoot/pack_vortex.py" $archive
    if ($LASTEXITCODE) { throw 'Vortex Bridge packaging failed' }
    & $pythonExe -I -B -X utf8 "$PSScriptRoot/../src/test/vortex/check_package.py" $nodeExe
    if ($LASTEXITCODE) { throw 'Vortex Bridge verification failed' }
} finally {
    $env:TEMP, $env:TMP = $previous
}
