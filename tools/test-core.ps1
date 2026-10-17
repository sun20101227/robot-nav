param([switch]$Download, [switch]$DownloadOnly, [switch]$BuildOnly, [string]$Java = 'java')
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$tools = Join-Path $root '.tools\kotlin'
$artifacts = @(
    'org/jetbrains/kotlin/kotlin-compiler-embeddable/1.9.24/kotlin-compiler-embeddable-1.9.24',
    'org/jetbrains/kotlin/kotlin-stdlib/1.9.24/kotlin-stdlib-1.9.24',
    'org/jetbrains/kotlin/kotlin-script-runtime/1.9.24/kotlin-script-runtime-1.9.24',
    'org/jetbrains/kotlin/kotlin-reflect/1.6.10/kotlin-reflect-1.6.10',
    'org/jetbrains/kotlin/kotlin-daemon-embeddable/1.9.24/kotlin-daemon-embeddable-1.9.24',
    'org/jetbrains/intellij/deps/trove4j/1.0.20200330/trove4j-1.0.20200330',
    'org/jetbrains/annotations/13.0/annotations-13.0',
    'com/google/code/gson/gson/2.11.0/gson-2.11.0',
    'org/nanohttpd/nanohttpd/2.3.1/nanohttpd-2.3.1'
)
$jarPaths = @()
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
foreach ($artifact in $artifacts) {
    $baseName = ($artifact -split '/')[-1]
    $directory = Join-Path $tools $baseName
    $path = Join-Path $directory ($baseName + '.jar')
    $url = "https://repo.maven.apache.org/maven2/$artifact.jar"
    if (!(Test-Path $path)) {
        if (!$Download) { throw "Missing $baseName; use -Download once (Maven Central, project-local only)." }
        if (Test-Path $directory) {
            if (@(Get-ChildItem -Force $directory).Count -ne 0) { throw "Incomplete non-empty dependency directory: $directory. Inspect it before retrying." }
        } else { New-Item -ItemType Directory $directory | Out-Null }
        Write-Host "Download $baseName"
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $path -TimeoutSec 120
    }
    if (!(Test-Path ($path + '.sha1'))) {
        if (!$Download) { throw "Missing checksum for $baseName" }
        Invoke-WebRequest -UseBasicParsing -Uri ($url + '.sha1') -OutFile ($path + '.sha1') -TimeoutSec 30
    }
    $expected = (Get-Content ($path + '.sha1') -Raw).Trim().Split(' ')[0].ToUpperInvariant()
    if ($expected -notmatch '^[0-9A-F]{40}$' -or (Get-FileHash $path -Algorithm SHA1).Hash -ne $expected) {
        throw "Checksum mismatch: $baseName"
    }
    $jarPaths += $path
}
if ($DownloadOnly) { Write-Host 'Test tool dependencies ready.'; exit 0 }
New-Item -ItemType Directory -Force (Join-Path $root 'nav-core\build') | Out-Null
Push-Location $root
try {
    # Java decodes Windows arguments with the ANSI code page; root-relative paths keep
    # non-ASCII project locations (for example a Chinese folder name) from being garbled.
    $relative = { param($p) $p.Substring($root.Length).TrimStart('\', '/') }
    $classpath = ($jarPaths | ForEach-Object { & $relative $_ }) -join [IO.Path]::PathSeparator
    $output = 'nav-core\build\core-checks.jar'
    $sources = Get-ChildItem (Join-Path $root 'nav-core\src') -Recurse -Filter '*.kt' | ForEach-Object { & $relative $_.FullName }
    & $Java '-Dfile.encoding=UTF-8' -cp $classpath org.jetbrains.kotlin.cli.jvm.K2JVMCompiler '-no-stdlib' '-no-reflect' '-jvm-target' '1.8' '-classpath' $classpath '-d' $output @sources
    if ($LASTEXITCODE -ne 0) { throw "Kotlin compilation failed: $LASTEXITCODE" }
    if ($BuildOnly) { Write-Host "Built $output"; return }
    & $Java '-Dfile.encoding=UTF-8' '-Dstdout.encoding=UTF-8' '-Dstderr.encoding=UTF-8' -cp ($output + [IO.Path]::PathSeparator + $classpath) cn.robotnav.core.CoreChecksKt
    if ($LASTEXITCODE -ne 0) { throw "Core checks failed: $LASTEXITCODE" }
} finally { Pop-Location }
