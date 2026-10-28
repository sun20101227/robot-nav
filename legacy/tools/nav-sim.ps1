# Kotlin navigation simulator (NavAuthority + NavigationLoop + simulated MCU/vehicle/sensors).
# Usage: powershell -File tools/nav-sim.ps1 [-Rebuild] [nav-sim arguments, e.g. --port 8766 --manual]
param([switch]$Rebuild, [Parameter(ValueFromRemainingArguments = $true)][string[]]$SimArgs)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    # Relative paths only: Java decodes arguments with the ANSI code page (Chinese folder names break).
    $jar = Join-Path 'nav-core' (Join-Path 'build' 'core-checks.jar')
    if ($Rebuild -or !(Test-Path $jar)) { & (Join-Path $PSScriptRoot 'test-core.ps1') -BuildOnly }
    $jars = Get-ChildItem (Join-Path '.tools' 'kotlin') -Recurse -Filter '*.jar' |
        Where-Object { $_.Name -match '^(kotlin-stdlib|gson|nanohttpd)-' } |
        ForEach-Object { $_.FullName.Substring($root.Length).TrimStart([char]92, [char]47) }
    $cp = (@($jar) + $jars) -join [IO.Path]::PathSeparator
    & java '-Dfile.encoding=UTF-8' '-Dstdout.encoding=UTF-8' '-Dstderr.encoding=UTF-8' -cp $cp cn.robotnav.core.NavSimKt @SimArgs
} finally { Pop-Location }
