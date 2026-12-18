<#
.SYNOPSIS
Builds the Windows NSIS installer for TaticAnalytics Pilot (Tauri + Spring Boot + minimal JRE).

.DESCRIPTION
1. Packages java_core into a Spring Boot fat JAR and copies it to desktop-pilot/src-tauri/resources/spring.jar.
2. Builds a minimal Java 17 runtime with jlink into desktop-pilot/src-tauri/resources/jre using the same JDK.
3. Builds the React frontend and Tauri NSIS installer (.exe) with embedded WebView2 bootstrapper and Cargo --locked.

The resulting installer is NOT code-signed (Windows SmartScreen warning is expected on first run).
FFmpeg is intentionally NOT bundled.
#>
[CmdletBinding()]
param(
    [switch]$SkipNpmCi,
    [string]$Version
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$JavaCorePom = Join-Path $RepoRoot "java_core\pom.xml"
$JavaCoreJar = Join-Path $RepoRoot "java_core\target\java_core-1.0-SNAPSHOT.jar"
$DesktopPilotDir = Join-Path $RepoRoot "desktop-pilot"
$TauriConfPath = Join-Path $DesktopPilotDir "src-tauri\tauri.conf.json"
$ReleaseConfRel = "src-tauri/tauri.release.conf.json"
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
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if (-not $cmd) {
        throw "Required command '$Name' was not found in PATH."
    }
    return $cmd
}

$mvnCmd = Require-Command "mvn.cmd"
$npmCmd = Require-Command "npm.cmd"
$cargoCmd = Require-Command "cargo"
$nodeCmd = Require-Command "node"

# Use the same JDK for both Maven and jlink
if ($env:JAVA_HOME -and (Test-Path (Join-Path $env:JAVA_HOME "bin\jlink.exe"))) {
    $JdkHome = (Resolve-Path $env:JAVA_HOME).Path
} else {
    $jlinkCmd = Require-Command "jlink"
    $JdkHome = Split-Path (Split-Path $jlinkCmd.Source -Parent) -Parent
    $env:JAVA_HOME = $JdkHome
}
$JlinkExe = Join-Path $JdkHome "bin\jlink.exe"
if (-not (Test-Path $JlinkExe)) {
    throw "jlink.exe not found under JDK home: $JdkHome"
}

$TauriConf = Get-Content -Raw -Path $TauriConfPath | ConvertFrom-Json
$ProductName = $TauriConf.productName
$EffectiveVersion = if ($Version) { $Version } else { $TauriConf.version }

$StrictSemVer = '\A(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?\z'
if ($EffectiveVersion -cnotmatch $StrictSemVer) {
    throw "Invalid SemVer version '$EffectiveVersion'. Expected strict SemVer 2.0.0 (e.g. 0.1.0, 0.1.1-rc.1+build.1)."
}

Write-Host "==> Toolchain versions"
Write-Host ("  JDK   : {0} ({1})" -f (& $JlinkExe --version), $JdkHome)
Write-Host ("  Maven : {0}" -f ((& $mvnCmd.Source -v | Select-Object -First 1).Trim()))
Write-Host ("  Node  : {0}" -f (& $nodeCmd.Source -v))
Write-Host ("  Cargo : {0}" -f (& $cargoCmd.Source --version))
Write-Host ("  Target: {0} v{1}" -f $ProductName, $EffectiveVersion)

Write-Host "==> 1/4 Building java_core Spring Boot JAR..."
& $mvnCmd.Source -f $JavaCorePom -B package -DskipTests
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
& $JlinkExe `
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
$NsisDir = Join-Path $DesktopPilotDir "src-tauri\target\release\bundle\nsis"
$InstallerFileName = "{0}_{1}_x64-setup.exe" -f $ProductName, $EffectiveVersion
if ($InstallerFileName -match '[\\/:*?"<>|]') {
    throw "Invalid characters in installer filename: $InstallerFileName"
}
$ExpectedInstaller = Join-Path $NsisDir $InstallerFileName
if ((Split-Path -Parent $ExpectedInstaller) -ne $NsisDir) {
    throw "Installer path escaped expected NSIS directory: $ExpectedInstaller"
}
if (Test-Path -LiteralPath $ExpectedInstaller) {
    Remove-Item -LiteralPath $ExpectedInstaller -Force
}

Push-Location $DesktopPilotDir
try {
    if (-not $SkipNpmCi) {
        & $npmCmd.Source ci
        if ($LASTEXITCODE -ne 0) {
            throw "npm ci failed with exit code $LASTEXITCODE."
        }
    }
    $tempVersionConf = $null
    $tauriArgs = @("run", "tauri", "--", "build", "--bundles", "nsis", "--config", $ReleaseConfRel)
    if ($Version) {
        $tempVersionConf = Join-Path ([IO.Path]::GetTempPath()) ("ta172-version-" + [guid]::NewGuid() + ".json")
        $versionJson = @{ version = $EffectiveVersion } | ConvertTo-Json -Compress
        [System.IO.File]::WriteAllText($tempVersionConf, $versionJson, [System.Text.UTF8Encoding]::new($false))
        $tauriArgs += @("--config", $tempVersionConf)
    }
    $tauriArgs += @("--", "--locked")
    try {
        & $npmCmd.Source @tauriArgs
        if ($LASTEXITCODE -ne 0) {
            throw "tauri build failed with exit code $LASTEXITCODE."
        }
    }
    finally {
        if ($tempVersionConf -and (Test-Path -LiteralPath $tempVersionConf)) {
            Remove-Item -LiteralPath $tempVersionConf -Force -ErrorAction SilentlyContinue
        }
    }
}
finally {
    Pop-Location
}

Write-Host "==> 4/4 Verifying installer output..."
if (-not (Test-Path -LiteralPath $ExpectedInstaller)) {
    throw "Expected NSIS installer not found at $ExpectedInstaller"
}

$Installer = Get-Item -LiteralPath $ExpectedInstaller
Write-Host ""
Write-Host "Build succeeded!"
Write-Host ("  Installer : {0}" -f $Installer.FullName)
Write-Host ("  Size      : {0:N2} MiB ({1:N0} bytes)" -f ($Installer.Length / 1MB), $Installer.Length)
Write-Host "  Note      : This installer is NOT code-signed (Windows SmartScreen warning is expected)."
