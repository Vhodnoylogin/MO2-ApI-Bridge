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
    . "$PSScriptRoot/research_common.ps1"
    $units = @('main','rules','files','deployment')
    $files = $units.ForEach({"$src\$_.cpp"})
    $objects = $units.ForEach({"$_.obj"})
    cl.exe @flags @includes /MP4 /c @files
    if ($LASTEXITCODE) { throw 'Vortex Bridge compilation failed' }
    link.exe @link /out:vortex-bridge.exe @objects
    if ($LASTEXITCODE) { throw 'Vortex Bridge link failed' }
    Copy-Item -LiteralPath "$qt/bin/Qt6Core.dll" -Destination .
    & .\vortex-bridge.exe --help
    if ($LASTEXITCODE) { throw 'Vortex Bridge startup failed' }
} finally {
    $env:TEMP, $env:TMP = $previous
    Pop-Location
}
