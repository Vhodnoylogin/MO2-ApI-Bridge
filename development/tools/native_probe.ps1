param(
    [Parameter(Mandatory)][string]$Sdk,
    [Parameter(Mandatory)][string]$Mo2,
    [string]$Python = 'python.exe',
    [string]$StockOpenVR
)
$ErrorActionPreference = 'Stop'
$qt = Join-Path (Resolve-Path $Sdk) '6.7.1/msvc2019_64'
$archiveSdk = (Resolve-Path $Sdk).Path
$ui = Join-Path (Resolve-Path $Sdk) 'uibase/src'
$src = (Resolve-Path "$PSScriptRoot/../src/test/native").Path
$hostDir = (Resolve-Path $Mo2).Path
$modelArgs = @()
if ($StockOpenVR) { $modelArgs = @('--stock-openvr', (Resolve-Path -LiteralPath $StockOpenVR).Path) }
$dll = "$hostDir\uibase.dll"
if ((Get-FileHash $dll).Hash -ne 'E2B468C7115DCB14A234A469551D8FDD68063D4901B132D7608C1C2A07867503') { throw 'Unexpected UIBase' }
$out = New-Item -ItemType Directory -Force "$PSScriptRoot/../../target/native"
$previous = $env:Path, $env:TEMP, $env:TMP
Push-Location $out
try {
    $env:TEMP = $env:TMP = $out.FullName
    & $Python -I -B "$PSScriptRoot/native_casefold.py" casefold.inc
    if ($LASTEXITCODE) { throw 'Case folding table generation failed' }
    & $Python -I -B "$PSScriptRoot/native_defaults.py" native_defaults.inc
    if ($LASTEXITCODE) { throw 'Default configuration generation failed' }
    & $Python -I -B "$PSScriptRoot/native_api.py" $ui $out.FullName
    if ($LASTEXITCODE) { throw 'API documentation and native interface generation failed' }
    $exports = dumpbin /nologo /exports $dll | ForEach-Object {
        if ($_ -match '^\s*\d+\s+[0-9A-F]+\s+[0-9A-F]+\s+(\?\S+)') { $Matches[1] }
    }
    if (!$exports) { throw 'No UIBase exports' }
    @('LIBRARY uibase.dll','EXPORTS') + $exports | Set-Content -Encoding ascii uibase.def
    lib.exe /nologo /machine:x64 /def:uibase.def /out:uibase.lib
    if ($LASTEXITCODE) { throw 'Import library failed' }
    $includes = @("-I$ui","-I$ui/game_features","-I$qt\include","-I.") + @('QtCore','QtGui','QtWidgets','QtConcurrent').ForEach({"-I$qt\include\$_"})
    . "$PSScriptRoot/native_compiler.ps1"
    $libs = @('/link',"/LIBPATH:$qt\lib",'Qt6Widgets.lib','Qt6Gui.lib','Qt6Core.lib','Qt6Concurrent.lib','uibase.lib')
    $native = "$src/../../main/mo2"
    $common = "$src/../../main/common"
    $includes += @("-I$native","-I$common","-I$archiveSdk","-I$archiveSdk\7zip-sdk\CPP")
    $sources = @('download_state','download_channel','download_monitor','research_job','local_input','organizer_read','vfs_export',
                 'catalog','http_input','http_server','operations','json_wire','main_jobs',
                 'research_api','research_selection','session','guarded_close','text',
                 'host_signals','host_controller','host_config','runtime_paths','module_context','research_window','research_details','organizer_lists','plugin_graph','host_files',
                 'mod_observation','mod_analysis','path_analysis','provenance','image_info','programs','program_settings','program_editor','request_values','window_info',
                 'profile_actions','change','order_evidence','plugin_markers','plugin_transitions','order_documents','plugin_actions','order_writer',
                 'native_refresh','mod_actions','install_paths','mod_removal','remove_ui','fomod','fomod_files','fomod_xml','archive_listing','archive_properties','mo2_archive','archive_scan','fomod_live',
                 'install_context','install_payload','install_audit','install_apply','update_policy',
                 'update_inputs','update_response','update_service','nexus_transport',
                 'environment_input','environment_resources','environment_stage','environment_links','manager_bindings','environment_plan','profile_saves','owned_saves','profile_screenshots','profile_preferences','saved_document','profile_selection','managed_profile',
                 'environment_host','environment_guards','environment_service','watchdog','watchdog_ui','guarded_file','environment_return','process_tree','launch_registry')
    $main = $sources.ForEach({
        $folder = if ($_ -in 'local_input','text') { $common } else { $native }
        "$folder\$_.cpp"
    })
    $fixtures = @('live','live_research','channel','monitor','job','http','operation_server','session_server','host_config_check','graph_probe','metadata_probe','path_probe','model_probe','game_probe','program_probe','order_probe','environment_probe','environment_server','save_probe','file_probe','process_probe','installer_probe','update_probe','update_service_probe','benign_tool').ForEach({"$src\$_.cpp"})
    cl.exe @flags @includes /MP4 /c @main @fixtures
    if ($LASTEXITCODE) { throw 'Native plugin compilation failed' }
    $hostObjects = $sources.ForEach({"$_.obj"}) + @('ws2_32.lib','user32.lib')
    foreach ($tool in 'bridge_tool','research_tool','installer_tool','witness','progress_probe') {
        $files = if ($tool -in 'witness','progress_probe') { $src } else { $native }
        & "$qt\bin\moc.exe" @includes "$files\$tool.cpp" -o "$tool.moc"
        if ($LASTEXITCODE) { throw "moc failed for $tool" }
        cl.exe @flags @includes /c "$files\$tool.cpp"
        if ($LASTEXITCODE) { throw "Failed to compile $tool" }
    }
    cl.exe /nologo /LD bridge_tool.obj @hostObjects /Fe:mo2aibridge-native.dll @libs /Brepro
    if ($LASTEXITCODE) { throw 'Native Bridge link failed' }
    cl.exe /nologo /LD research_tool.obj module_context.obj catalog.obj /Fe:mo2aibridge-research.dll @libs /Brepro
    if ($LASTEXITCODE) { throw 'Native Research tool link failed' }
    cl.exe /nologo /LD installer_tool.obj install_paths.obj local_input.obj text.obj module_context.obj catalog.obj /Fe:mo2aibridge-installer.dll @libs /Brepro
    if ($LASTEXITCODE) { throw 'Native installer link failed' }
    cl.exe /nologo /LD witness.obj /Fe:witness.dll @libs /Brepro
    if ($LASTEXITCODE) { throw 'Native witness link failed' }
    cl.exe /nologo model_probe.obj research_details.obj research_selection.obj catalog.obj text.obj local_input.obj @libs
    if ($LASTEXITCODE) { throw 'ParallaxGen view test link failed' }
    cl.exe /nologo game_probe.obj @libs
    if ($LASTEXITCODE) { throw 'Pre-init game probe link failed' }
    cl.exe /nologo progress_probe.obj @libs
    if ($LASTEXITCODE) { throw 'Installer window fixture link failed' }
    cl.exe /nologo host_config_check.obj @hostObjects @libs
    if ($LASTEXITCODE) { throw 'Configuration fixture link failed' }
    foreach ($role in 'BRIDGE','RESEARCH','INSTALLER') {
        $extra = @()
        if ($role -eq 'BRIDGE') { $extra = @('live.obj','download_state.obj','download_channel.obj','download_monitor.obj') }
        if ($role -eq 'RESEARCH') { $extra = @('live_research.obj') + $hostObjects }
        & "$qt\bin\moc.exe" @includes "-D$role" "$src\probe.cpp" -o probe.moc
        if ($LASTEXITCODE) { throw 'moc failed' }
        cl.exe @flags @includes /LD "/D$role" "$src\probe.cpp" @extra "/Fe:probe_$role.dll" @libs
        if ($LASTEXITCODE) { throw "Failed to compile $role" }
    }
    cl.exe @flags @includes "$src\load.cpp" @libs
    if ($LASTEXITCODE) { throw 'Loader compilation failed' }
    cl.exe /nologo benign_tool.obj user32.lib /Fe:bridge-probe.exe /link /SUBSYSTEM:WINDOWS
    if ($LASTEXITCODE) { throw 'Benign tool link failed' }
    cl.exe /nologo process_probe.obj @hostObjects @libs
    if ($LASTEXITCODE) { throw 'Process fixture link failed' }
    cl.exe /nologo file_probe.obj @hostObjects @libs
    if ($LASTEXITCODE) { throw 'Conditional file fixture link failed' }
    cl.exe /nologo environment_server.obj @hostObjects @libs
    if ($LASTEXITCODE) { throw 'Environment HTTP fixture link failed' }
    cl.exe /nologo save_probe.obj @hostObjects @libs
    if ($LASTEXITCODE) { throw 'Save fixture link failed' }
    cl.exe /nologo environment_probe.obj @hostObjects @libs
    if ($LASTEXITCODE) { throw 'Environment fixture link failed' }
    cl.exe /nologo order_probe.obj @hostObjects @libs
    if ($LASTEXITCODE) { throw 'Order fixture link failed' }
    cl.exe /nologo installer_probe.obj @hostObjects @libs
    if ($LASTEXITCODE) { throw 'Installer fixture link failed' }
    cl.exe /nologo update_probe.obj update_policy.obj @libs
    if ($LASTEXITCODE) { throw 'Update policy fixture link failed' }
    cl.exe /nologo update_service_probe.obj @hostObjects @libs
    if ($LASTEXITCODE) { throw 'Update service fixture link failed' }
    cl.exe /nologo program_probe.obj @hostObjects @libs
    if ($LASTEXITCODE) { throw 'Program preview fixture link failed' }
    cl.exe /nologo path_probe.obj @hostObjects @libs
    if ($LASTEXITCODE) { throw 'Path analysis fixture link failed' }
    cl.exe /nologo metadata_probe.obj @hostObjects @libs
    if ($LASTEXITCODE) { throw 'Metadata fixture link failed' }
    cl.exe /nologo graph_probe.obj plugin_graph.obj text.obj @libs
    if ($LASTEXITCODE) { throw 'Plugin graph fixture link failed' }
    cl.exe /nologo channel.obj download_state.obj download_channel.obj @libs
    if ($LASTEXITCODE) { throw 'Channel link failed' }
    cl.exe /nologo monitor.obj download_state.obj download_channel.obj download_monitor.obj @libs
    if ($LASTEXITCODE) { throw 'Monitor link failed' }
    cl.exe /nologo job.obj research_job.obj @libs
    if ($LASTEXITCODE) { throw 'Research job test link failed' }
    $transport = @('http_server.obj','http_input.obj','catalog.obj','ws2_32.lib')
    cl.exe /nologo http.obj @transport @libs
    if ($LASTEXITCODE) { throw 'HTTP comparison fixture link failed' }
    cl.exe /nologo operation_server.obj main_jobs.obj operations.obj json_wire.obj @transport @libs
    if ($LASTEXITCODE) { throw 'HTTP operations fixture link failed' }
    cl.exe /nologo session_server.obj change.obj request_values.obj research_api.obj research_selection.obj session.obj guarded_close.obj text.obj local_input.obj research_job.obj main_jobs.obj operations.obj json_wire.obj @transport @libs
    if ($LASTEXITCODE) { throw 'Research HTTP fixture link failed' }
    $env:Path = "$hostDir;$hostDir\dlls;$env:Path"
    .\model_probe.exe -platform offscreen -platformpluginpath "$qt/plugins/platforms" "$native/../plugin_mo2aibridge/locale"
    if ($LASTEXITCODE) { throw 'ParallaxGen provider selection failed' }
    .\progress_probe.exe -platform offscreen -platformpluginpath "$qt/plugins/platforms"
    if ($LASTEXITCODE) { throw 'Installer window test failed' }
    & "$src/check_paths.ps1" -Binary ./path_probe.exe
    & $Python -I -B -X utf8 "$src/compare_control.py" ./environment_server.exe
    if ($LASTEXITCODE) { throw 'Environment HTTP lifecycle failed' }
    & $Python -I -B -X utf8 "$src/compare_resources.py" ./environment_server.exe
    if ($LASTEXITCODE) { throw 'Registered resource HTTP checks failed' }
    & $Python -I -B -X utf8 "$src/compare_saves.py" ./environment_server.exe
    if ($LASTEXITCODE) { throw 'Owned save HTTP checks failed' }
    & $Python -I -B -X utf8 "$src/compare_guards.py" ./environment_server.exe
    if ($LASTEXITCODE) { throw 'Original files and source verification failed' }
    & $Python -I -B -X utf8 "$src/compare_screenshots.py" ./environment_server.exe
    if ($LASTEXITCODE) { throw 'Private screenshot protection failed' }
    & $Python -I -B -X utf8 "$src/compare_combined.py" ./environment_server.exe
    if ($LASTEXITCODE) { throw 'Combined environment lifecycle failed' }
    if ($StockOpenVR) {
        & $Python -I -B -X utf8 "$src/compare_virtual.py" ./environment_server.exe @modelArgs
        if ($LASTEXITCODE) { throw 'Virtual VR environment checks failed' }
    }
    & $Python -I -B -X utf8 "$src/compare_model_session.py" ./environment_server.exe @modelArgs
    if ($LASTEXITCODE) { throw 'Model-driven launch and observer checks failed' }
    .\save_probe.exe
    if ($LASTEXITCODE) { throw 'Save fixture and custody test failed' }
    .\file_probe.exe
    if ($LASTEXITCODE) { throw 'Conditional file changes failed' }
    .\process_probe.exe
    if ($LASTEXITCODE) { throw "Process proof test failed $LASTEXITCODE" }
    & $Python -I -B -X utf8 "$src/compare_environment.py" ./environment_probe.exe
    if ($LASTEXITCODE) { throw 'Deployment safety comparison failed' }
    & $Python -I -B -X utf8 "$src/compare_order.py" ./order_probe.exe
    if ($LASTEXITCODE) { throw 'Marker comparison failed' }
    .\update_service_probe.exe
    if ($LASTEXITCODE) { throw 'Offline update service failed' }
    & $Python -I -B -X utf8 "$src/compare_updates.py" ./update_probe.exe
    if ($LASTEXITCODE) { throw 'Update policy comparison failed' }
    & $Python -I -B -X utf8 "$src/compare_graph.py" ./graph_probe.exe
    if ($LASTEXITCODE) { throw 'Python graph comparison failed' }
    & $Python -I -B -X utf8 "$src/compare_metadata.py" ./metadata_probe.exe
    if ($LASTEXITCODE) { throw 'Python metadata comparison failed' }
    & $Python -I -B -X utf8 "$src/compare_installer.py" ./installer_probe.exe
    if ($LASTEXITCODE) { throw 'Installer comparison failed' }
    $codecs = New-Item -ItemType Directory -Force "$out/dlls"
    foreach ($name in 'archive.dll','7z.dll') {
        Copy-Item -LiteralPath "$hostDir/dlls/$name" -Destination $codecs.FullName -Force
    }
    & $Python -I -B -X utf8 "$src/check_archives.py" ./installer_probe.exe
    if ($LASTEXITCODE) { throw 'Archive extraction check failed' }
    & $Python -I -B -X utf8 "$src/compare_program.py" ./program_probe.exe "$qt/plugins/platforms"
    if ($LASTEXITCODE) { throw 'Program and dialog comparison failed' }
    .\monitor.exe
    if ($LASTEXITCODE) { throw "Download monitor test failed $LASTEXITCODE" }
    .\job.exe --test
    if ($LASTEXITCODE) { throw "Research child test failed $LASTEXITCODE" }
    .\load.exe .\probe_BRIDGE.dll .\probe_RESEARCH.dll .\probe_INSTALLER.dll
    if ($LASTEXITCODE) { throw "Load test failed $LASTEXITCODE" }
} finally {
    $env:Path, $env:TEMP, $env:TMP = $previous
    Pop-Location
}
