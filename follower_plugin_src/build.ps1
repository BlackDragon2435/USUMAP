# Builds the USUM follower plugin.
#
#   .\build.ps1             host unit tests, then the .3gx if devkitARM is installed
#   .\build.ps1 -HostOnly   host unit tests only
#
# Host tests need g++ and make on PATH (e.g. w64devkit, MSYS2 or devkitPro's msys2).
# The .3gx needs DEVKITARM/DEVKITPRO set and libctrpf + 3gxtool installed (README.md).
param([switch]$HostOnly)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

foreach ($tool in 'make', 'g++') {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        throw "$tool was not found on PATH - install w64devkit or MSYS2 to run the host tests."
    }
}

& make host-test
if ($LASTEXITCODE -ne 0) { throw 'Host tests failed.' }

if ($HostOnly) { return }
if (-not $env:DEVKITARM) {
    Write-Warning 'DEVKITARM is not set: skipped the .3gx build (host tests passed).'
    return
}
& make
if ($LASTEXITCODE -ne 0) { throw '.3gx build failed.' }
Get-Item -LiteralPath (Join-Path $PSScriptRoot 'USUMFollower.3gx') | Select-Object Name, Length
