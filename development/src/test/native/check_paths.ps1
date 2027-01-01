# Use only data created for this probe, including the target of the junction.
param([Parameter(Mandatory)][string]$Binary)
$ErrorActionPreference = 'Stop'
$exe = (Resolve-Path -LiteralPath $Binary).Path
$parent = Split-Path -Parent $exe
$root = Join-Path $parent ('path-probe-' + [guid]::NewGuid().ToString('N'))
$fixture = New-Item -ItemType Directory -Path $root
$link = Join-Path $root 'Pack\redirect'
try {
    New-Item -ItemType Directory -Path "$root\Pack\meshes\Pack", "$root\Outside\sub" | Out-Null
    Set-Content -LiteralPath "$root\Outside\present", "$root\Outside\sub\present" -Value 'outside'
    New-Item -ItemType Directory -Path "$root\Outside\empty", "$root\Pack\empty" | Out-Null
    Set-Content -LiteralPath "$root\Outside\sub\Pair.ess", "$root\Outside\sub\Pair.skse" -Encoding ascii -NoNewline -Value 'one'
    New-Item -ItemType Junction -Path $link -Target "$root\Outside" | Out-Null
    & $exe "$root\Pack"
    if ($LASTEXITCODE) { throw 'Path analysis fixture failed' }
} finally {
    if ((Resolve-Path -LiteralPath $root).Path -cne $fixture.FullName -or $fixture.Parent.FullName -cne $parent -or
        $fixture.Name -cnotmatch '^path-probe-[0-9a-f]{32}$' -or
        ((Get-Item -LiteralPath $root).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Unexpected fixture location'
    }
    if (Test-Path -LiteralPath $link) {
        if ((Get-Item -LiteralPath $link).LinkType -ne 'Junction') { throw 'Unexpected redirect' }
        [System.IO.Directory]::Delete($link)
    }
    if (Get-ChildItem -LiteralPath $root -Force -Recurse -Attributes ReparsePoint) { throw 'Unexpected link' }
    Remove-Item -LiteralPath $root -Recurse -Force
}
