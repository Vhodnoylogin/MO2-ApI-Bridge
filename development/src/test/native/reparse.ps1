param([Parameter(Mandatory)][string]$Mo2)
$ErrorActionPreference = 'Stop'
$bin = (Resolve-Path "$PSScriptRoot/../../../../target/native-research").Path
$hostRoot = (Resolve-Path $Mo2).Path
$root = Join-Path $bin ("fixture-" + [Guid]::NewGuid().ToString('N'))
$previous = $env:Path
try {
    $env:Path = "$hostRoot;$hostRoot\dlls;$env:Path"
    $profiles = New-Item -ItemType Directory -Path "$root\profiles" -Force
    $physical = New-Item -ItemType Directory -Path "$root\original"
    $link = New-Item -ItemType Junction -Path "$profiles\Redirected" -Target $physical.FullName
    '[General]' | Set-Content -Encoding ascii "$root\ModOrganizer.ini"
    '+OtherMod' | Set-Content -Encoding ascii "$physical\modlist.txt"
    $id = (Get-FileHash "$physical\modlist.txt").Hash
    $roots = @{ instance=$root; profiles=$profiles.FullName; mods="$root\mods"; overwrite="$root\overwrite" }
    $msg = @{ instance=$root; roots=$roots; request=@{mode='saved'} }
    $output = $msg | ConvertTo-Json -Compress | & "$bin\research_worker.exe"
    if ($LASTEXITCODE -ne 1 -or ($output | ConvertFrom-Json).error -notmatch 'redirected') {
        throw 'A redirected profile must be rejected'
    }
    "[Settings]" , "profiles_directory=$($link.FullName)/nested" | Set-Content -Encoding ascii "$root\ModOrganizer.ini"
    $output = $msg | ConvertTo-Json -Compress | & "$bin\research_worker.exe"
    if ($LASTEXITCODE -ne 1 -or ($output | ConvertFrom-Json).error -notmatch 'redirected') {
        throw 'A redirected ancestor must be rejected'
    }
    if ((Get-FileHash "$physical\modlist.txt").Hash -ne $id) { throw 'Target changed' }
    'NTFS profile and ancestor redirects rejected'
} finally {
    $env:Path = $previous
    if ($link -and (Get-Item -LiteralPath $link.FullName).LinkType -eq 'Junction') {
        Remove-Item -LiteralPath $link.FullName
    }
    if ((Resolve-Path -LiteralPath $root).Path -eq $root -and
        (Split-Path $root -Parent) -eq $bin -and (Split-Path $root -Leaf) -match '^fixture-[0-9a-f]{32}$' -and
        !((Get-Item -LiteralPath $root).Attributes -band [IO.FileAttributes]::ReparsePoint) -and
        !(Get-ChildItem -LiteralPath $root -Force -Recurse | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint })) {
        Remove-Item -LiteralPath $root -Recurse -Force
    }
}
