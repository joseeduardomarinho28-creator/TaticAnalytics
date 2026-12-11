[CmdletBinding()]
param(
    [string]$Destination
)

$ErrorActionPreference = 'Stop'

function Remove-TrailingDirectorySeparator {
    param([string]$Path)

    $root = [System.IO.Path]::GetPathRoot($Path)
    $trimmed = $Path.TrimEnd('\', '/')
    if ($root -and $trimmed.Length -lt $root.Length) {
        return $root
    }
    return $trimmed
}

if ($env:OS -ne 'Windows_NT') {
    throw 'Run this script on Windows x64.'
}

if ([string]::IsNullOrWhiteSpace($Destination)) {
    $Destination = Join-Path $PSScriptRoot 'target/windows-app'
}

$previousJavaHome = $env:JAVA_HOME
$jdk = $previousJavaHome
if ([string]::IsNullOrWhiteSpace($jdk)) {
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
if ($destinationPath.IndexOfAny([System.IO.Path]::GetInvalidPathChars()) -ge 0) {
    throw "Invalid -Destination path: $destinationPath. Omit trailing backslashes when quoting arguments to powershell.exe -File."
}
$destinationPath = Remove-TrailingDirectorySeparator $destinationPath
if (Test-Path -LiteralPath $destinationPath -PathType Leaf) {
    throw "Destination points to an existing file: $destinationPath."
}
$image = Join-Path $destinationPath 'TaticAnalytics'
if (Test-Path -LiteralPath $image) {
    throw "The image already exists at $image. Move it or choose another -Destination."
}

$maven = (Get-Command mvn.cmd).Source
$target = Join-Path $PSScriptRoot 'target'
$staging = Join-Path $target ("windows-package-" + [guid]::NewGuid().ToString('N'))

try {
    $env:JAVA_HOME = $jdk
    & $maven -B -f (Join-Path $PSScriptRoot 'pom.xml') -Pwindows-app-image "-Dwindows.package.staging=$staging" clean package
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend packaging failed with exit code $LASTEXITCODE."
    }

    $serverPom = Join-Path (Split-Path -Parent $PSScriptRoot) 'java_core/pom.xml'
    $serverStaging = Join-Path $staging 'server'
    & $maven -B -f $serverPom -Pwindows-app-image "-Dwindows.package.staging=$serverStaging" clean package
    if ($LASTEXITCODE -ne 0) {
        throw "Server packaging failed with exit code $LASTEXITCODE."
    }
    # JavaFX is part of the runtime so the launcher can start the Application subclass.
    # Include the JDK dependencies of the server JAR (jdeps on BOOT-INF/lib), HTTPS and pt/en locale data.
    $packageArguments = @(
        '--type', 'app-image', '--name', 'TaticAnalytics', '--dest', $destinationPath
        '--icon', (Join-Path $PSScriptRoot 'src/main/resources/images/taticanalytics.ico')
        '--input', (Join-Path $staging 'app'), '--main-jar', 'TaticAnalytics.jar'
        '--main-class', 'com.taticanalytics.frontend.app.TaticAnalyticsApplication'
        '--module-path', (Join-Path $staging 'javafx')
        '--add-modules', 'javafx.controls,javafx.fxml,java.compiler,java.instrument,java.management,java.naming,java.net.http,java.rmi,java.security.jgss,java.sql,jdk.crypto.ec,jdk.jfr,jdk.localedata,jdk.management'
        '--jlink-options', '--strip-debug --no-man-pages --no-header-files --include-locales=pt,en'
        '--java-options', '--add-modules=javafx.controls,javafx.fxml'
        '--java-options', '-Dtaticanalytics.embedded-server=true'
    )
    & $jpackage @packageArguments
    if ($LASTEXITCODE -ne 0) {
        throw "jpackage failed with exit code $LASTEXITCODE."
    }
    $serverFolder = Join-Path $image 'app/server'
    New-Item -ItemType Directory -Path $serverFolder | Out-Null
    Copy-Item -LiteralPath (Join-Path $serverStaging 'TaticAnalyticsServer.jar') -Destination $serverFolder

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
