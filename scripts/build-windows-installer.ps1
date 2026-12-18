<#
.SYNOPSIS
Builds the Windows NSIS installer for TaticAnalytics Pilot (Tauri + Spring Boot + minimal JRE).

.DESCRIPTION
1. Packages java_core into a Spring Boot fat JAR and copies it to desktop-pilot/src-tauri/resources/spring.jar.
2. Builds a minimal Java 17 runtime with jlink into desktop-pilot/src-tauri/resources/jre.
3. Builds the React frontend and Tauri NSIS installer (.exe) with embedded WebView2 bootstrapper.

The resulting installer is NOT code-signed (Windows SmartScreen warning is expected on first run).
FFmpeg is intentionally NOT bundled.
#>
[CmdletBinding()]
param(
    [switch]$SkipNpmCi
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$JavaCorePom = Join-Path $RepoRoot "java_core\pom.xml"
$JavaCoreJar = Join-Path $RepoRoot "java_core\target\java_core-1.0-SNAPSHOT.jar"
$DesktopPilotDir = Join-Path $RepoRoot "desktop-pilot"
$ResourcesDir = Join-Path $DesktopPilotDir "src-tauri\resources"
$SpringJarDest = Join-Path $ResourcesDir "spring.jar"
$JreDest = Join-Path $ResourcesDir "jre"

$JlinkModules = @(
    "java.base"
    "java.compiler"
    "java.desktop"
    "java.instrument"
    "java.management"
    "java.naming"
    "java.net.http"
    "java.prefs"
    "java.rmi"
    "java.scripting"
    "java.security.jgss"
    "java.sql"
    "jdk.jfr"
    "jdk.unsupported"
) -join ","

function Require-Command {
    param([string]$Name)
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Required command '$Name' was not found in PATH."
    }
}

Require-Command "mvn.cmd"
Require-Command "jlink"
Require-Command "npm.cmd"
Require-Command "cargo"

Write-Host "==> 1/4 Building java_core Spring Boot JAR..."
& mvn.cmd -f $JavaCorePom -B package -DskipTests
if ($LASTEXITCODE -ne 0) {
    throw "Maven build failed with exit code $LASTEXITCODE."
}
if (-not (Test-Path $JavaCoreJar)) {
    throw "Expected Spring Boot JAR not found at $JavaCoreJar"
}

New-Item -ItemType Directory -Force -Path $ResourcesDir | Out-Null
Copy-Item -Force $JavaCoreJar $SpringJarDest
$springSizeMiB = (Get-Item $SpringJarDest).Length / 1MB
Write-Host ("    Copied spring.jar ({0:N2} MiB)" -f $springSizeMiB)

Write-Host "==> 2/4 Building minimal Java runtime with jlink..."
if (Test-Path $JreDest) {
    Remove-Item -Recurse -Force $JreDest
}
& jlink `
    --add-modules $JlinkModules `
    --strip-debug `
    --no-man-pages `
    --no-header-files `
    --compress=2 `
    --output $JreDest
if ($LASTEXITCODE -ne 0) {
    throw "jlink failed with exit code $LASTEXITCODE."
}
$jreSizeBytes = (Get-ChildItem -Recurse -File $JreDest | Measure-Object -Property Length -Sum).Sum
Write-Host ("    Built minimal JRE ({0:N2} MiB uncompressed)" -f ($jreSizeBytes / 1MB))

Write-Host "==> 3/4 Building Tauri Windows NSIS installer..."
Push-Location $DesktopPilotDir
try {
    if (-not $SkipNpmCi) {
        & npm.cmd ci
        if ($LASTEXITCODE -ne 0) {
            throw "npm ci failed with exit code $LASTEXITCODE."
        }
    }
    & npm.cmd run tauri -- build --bundles nsis
    if ($LASTEXITCODE -ne 0) {
        throw "tauri build failed with exit code $LASTEXITCODE."
    }
}
finally {
    Pop-Location
}

Write-Host "==> 4/4 Locating installer output..."
$NsisDir = Join-Path $DesktopPilotDir "src-tauri\target\release\bundle\nsis"
$Installers = Get-ChildItem -Path $NsisDir -Filter "*-setup.exe" -ErrorAction Stop | Sort-Object LastWriteTime -Descending
if (-not $Installers) {
    throw "No NSIS installer (*-setup.exe) found in $NsisDir"
}

$Installer = $Installers[0]
Write-Host ""
Write-Host "Build succeeded!"
Write-Host ("  Installer : {0}" -f $Installer.FullName)
Write-Host ("  Size      : {0:N2} MiB ({1:N0} bytes)" -f ($Installer.Length / 1MB), $Installer.Length)
Write-Host "  Note      : This installer is NOT code-signed (Windows SmartScreen warning is expected)."
