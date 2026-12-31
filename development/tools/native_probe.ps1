param([Parameter(Mandatory)][string]$Sdk, [Parameter(Mandatory)][string]$Mo2, [string]$Python = "python.exe")
$ErrorActionPreference = 'Stop'
$qt = Join-Path (Resolve-Path $Sdk) '6.7.1/msvc2019_64'
$ui = Join-Path (Resolve-Path $Sdk) 'uibase/src'
$src = (Resolve-Path "$PSScriptRoot/../src/test/native").Path
$hostDir = (Resolve-Path $Mo2).Path
$dll = "$hostDir\uibase.dll"
if ((Get-FileHash $dll).Hash -ne 'E2B468C7115DCB14A234A469551D8FDD68063D4901B132D7608C1C2A07867503') { throw 'Unexpected UIBase' }
$out = New-Item -ItemType Directory -Force "$PSScriptRoot/../../target/native"
$previous = $env:Path, $env:TEMP, $env:TMP
Push-Location $out
try {
    $env:TEMP = $env:TMP = $out.FullName
    $exports = dumpbin /nologo /exports $dll | ForEach-Object {
        if ($_ -match '^\s*\d+\s+[0-9A-F]+\s+[0-9A-F]+\s+(\?\S+)') { $Matches[1] }
    }
    if (!$exports) { throw 'No UIBase exports' }
    @('LIBRARY uibase.dll','EXPORTS') + $exports | Set-Content -Encoding ascii uibase.def
    lib.exe /nologo /machine:x64 /def:uibase.def /out:uibase.lib
    if ($LASTEXITCODE) { throw 'Import library failed' }
    $includes = @("-I$ui","-I$ui/game_features","-I$qt\include","-I.") + @('QtCore','QtGui','QtWidgets').ForEach({"-I$qt\include\$_"})
    $flags = @('/nologo','/MD','/std:c++20','/EHsc','/utf-8','/Zc:__cplusplus','/permissive-','/DNOMINMAX','/DQT_NO_DEBUG')
    $libs = @('/link',"/LIBPATH:$qt\lib",'Qt6Widgets.lib','Qt6Gui.lib','Qt6Core.lib','uibase.lib')
    foreach ($role in 'BRIDGE','RESEARCH','INSTALLER') {
        & "$qt\bin\moc.exe" @includes "-D$role" "$src\probe.cpp" -o probe.moc
        if ($LASTEXITCODE) { throw 'moc failed' }
        cl.exe @flags @includes /LD "/D$role" "$src\probe.cpp" "/Fe:probe_$role.dll" @libs
        if ($LASTEXITCODE) { throw "Failed to compile $role" }
    }
    cl.exe @flags @includes "$src\load.cpp" @libs
    if ($LASTEXITCODE) { throw 'Loader compilation failed' }
    & $Python -I -B "$PSScriptRoot/native_casefold.py" casefold.inc
    if ($LASTEXITCODE) { throw 'Case folding table generation failed' }
    $native = "$src/../../main/native"
    cl.exe @flags @includes "-I$native" "$src\plugins.cpp" "$native\saved_plugins.cpp" @libs
    if ($LASTEXITCODE) { throw 'Plugin test compilation failed' }
    cl.exe @flags @includes "-I$native" /MP /c "$native\download_state.cpp" "$native\download_channel.cpp" "$src\channel.cpp"
    if ($LASTEXITCODE) { throw 'Channel compilation failed' }
    cl.exe /nologo channel.obj download_state.obj download_channel.obj @libs
    if ($LASTEXITCODE) { throw 'Channel link failed' }
    $env:Path = "$hostDir;$hostDir\dlls;$env:Path"
    .\load.exe .\probe_BRIDGE.dll .\probe_RESEARCH.dll .\probe_INSTALLER.dll
    if ($LASTEXITCODE) { throw "Load test failed $LASTEXITCODE" }
} finally {
    $env:Path, $env:TEMP, $env:TMP = $previous
    Pop-Location
}
