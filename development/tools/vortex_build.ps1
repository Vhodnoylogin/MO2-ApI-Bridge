# Standalone build. No copy of MO2, UIBase or running manager required.
param([Parameter(Mandatory)][string]$Sdk, [string]$Python = "python.exe",
      [string]$Autotest = "$PSScriptRoot/../../../skyrim-autotest")
$ErrorActionPreference = 'Stop'
$readers = (Resolve-Path $Autotest).Path
$qt = Join-Path (Resolve-Path $Sdk) '6.7.1/msvc2019_64'
$src = (Resolve-Path "$PSScriptRoot/../src/main/vortex").Path
$out = New-Item -ItemType Directory -Force "$PSScriptRoot/../../target/vortex"
$previous = $env:TEMP, $env:TMP
Push-Location $out
try {
    $env:TEMP = $env:TMP = $out.FullName
    & $Python -I -B "$PSScriptRoot/../src/test/native/check_modules.py" vortex
    if ($LASTEXITCODE) { throw 'Module boundary check failed' }
    . "$PSScriptRoot/research_common.ps1"
    $units = @('main','rules','files','deployment','viewer')
    $files = $units.ForEach({"$src\$_.cpp"})
    $objects = $units.ForEach({"$_.obj"})
    cl.exe @flags @includes /MP4 /c @files
    if ($LASTEXITCODE) { throw 'Vortex Bridge compilation failed' }
    link.exe @link /subsystem:windows /entry:wmainCRTStartup /out:vortex-bridge.exe @objects user32.lib gdi32.lib comdlg32.lib comctl32.lib
    if ($LASTEXITCODE) { throw 'Vortex Bridge link failed' }
    Copy-Item -LiteralPath "$qt/bin/Qt6Core.dll" -Destination .
    & .\vortex-bridge.exe --help | Write-Output
    if ($LASTEXITCODE) { throw 'Vortex Bridge startup failed' }
    $test = (Resolve-Path "$PSScriptRoot/../src/test/vortex/viewer_check.cpp").Path
    cl.exe @flags @includes "-I$src" /c $test
    if ($LASTEXITCODE) { throw 'Viewer check compilation failed' }
    link.exe @link /out:viewer-check.exe viewer_check.obj rules.obj user32.lib gdi32.lib comdlg32.lib comctl32.lib
    if ($LASTEXITCODE) { throw 'Viewer check link failed' }
    & .\viewer-check.exe
    if ($LASTEXITCODE) { throw 'Viewer check failed' }
} finally {
    $env:TEMP, $env:TMP = $previous
    Pop-Location
}
