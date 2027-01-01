param([Parameter(Mandatory)][string]$Sdk, [string]$Python = "python.exe",
      [string]$Autotest = "$PSScriptRoot/../../../skyrim-autotest")
$ErrorActionPreference = 'Stop'
$readers = (Resolve-Path $Autotest).Path
$qt = Join-Path (Resolve-Path $Sdk) '6.7.1/msvc2019_64'
$src = (Resolve-Path "$PSScriptRoot/../src/main/native").Path
$tests = (Resolve-Path "$PSScriptRoot/../src/test/native").Path
$out = New-Item -ItemType Directory -Force "$PSScriptRoot/../../target/native-research"
$previous = $env:TEMP, $env:TMP
Push-Location $out
try {
    $env:TEMP = $env:TMP = $out.FullName
    & $Python -I -B "$PSScriptRoot/native_contract.py" $readers reader_version.h
    if ($LASTEXITCODE) { throw 'Reader contract generation failed' }
    & $Python -I -B "$PSScriptRoot/native_casefold.py" casefold.inc
    if ($LASTEXITCODE) { throw 'Case folding table generation failed' }
    $sources = @('local_input','saved_document','saved_layout','saved_plugins','saved_profiles','text',
                 'profile_layers','project','downloads','observation','vfs_proof',
                 'generator_inputs','generator_documents','generator_behaviors','bodyslide','parallax')
    $files = $sources.ForEach({"$src\$_.cpp"})
    $objects = $sources.ForEach({"$_.obj"})
    $flags = @('/nologo','/MD','/std:c++20','/EHsc','/utf-8','/O2','/W4','/Zc:__cplusplus','/permissive-','/DNOMINMAX','/DQT_NO_DEBUG')
    $includes = @("-I$qt\include","-I$qt\include\QtCore","-I$src","-I.")
    $binary = @('compression','archives','records','vmad','pex')
    $readers = $binary.ForEach({"$src\$_.cpp"})
    $readerObjects = $binary.ForEach({"$_.obj"})
    $analysis = @('assets','mesh_archives','plugin_order','forms','content','history','bindings',
                  'interfaces','distributions','configuration','meshes','installers','generation','compatibility')
    $analyzers = $analysis.ForEach({"$src\$_.cpp"})
    $analysisObjects = $analysis.ForEach({"$_.obj"})
    cl.exe @flags @includes /MP4 /c @files "$src\research_worker.cpp" "$tests\plugins.cpp" "$tests\recheck.cpp" "$tests\binary.cpp" @readers @analyzers
    if ($LASTEXITCODE) { throw 'Native Research compilation failed' }
    $link = @('/nologo','/Brepro',"/LIBPATH:$qt\lib",'Qt6Core.lib')
    link.exe @link /out:research_worker.exe research_worker.obj @objects @readerObjects @analysisObjects
    if ($LASTEXITCODE) { throw 'Native Research link failed' }
    link.exe @link /out:plugins.exe plugins.obj @objects
    if ($LASTEXITCODE) { throw 'Saved reader test link failed' }
    link.exe @link /out:recheck.exe recheck.obj @objects
    if ($LASTEXITCODE) { throw 'Profile recheck test link failed' }
    link.exe @link /out:binary.exe binary.obj @readerObjects text.obj local_input.obj
    if ($LASTEXITCODE) { throw 'Binary reader test link failed' }
} finally {
    $env:TEMP, $env:TMP = $previous
    Pop-Location
}
