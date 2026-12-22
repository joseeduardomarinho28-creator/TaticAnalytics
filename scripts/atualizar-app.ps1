#requires -Version 5.1
<#
.SYNOPSIS
Atualiza o aplicativo instalado TaticAnalytics Pilot a partir da branch main e corrige os atalhos.

.DESCRIPTION
1. Executa `git pull --ff-only` na branch `main` (a menos que `-SkipPull` seja informado).
2. Compara o commit atual (`HEAD`) com `~/.taticanalytics/installed-commit.txt`. Se forem iguais e `-Force` nao for informado, avisa que ja esta atualizado e sai sem reconstruir.
3. Calcula a versao SemVer `0.1.<contagem-de-commits>` sem alterar `tauri.conf.json`, chama `scripts/build-windows-installer.ps1` e instala silenciosamente em `%LOCALAPPDATA%\TaticAnalytics Pilot` sem elevacao.
4. Remove atalhos quebrados que apontem para `orca\acp-temp` e recria os atalhos "TaticAnalytics Pilot" na Area de Trabalho e no Menu Iniciar apontando para o executavel instalado.
5. Grava o commit instalado em `~/.taticanalytics/installed-commit.txt` somente apos build e instalacao bem-sucedidos.
#>
[CmdletBinding()]
param(
    [switch]$Force,
    [switch]$SkipPull,
    [switch]$SkipNpmCi,
    [string]$RepoRoot,
    [string]$InstallDir,
    [string]$UserDataDir
)

$ErrorActionPreference = "Stop"

function Get-DefaultRepoRoot {
    return (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
}

function Get-DefaultInstallDir {
    param([string]$ProductName = "TaticAnalytics Pilot")
    if (-not $env:LOCALAPPDATA) {
        throw "Variavel de ambiente LOCALAPPDATA nao esta definida."
    }
    return (Join-Path $env:LOCALAPPDATA $ProductName)
}

function Get-DefaultUserDataDir {
    if (-not $env:USERPROFILE) {
        throw "Variavel de ambiente USERPROFILE nao esta definida."
    }
    return (Join-Path $env:USERPROFILE ".taticanalytics")
}

function Invoke-GitCommand {
    param(
        [Parameter(Mandatory = $true)][string]$RepositoryPath,
        [Parameter(Mandatory = $true)][string[]]$Arguments
    )
    $gitCmd = Get-Command "git" -ErrorAction SilentlyContinue
    if (-not $gitCmd) {
        throw "Comando 'git' nao encontrado no PATH."
    }
    $output = & $gitCmd.Source -C $RepositoryPath @Arguments 2>&1
    $exitCode = $LASTEXITCODE
    if ($exitCode -ne 0) {
        $details = ($output | Out-String).Trim()
        throw "Falha ao executar 'git $($Arguments -join ' ')' (codigo $exitCode): $details"
    }
    return (($output | Out-String).Trim())
}

function Get-InstalledCommit {
    param([Parameter(Mandatory = $true)][string]$CommitFilePath)
    if (-not (Test-Path -LiteralPath $CommitFilePath)) {
        return $null
    }
    $value = (Get-Content -LiteralPath $CommitFilePath -Raw -ErrorAction Stop).Trim()
    if ([string]::IsNullOrWhiteSpace($value)) {
        return $null
    }
    return $value
}

function Set-InstalledCommit {
    param(
        [Parameter(Mandatory = $true)][string]$CommitFilePath,
        [Parameter(Mandatory = $true)][string]$CommitHash
    )
    $parentDir = Split-Path -Parent $CommitFilePath
    if (-not (Test-Path -LiteralPath $parentDir)) {
        New-Item -ItemType Directory -Force -Path $parentDir | Out-Null
    }
    $tempFile = Join-Path $parentDir ("installed-commit-" + [guid]::NewGuid().ToString("N") + ".tmp")
    try {
        [System.IO.File]::WriteAllText($tempFile, ($CommitHash + [Environment]::NewLine), [System.Text.UTF8Encoding]::new($false))
        Move-Item -LiteralPath $tempFile -Destination $CommitFilePath -Force
    }
    finally {
        if (Test-Path -LiteralPath $tempFile) {
            Remove-Item -LiteralPath $tempFile -Force -ErrorAction SilentlyContinue
        }
    }
}

function Get-InstallerVersionFromCommitCount {
    param([Parameter(Mandatory = $true)][int]$CommitCount)
    if ($CommitCount -lt 0) {
        throw "Contagem de commits invalida: $CommitCount"
    }
    return "0.1.$CommitCount"
}

function Invoke-InstallerBuild {
    param(
        [Parameter(Mandatory = $true)][string]$BuildScriptPath,
        [Parameter(Mandatory = $true)][string]$Version,
        [switch]$SkipNpmCi
    )
    if (-not (Test-Path -LiteralPath $BuildScriptPath)) {
        throw "Script de build nao encontrado: $BuildScriptPath"
    }
    $buildParams = @{ Version = $Version }
    if ($SkipNpmCi) {
        $buildParams["SkipNpmCi"] = $true
    }
    & $BuildScriptPath @buildParams
    if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) {
        throw "Build do instalador falhou com codigo $LASTEXITCODE."
    }
}

function Invoke-SilentInstaller {
    param(
        [Parameter(Mandatory = $true)][string]$InstallerPath,
        [Parameter(Mandatory = $true)][string]$TargetInstallDir
    )
    if (-not (Test-Path -LiteralPath $InstallerPath)) {
        throw "Instalador nao encontrado: $InstallerPath"
    }
    if ([string]::IsNullOrWhiteSpace($TargetInstallDir)) {
        throw "Diretorio de instalacao invalido."
    }
    if ($TargetInstallDir -match '["\r\n]') {
        throw "Diretorio de instalacao contem caracteres invalidos: $TargetInstallDir"
    }
    # No NSIS, /D= precisa ser o ultimo argumento e nao deve ter aspas em volta do caminho.
    $process = Start-Process -FilePath $InstallerPath -ArgumentList "/S /D=$TargetInstallDir" -Wait -PassThru
    if ($process.ExitCode -ne 0) {
        throw "Instalador NSIS falhou com codigo $($process.ExitCode)."
    }
}

function Test-IsBrokenOrcaTempTarget {
    param([string]$TargetPath)
    if ([string]::IsNullOrWhiteSpace($TargetPath)) {
        return $false
    }
    return ($TargetPath -imatch '[\\/]orca[\\/]acp-temp[\\/]')
}

function Remove-BrokenTempShortcuts {
    param(
        [Parameter(Mandatory = $true)][string[]]$Directories,
        [string]$NamePattern = "*TaticAnalytics*"
    )
    $wsh = New-Object -ComObject WScript.Shell
    $removed = @()
    foreach ($dir in $Directories) {
        if ([string]::IsNullOrWhiteSpace($dir) -or -not (Test-Path -LiteralPath $dir)) {
            continue
        }
        $links = Get-ChildItem -LiteralPath $dir -Filter "*.lnk" -File -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -like $NamePattern }
        foreach ($link in $links) {
            try {
                $shortcut = $wsh.CreateShortcut($link.FullName)
                if (Test-IsBrokenOrcaTempTarget -TargetPath $shortcut.TargetPath) {
                    Remove-Item -LiteralPath $link.FullName -Force -ErrorAction Stop
                    $removed += $link.FullName
                }
            }
            catch {
                Write-Warning "Nao foi possivel inspecionar ou remover atalho '$($link.FullName)': $_"
            }
        }
    }
    return $removed
}

function Set-AppShortcut {
    param(
        [Parameter(Mandatory = $true)][string]$ShortcutPath,
        [Parameter(Mandatory = $true)][string]$TargetExePath,
        [Parameter(Mandatory = $true)][string]$WorkingDirectory,
        [string]$Description = "TaticAnalytics Pilot"
    )
    $parentDir = Split-Path -Parent $ShortcutPath
    if (-not (Test-Path -LiteralPath $parentDir)) {
        New-Item -ItemType Directory -Force -Path $parentDir | Out-Null
    }
    $wsh = New-Object -ComObject WScript.Shell
    $shortcut = $wsh.CreateShortcut($ShortcutPath)
    $shortcut.TargetPath = $TargetExePath
    $shortcut.WorkingDirectory = $WorkingDirectory
    $shortcut.IconLocation = "$TargetExePath,0"
    $shortcut.Description = $Description
    $shortcut.Save()
}

function Update-TaticAnalyticsApp {
    [CmdletBinding()]
    param(
        [switch]$Force,
        [switch]$SkipPull,
        [switch]$SkipNpmCi,
        [string]$RepoRoot,
        [string]$InstallDir,
        [string]$UserDataDir,
        [string]$DesktopDir = [Environment]::GetFolderPath("Desktop"),
        [string]$StartMenuProgramsDir = [Environment]::GetFolderPath("Programs")
    )

    $resolvedRepoRoot = if ($RepoRoot) { (Resolve-Path -LiteralPath $RepoRoot).Path } else { Get-DefaultRepoRoot }
    $tauriConfPath = Join-Path $resolvedRepoRoot "desktop-pilot\src-tauri\tauri.conf.json"
    if (-not (Test-Path -LiteralPath $tauriConfPath)) {
        throw "Arquivo de configuracao Tauri nao encontrado: $tauriConfPath"
    }
    $tauriConf = Get-Content -Raw -LiteralPath $tauriConfPath | ConvertFrom-Json
    $productName = $tauriConf.productName
    if ([string]::IsNullOrWhiteSpace($productName)) {
        throw "productName ausente em $tauriConfPath"
    }

    $resolvedInstallDir = if ($InstallDir) { $InstallDir } else { Get-DefaultInstallDir -ProductName $productName }
    $resolvedUserDataDir = if ($UserDataDir) { $UserDataDir } else { Get-DefaultUserDataDir }
    $commitFile = Join-Path $resolvedUserDataDir "installed-commit.txt"

    if (-not $SkipPull) {
        $currentBranch = Invoke-GitCommand -RepositoryPath $resolvedRepoRoot -Arguments @("rev-parse", "--abbrev-ref", "HEAD")
        if ($currentBranch -ne "main") {
            throw "O repositorio precisa estar na branch 'main' para atualizar (atual: '$currentBranch'). Use -SkipPull para testar outra branch."
        }
        Write-Host "==> Atualizando branch main (git pull --ff-only)..."
        Invoke-GitCommand -RepositoryPath $resolvedRepoRoot -Arguments @("pull", "--ff-only") | Out-Null
    }

    $headCommit = Invoke-GitCommand -RepositoryPath $resolvedRepoRoot -Arguments @("rev-parse", "HEAD")
    $shortCommit = if ($headCommit.Length -ge 7) { $headCommit.Substring(0, 7) } else { $headCommit }
    $installedCommit = Get-InstalledCommit -CommitFilePath $commitFile

    if (-not $Force -and $installedCommit -eq $headCommit) {
        Write-Host "Aplicativo ja esta atualizado (commit $shortCommit)."
        return [PSCustomObject]@{
            Status     = "UpToDate"
            Commit     = $headCommit
            InstallDir = $resolvedInstallDir
        }
    }

    $commitCountRaw = Invoke-GitCommand -RepositoryPath $resolvedRepoRoot -Arguments @("rev-list", "--count", "HEAD")
    $commitCount = 0
    if (-not [int]::TryParse($commitCountRaw, [ref]$commitCount)) {
        throw "Nao foi possivel obter a contagem de commits do Git: '$commitCountRaw'"
    }
    $installerVersion = Get-InstallerVersionFromCommitCount -CommitCount $commitCount

    $buildScript = Join-Path $resolvedRepoRoot "scripts\build-windows-installer.ps1"
    Write-Host "==> Construindo instalador v$installerVersion (commit $shortCommit)..."
    Invoke-InstallerBuild -BuildScriptPath $buildScript -Version $installerVersion -SkipNpmCi:$SkipNpmCi

    $nsisDir = Join-Path $resolvedRepoRoot "desktop-pilot\src-tauri\target\release\bundle\nsis"
    $installerFileName = "{0}_{1}_x64-setup.exe" -f $productName, $installerVersion
    $installerPath = Join-Path $nsisDir $installerFileName

    Write-Host "==> Instalando silenciosamente em '$resolvedInstallDir'..."
    Invoke-SilentInstaller -InstallerPath $installerPath -TargetInstallDir $resolvedInstallDir

    $installedExe = Join-Path $resolvedInstallDir "taticanalytics-pilot.exe"
    if (-not (Test-Path -LiteralPath $installedExe)) {
        throw "Executavel instalado nao encontrado apos a instalacao: $installedExe"
    }

    Write-Host "==> Atualizando atalhos..."
    $shortcutDirs = @($DesktopDir, $StartMenuProgramsDir)
    Remove-BrokenTempShortcuts -Directories $shortcutDirs | Out-Null

    $shortcutFileName = "$productName.lnk"
    if (-not [string]::IsNullOrWhiteSpace($DesktopDir)) {
        Set-AppShortcut -ShortcutPath (Join-Path $DesktopDir $shortcutFileName) -TargetExePath $installedExe -WorkingDirectory $resolvedInstallDir -Description $productName
    }
    if (-not [string]::IsNullOrWhiteSpace($StartMenuProgramsDir)) {
        Set-AppShortcut -ShortcutPath (Join-Path $StartMenuProgramsDir $shortcutFileName) -TargetExePath $installedExe -WorkingDirectory $resolvedInstallDir -Description $productName
    }

    Set-InstalledCommit -CommitFilePath $commitFile -CommitHash $headCommit

    Write-Host "Aplicativo atualizado com sucesso: v$installerVersion (commit $shortCommit) em '$resolvedInstallDir'."
    return [PSCustomObject]@{
        Status     = "Updated"
        Version    = $installerVersion
        Commit     = $headCommit
        InstallDir = $resolvedInstallDir
        ExePath    = $installedExe
    }
}

if ($MyInvocation.InvocationName -ne ".") {
    try {
        Update-TaticAnalyticsApp `
            -Force:$Force `
            -SkipPull:$SkipPull `
            -SkipNpmCi:$SkipNpmCi `
            -RepoRoot $RepoRoot `
            -InstallDir $InstallDir `
            -UserDataDir $UserDataDir | Out-Null
    }
    catch {
        Write-Error ("Falha ao atualizar o aplicativo: {0}" -f $_.Exception.Message)
        exit 1
    }
}
