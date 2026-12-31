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
    Remove-Item -LiteralPath $link.FullName
    $link = $null
    $dirs = 'mods\Normal','profiles\A','profiles\B','overwrite','game\Data'
    foreach ($dir in $dirs) { New-Item -ItemType Directory -Path "$root\$dir" -Force | Out-Null }
    '[General]',"gamePath=$root\game" | Set-Content -Encoding ascii "$root\ModOrganizer.ini"
    $msg.request.mode = 'project'
    $msg.request.paths = @('Data/Linked/modlist.txt')
    foreach ($name in 'A','B') {
        $prefix = if ($name -eq 'A') { '-' } else { '+' }
        "$($prefix)Normal","$($prefix)Junction" | Set-Content -Encoding ascii "$root\profiles\$name\modlist.txt"
        foreach ($file in 'plugins.txt','loadorder.txt') {
            '# empty' | Set-Content -Encoding ascii "$root\profiles\$name\$file"
        }
    }
    $top = New-Item -ItemType Junction -Path "$root\mods\Junction" -Target $physical.FullName
    $link = New-Item -ItemType Junction -Path "$root\mods\Normal\Linked" -Target $physical.FullName
    $result = ($msg | ConvertTo-Json -Compress -Depth 5 | & "$bin\research_worker.exe" | ConvertFrom-Json).result
    $a, $b = $result.profiles
    if ($LASTEXITCODE -or !$a.complete -or $a.alternativesComplete -or $a.alternativeIssues.Count -ne 2 -or
        $b.complete -or !$b.alternativesComplete -or $b.issues.Count -ne 2 -or $result.physicalFiles -ne 0 -or
        $result.issues.Count -ne 2 -or $result.alternativeIssues.Count -ne 2 -or
        ($b.issues.reason | Where-Object { $_ -ne 'redirected' })) {
        throw 'The redirected mod or subdirectory was traversed or attributed to the wrong profile'
    }
    'Both redirected layers ignored, active and disabled coverage separated'
    New-Item -ItemType Directory -Path "$root\downloads" | Out-Null
    $archive = New-Item -ItemType Junction -Path "$root\downloads\link.zip" -Target $physical.FullName
    $msg.request = @{mode='downloads';archives=@('link.zip')}
    $result = ($msg | ConvertTo-Json -Compress -Depth 5 | & "$bin\research_worker.exe" | ConvertFrom-Json).result
    if ($LASTEXITCODE -or $result.complete -or $result.archives.Count -or
        $result.issues[-1].reason -ne 'unsafe-archive' -or (Get-FileHash "$physical\modlist.txt").Hash -ne $id) {
        throw 'An archive must never be read through a junction'
    }
    'Unsafe Download junction excluded'
} finally {
    $env:Path = $previous
    foreach ($junction in $link,$top,$archive) {
        if ($junction -and (Get-Item -LiteralPath $junction.FullName).LinkType -eq 'Junction') {
            Remove-Item -LiteralPath $junction.FullName
        }
    }
    if ((Resolve-Path -LiteralPath $root).Path -eq $root -and
        (Split-Path $root -Parent) -eq $bin -and (Split-Path $root -Leaf) -match '^fixture-[0-9a-f]{32}$' -and
        !((Get-Item -LiteralPath $root).Attributes -band [IO.FileAttributes]::ReparsePoint) -and
        !(Get-ChildItem -LiteralPath $root -Force -Recurse | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint })) {
        Remove-Item -LiteralPath $root -Recurse -Force
    }
}
