[CmdletBinding()]
param(
    [string]$JavaHome,
    [string]$GradleHome,
    [string]$SdkRoot
)

# Use unpacked official tools; this launcher never downloads tools, installs
# system software, edits local.properties, or accepts Android SDK licenses.
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$toolRoot = Join-Path $projectRoot '.tools\android-build'
if (-not $JavaHome) { $JavaHome = Join-Path $toolRoot 'jdk17' }
if (-not $GradleHome) { $GradleHome = Join-Path $toolRoot 'gradle-8.7' }
if (-not $SdkRoot) { $SdkRoot = Join-Path $toolRoot 'sdk' }

# Resolve supplied paths before changing the working directory.
$JavaHome = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($JavaHome)
$GradleHome = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($GradleHome)
$SdkRoot = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($SdkRoot)
$java = Join-Path $JavaHome 'bin\java.exe'
$javac = Join-Path $JavaHome 'bin\javac.exe'
$gradle = Join-Path $GradleHome 'bin\gradle.bat'
$required = @(
    @{ Path = $java; Description = 'JDK 17 java.exe (-JavaHome)' },
    @{ Path = $javac; Description = 'JDK 17 javac.exe (-JavaHome)' },
    @{ Path = $gradle; Description = 'Gradle 8.7 launcher (-GradleHome)' },
    @{ Path = (Join-Path $SdkRoot 'platforms\android-34\android.jar'); Description = 'Android SDK platform 34 (-SdkRoot)' },
    @{ Path = (Join-Path $SdkRoot 'build-tools\34.0.0\aapt2.exe'); Description = 'Android SDK build-tools 34.0.0 (-SdkRoot)' }
)
$missing = @($required | Where-Object { -not (Test-Path -LiteralPath $_.Path -PathType Leaf) })
if ($missing.Count -gt 0) {
    $details = ($missing | ForEach-Object { '  {0}: {1}' -f $_.Description, $_.Path }) -join [Environment]::NewLine
    throw "Android build prerequisites are missing. Supply extracted tool locations as parameters.$([Environment]::NewLine)$details"
}
if (-not (Test-Path -LiteralPath (Join-Path $SdkRoot 'licenses\android-sdk-license') -PathType Leaf)) {
    throw 'Android SDK license acceptance was not found. Review and accept the SDK license yourself with the official sdkmanager --licenses before building; this script does not accept it for you.'
}

$environmentNames = @('JAVA_HOME', 'ANDROID_HOME', 'ANDROID_SDK_ROOT', 'GRADLE_USER_HOME')
$savedEnvironment = @{}
foreach ($name in $environmentNames) {
    $savedEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}

# All launchers run from the project, never an extracted third-party directory.
Push-Location -LiteralPath $projectRoot
try {
    $env:JAVA_HOME = $JavaHome
    $env:ANDROID_HOME = $SdkRoot
    $env:ANDROID_SDK_ROOT = $SdkRoot
    $env:GRADLE_USER_HOME = Join-Path $toolRoot 'gradle-user-home'

    $javaVersion = & $java --version
    if ($LASTEXITCODE -ne 0 -or ($javaVersion -join "`n") -notmatch '(?m)^(openjdk|java) 17[. ]') {
        throw "Expected JDK 17. Actual java --version output: $($javaVersion -join ' ')"
    }
    $javaVersion | Write-Output
    $gradleVersion = & $gradle --no-daemon --console=plain --version
    if ($LASTEXITCODE -ne 0 -or ($gradleVersion -join "`n") -notmatch '(?m)^Gradle 8\.7\s*$') {
        throw "Expected Gradle 8.7. Actual gradle --version output: $($gradleVersion -join ' ')"
    }
    $gradleVersion | Write-Output

    & $gradle --no-daemon --console=plain --project-cache-dir (Join-Path $toolRoot 'project-cache') :android-app:assembleDebug
    if ($LASTEXITCODE -ne 0) {
        throw "Android assembleDebug failed (Gradle exit code $LASTEXITCODE). See the Gradle output above."
    }
    $apk = Join-Path $projectRoot 'android-app\build\outputs\apk\debug\android-app-debug.apk'
    if (-not (Test-Path -LiteralPath $apk -PathType Leaf)) {
        throw "Gradle succeeded but the expected APK was not found: $apk"
    }
    Write-Output "APK: $apk"
}
finally {
    foreach ($name in $environmentNames) {
        [Environment]::SetEnvironmentVariable($name, $savedEnvironment[$name], 'Process')
    }
    Pop-Location
}
