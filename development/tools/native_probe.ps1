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
    $native = "$src/../../main/native"
    $includes += "-I$native"
    cl.exe @flags @includes /MP /c "$native\download_state.cpp" "$native\download_channel.cpp" "$native\download_monitor.cpp" "$src\live.cpp" "$src\channel.cpp" "$src\monitor.cpp"
    if ($LASTEXITCODE) { throw 'Download monitor compilation failed' }
    foreach ($role in 'BRIDGE','RESEARCH','INSTALLER') {
        $extra = @()
        if ($role -eq 'BRIDGE') { $extra = @('live.obj','download_state.obj','download_channel.obj','download_monitor.obj') }
        & "$qt\bin\moc.exe" @includes "-D$role" "$src\probe.cpp" -o probe.moc
        if ($LASTEXITCODE) { throw 'moc failed' }
        cl.exe @flags @includes /LD "/D$role" "$src\probe.cpp" @extra "/Fe:probe_$role.dll" @libs
        if ($LASTEXITCODE) { throw "Failed to compile $role" }
    }
    cl.exe @flags @includes "$src\load.cpp" @libs
    if ($LASTEXITCODE) { throw 'Loader compilation failed' }
    & $Python -I -B "$PSScriptRoot/native_casefold.py" casefold.inc
    if ($LASTEXITCODE) { throw 'Case folding table generation failed' }
    cl.exe @flags @includes /MP "$src\plugins.cpp" "$native\saved_plugins.cpp" "$native\text.cpp" "$native\saved_document.cpp" @libs
    if ($LASTEXITCODE) { throw 'Plugin test compilation failed' }
    cl.exe /nologo channel.obj download_state.obj download_channel.obj @libs
    if ($LASTEXITCODE) { throw 'Channel link failed' }
    cl.exe /nologo monitor.obj download_state.obj download_channel.obj download_monitor.obj @libs
    if ($LASTEXITCODE) { throw 'Monitor link failed' }
    $env:Path = "$hostDir;$hostDir\dlls;$env:Path"
    .\monitor.exe
    if ($LASTEXITCODE) { throw "Download monitor test failed $LASTEXITCODE" }
    .\load.exe .\probe_BRIDGE.dll .\probe_RESEARCH.dll .\probe_INSTALLER.dll
    if ($LASTEXITCODE) { throw "Load test failed $LASTEXITCODE" }
} finally {
    $env:Path, $env:TEMP, $env:TMP = $previous
    Pop-Location
}
