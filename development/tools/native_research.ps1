param([Parameter(Mandatory)][string]$Sdk, [string]$Python = "python.exe",
      [string]$Autotest = "$PSScriptRoot/../../../skyrim-autotest")
$ErrorActionPreference = 'Stop'
$readers = (Resolve-Path $Autotest).Path
$qt = Join-Path (Resolve-Path $Sdk) '6.7.1/msvc2019_64'
$src = (Resolve-Path "$PSScriptRoot/../src/main/mo2").Path
$tests = (Resolve-Path "$PSScriptRoot/../src/test/native").Path
$out = New-Item -ItemType Directory -Force "$PSScriptRoot/../../target/native-research"
$previous = $env:TEMP, $env:TMP
Push-Location $out
try {
    $env:TEMP = $env:TMP = $out.FullName
    . "$PSScriptRoot/research_common.ps1"
    $includes += "-I$src"
    $sources = @('saved_document','saved_layout','saved_plugins','saved_profiles',
                 'profile_layers','project','downloads','observation','vfs_proof',
                 'generator_inputs','generator_documents','generator_behaviors','bodyslide','parallax')
    $files = $sources.ForEach({"$src\$_.cpp"})
    $objects = $sources.ForEach({"$_.obj"})
    $analysis = @('mesh_archives','installers','generation','compatibility')
    $analyzers = $analysis.ForEach({"$src\$_.cpp"})
    $analysisObjects = $analysis.ForEach({"$_.obj"})
    cl.exe @flags @includes /MP4 /c @files "$src\research_worker.cpp" "$tests\plugins.cpp" "$tests\recheck.cpp" "$tests\binary.cpp" @analyzers
    if ($LASTEXITCODE) { throw 'Native Research compilation failed' }
    link.exe @link /out:research_worker.exe research_worker.obj @objects @analysisObjects
    if ($LASTEXITCODE) { throw 'Native Research link failed' }
    link.exe @link /out:plugins.exe plugins.obj @objects
    if ($LASTEXITCODE) { throw 'Saved reader test link failed' }
    link.exe @link /out:recheck.exe recheck.obj @objects
    if ($LASTEXITCODE) { throw 'Profile recheck test link failed' }
    link.exe @link /out:binary.exe binary.obj
    if ($LASTEXITCODE) { throw 'Binary reader test link failed' }
} finally {
    $env:TEMP, $env:TMP = $previous
    Pop-Location
}
