[CmdletBinding()]
param(
    [string]$Destination
)

$ErrorActionPreference = 'Stop'

if ($env:OS -ne 'Windows_NT') {
    throw 'Run this script on Windows x64.'
}

if (-not $Destination) {
    $Destination = Join-Path $PSScriptRoot 'target/windows-app'
}

$previousJavaHome = $env:JAVA_HOME
$jdk = $previousJavaHome
if (-not $jdk) {
    $jdk = Split-Path -Parent (Split-Path -Parent (Get-Command jpackage.exe).Source)
}
$jpackage = Join-Path $jdk 'bin/jpackage.exe'
$release = Join-Path $jdk 'release'
if (-not (Test-Path -LiteralPath $jpackage -PathType Leaf) -or
    -not (Test-Path -LiteralPath $release -PathType Leaf)) {
    throw 'Set JAVA_HOME to a Windows x64 JDK 17 with jpackage.'
}
$jdkRelease = Get-Content -LiteralPath $release -Raw
if ($jdkRelease -notmatch '(?m)^JAVA_VERSION="17(?:\.[^"]+)?"\r?$' -or
    $jdkRelease -notmatch '(?m)^OS_ARCH="(?:amd64|x86_64)"\r?$') {
    throw 'Set JAVA_HOME to a Windows x64 JDK 17 with jpackage.'
}

$destinationPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destination)
$image = Join-Path $destinationPath 'TaticAnalytics'
if (Test-Path -LiteralPath $image) {
    throw "The image already exists at $image. Move it or choose another -Destination."
}

$maven = (Get-Command mvn.cmd).Source
$target = Join-Path $PSScriptRoot 'target'
$staging = Join-Path $target ("windows-package-" + [guid]::NewGuid().ToString('N'))

try {
    $env:JAVA_HOME = $jdk
    & $maven -B -f (Join-Path $PSScriptRoot 'pom.xml') -Pwindows-app-image "-Dwindows.package.staging=$staging" package
    if ($LASTEXITCODE -ne 0) {
        throw "Maven packaging failed with exit code $LASTEXITCODE."
    }

    # JavaFX is part of the runtime so the launcher can start the Application subclass.
    # HTTP, Jackson's SQL type support and the EC provider for HTTPS are also included.
    $packageArguments = @(
        '--type', 'app-image', '--name', 'TaticAnalytics', '--dest', $destinationPath
        '--input', (Join-Path $staging 'app'), '--main-jar', 'TaticAnalytics.jar'
        '--main-class', 'com.taticanalytics.frontend.app.TaticAnalyticsApplication'
        '--module-path', (Join-Path $staging 'javafx')
        '--add-modules', 'javafx.controls,javafx.fxml,java.net.http,java.sql,jdk.crypto.ec'
        '--java-options', '--add-modules=javafx.controls,javafx.fxml'
    )
    & $jpackage @packageArguments
    if ($LASTEXITCODE -ne 0) {
        throw "jpackage failed with exit code $LASTEXITCODE."
    }

    Write-Output (Join-Path $image 'TaticAnalytics.exe')
} finally {
    $env:JAVA_HOME = $previousJavaHome
    if (Test-Path -LiteralPath $staging) {
        $resolvedStaging = (Resolve-Path -LiteralPath $staging).ProviderPath
        $resolvedTarget = (Resolve-Path -LiteralPath $target).ProviderPath
        if ((Split-Path -Parent $resolvedStaging) -eq $resolvedTarget) {
            Remove-Item -LiteralPath $resolvedStaging -Recurse -Force
        }
    }
}
