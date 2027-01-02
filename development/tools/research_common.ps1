# Build the same static library inside either product's private output directory.
# Called with dot sourcing so both targets use identical includes, flags and Qt ABI.
$common = (Resolve-Path "$PSScriptRoot/../src/main/common").Path
& $Python -I -B "$PSScriptRoot/native_contract.py" $readers reader_version.h
if ($LASTEXITCODE) { throw 'Reader contract generation failed' }
& $Python -I -B "$PSScriptRoot/native_casefold.py" casefold.inc
if ($LASTEXITCODE) { throw 'Case folding table generation failed' }
$flags = @('/nologo','/MD','/std:c++20','/EHsc','/utf-8','/O2','/W4','/Zc:__cplusplus','/permissive-','/DNOMINMAX','/DQT_NO_DEBUG')
$includes = @("-I$qt\include","-I$qt\include\QtCore","-I$common","-I.")
$units = @('local_input','text','inventory','compression','archives','records','vmad','pex',
           'assets','plugin_order','forms','content','history','bindings','interfaces',
           'distributions','configuration','meshes','review')
$files = $units.ForEach({"$common\$_.cpp"})
$objects = $units.ForEach({"$_.obj"})
cl.exe @flags @includes /MP4 /c @files
if ($LASTEXITCODE) { throw 'Common Research compilation failed' }
lib.exe /nologo /out:research_common.lib @objects
if ($LASTEXITCODE) { throw 'Common Research library failed' }
$link = @('/nologo','/Brepro',"/LIBPATH:$qt\lib",'Qt6Core.lib','research_common.lib')
