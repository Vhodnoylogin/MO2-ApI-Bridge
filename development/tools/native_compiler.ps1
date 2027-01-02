# Dot-source this in both native builds. MSVC uses source paths in its
# anonymous namespace identities, even with relative inputs and /Brepro.
# The replacement is a compiler name only. Nothing reads from this drive.
$sourceRoot = (Resolve-Path -LiteralPath "$PSScriptRoot/../..").Path
$flags = @('/nologo', '/MD', '/std:c++20', '/EHsc', '/utf-8', '/O2', '/W4',
           '/Zc:__cplusplus', '/permissive-', '/DNOMINMAX', '/DQT_NO_DEBUG',
           '/experimental:deterministic', "/pathmap:$sourceRoot=X:\Bridge")
