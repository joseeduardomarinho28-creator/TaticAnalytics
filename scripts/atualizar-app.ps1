#requires -Version 5.1
<#
.SYNOPSIS
Atualiza o aplicativo instalado TaticAnalytics Pilot a partir da branch main e corrige os atalhos.

.DESCRIPTION
1. Antes do pull, verifica que a branch atual é `main`, a árvore de trabalho está limpa e não está à frente ou divergente do upstream; então executa `git pull --ff-only`.
2. Lê `desktop-pilot/src-tauri/tauri.conf.json` após o pull e valida o diretório de instalação absoluto sob `%LOCALAPPDATA%`.
3. Compara `HEAD` com `~/.taticanalytics/installed-commit.txt` e confere se o executável instalado e o registro de desinstalação correspondem; se tudo estiver em dia e `-Force` não for informado, sai sem reconstruir.
4. Recusa clone raso (para garantir versão `0.1.<contagem-de-commits>` monotônica), chama `scripts/build-windows-installer.ps1` e instala silenciosamente sem elevação.
5. Valida caminhos e reparse points antes de remover atalho quebrado de `TaticAnalytics Pilot.lnk` (apontando para `taticanalytics-pilot.exe` inexistente em `orca\acp-temp`) e recria os atalhos na Área de Trabalho e no Menu Iniciar.
6. Grava `~/.taticanalytics/installed-commit.txt` somente após instalação, executável e atalhos verificados.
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

function Get-DefaultInstallBaseDir {
    if (-not $env:LOCALAPPDATA) {
        throw "Variável de ambiente LOCALAPPDATA não está definida."
    }
    return [System.IO.Path]::GetFullPath($env:LOCALAPPDATA).TrimEnd('\', '/')
}

function Get-DefaultInstallDir {
    param([string]$ProductName = "TaticAnalytics Pilot")
    return (Join-Path (Get-DefaultInstallBaseDir) $ProductName)
}

function Get-DefaultUserDataDir {
    if (-not $env:USERPROFILE) {
        throw "Variável de ambiente USERPROFILE não está definida."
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
        throw "Comando 'git' não encontrado no PATH."
    }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $gitCmd.Source
    $quotedArgs = @("-C", $RepositoryPath) + $Arguments | ForEach-Object {
        if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ }
    }
    $psi.Arguments = $quotedArgs -join " "
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true

    $proc = New-Object System.Diagnostics.Process
    $proc.StartInfo = $psi
    try {
        $proc.Start() | Out-Null
        $stdoutTask = $proc.StandardOutput.ReadToEndAsync()
        $stderrTask = $proc.StandardError.ReadToEndAsync()
        $proc.WaitForExit()
        $stdout = $stdoutTask.GetAwaiter().GetResult()
        $stderr = $stderrTask.GetAwaiter().GetResult()
        $exitCode = $proc.ExitCode
    }
    finally {
        $proc.Dispose()
    }

    if ($exitCode -ne 0) {
        $details = @($stderr, $stdout) | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | ForEach-Object { $_.Trim() }
        throw "Falha ao executar 'git $($Arguments -join ' ')' (código $exitCode): $($details -join ' | ')"
    }
    return $stdout.Trim()
}

function Test-PathHasReparsePoint {
    param([Parameter(Mandatory = $true)][string]$Path)
    $full = [System.IO.Path]::GetFullPath($Path).TrimEnd('\', '/')
    $current = $full
    while (-not [string]::IsNullOrWhiteSpace($current)) {
        if (Test-Path -LiteralPath $current) {
            $item = Get-Item -LiteralPath $current -Force -ErrorAction Stop
            if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
                return $true
            }
        }
        $parent = Split-Path -Parent $current
        if ([string]::IsNullOrWhiteSpace($parent) -or $parent -eq $current) {
            break
        }
        $current = $parent
    }
    return $false
}

function Resolve-ValidatedInstallDir {
    param(
        [Parameter(Mandatory = $true)][string]$TargetInstallDir,
        [Parameter(Mandatory = $true)][string]$AllowedBaseDir,
        [string]$ProductName = "TaticAnalytics Pilot"
    )
    if ([string]::IsNullOrWhiteSpace($TargetInstallDir)) {
        throw "Diretório de instalação inválido."
    }
    if ($TargetInstallDir -match '["\r\n]') {
        throw "Diretório de instalação contém caracteres inválidos: $TargetInstallDir"
    }
    if ($TargetInstallDir -notmatch '^[A-Za-z]:\\') {
        throw "Diretório de instalação deve ser um caminho absoluto (ex.: %LOCALAPPDATA%\TaticAnalytics Pilot): $TargetInstallDir"
    }
    $canonicalBase = [System.IO.Path]::GetFullPath($AllowedBaseDir).TrimEnd('\', '/')
    $canonicalTarget = [System.IO.Path]::GetFullPath($TargetInstallDir).TrimEnd('\', '/')
    $basePrefix = $canonicalBase + "\"
    if (-not $canonicalTarget.StartsWith($basePrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Diretório de instalação deve ficar sob '$canonicalBase': $canonicalTarget"
    }
    if (Test-PathHasReparsePoint -Path $canonicalTarget) {
        throw "Diretório de instalação contém link simbólico ou junção (reparse point): $canonicalTarget"
    }
    if (Test-Path -LiteralPath $canonicalTarget) {
        try {
            $items = @(Get-ChildItem -LiteralPath $canonicalTarget -Force -ErrorAction Stop)
        }
        catch {
            throw "Não foi possível enumerar o diretório de instalação '$canonicalTarget': $($_.Exception.Message)"
        }
        if ($items.Count -gt 0) {
            $existingExe = Join-Path $canonicalTarget "taticanalytics-pilot.exe"
            $hasOurExe = Test-Path -LiteralPath $existingExe -PathType Leaf
            $hasOurReg = Test-UninstallRegistryMatches -ProductName $ProductName -ExpectedInstallDir $canonicalTarget
            if (-not ($hasOurExe -and $hasOurReg)) {
                throw "Diretório de instalação '$canonicalTarget' não está vazio e não contém uma instalação registrada de '$ProductName'."
            }
        }
    }
    return $canonicalTarget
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

function Test-UninstallRegistryMatches {
    param(
        [Parameter(Mandatory = $true)][string]$ProductName,
        [Parameter(Mandatory = $true)][string]$ExpectedInstallDir
    )
    $uninstallRoot = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall"
    if (-not (Test-Path -LiteralPath $uninstallRoot)) {
        return $false
    }
    $expectedCanonical = [System.IO.Path]::GetFullPath($ExpectedInstallDir).TrimEnd('\', '/')
    $entries = Get-ItemProperty -Path "$uninstallRoot\*" -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -eq $ProductName -or $_.PSChildName -eq $ProductName }
    foreach ($entry in $entries) {
        $rawLoc = [string]$entry.InstallLocation
        if ([string]::IsNullOrWhiteSpace($rawLoc)) {
            continue
        }
        $cleanLoc = $rawLoc.Trim().Trim('"')
        if ($cleanLoc -match '^[A-Za-z]:\\') {
            $locCanonical = [System.IO.Path]::GetFullPath($cleanLoc).TrimEnd('\', '/')
            if ($locCanonical.Equals($expectedCanonical, [System.StringComparison]::OrdinalIgnoreCase)) {
                return $true
            }
        }
    }
    return $false
}

function Get-InstallerVersionFromCommitCount {
    param([Parameter(Mandatory = $true)][int]$CommitCount)
    if ($CommitCount -lt 0) {
        throw "Contagem de commits inválida: $CommitCount"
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
        throw "Script de build não encontrado: $BuildScriptPath"
    }
    $buildParams = @{ Version = $Version }
    if ($SkipNpmCi) {
        $buildParams["SkipNpmCi"] = $true
    }
    & $BuildScriptPath @buildParams
    if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) {
        throw "Build do instalador falhou com código $LASTEXITCODE."
    }
}

function Invoke-SilentInstaller {
    param(
        [Parameter(Mandatory = $true)][string]$InstallerPath,
        [Parameter(Mandatory = $true)][string]$TargetInstallDir
    )
    if (-not (Test-Path -LiteralPath $InstallerPath)) {
        throw "Instalador não encontrado: $InstallerPath"
    }
    if ([string]::IsNullOrWhiteSpace($TargetInstallDir)) {
        throw "Diretório de instalação inválido."
    }
    if ($TargetInstallDir -match '["\r\n]') {
        throw "Diretório de instalação contém caracteres inválidos: $TargetInstallDir"
    }
    # No NSIS do Tauri, /NS desabilita a criação de atalhos pelo instalador (área de trabalho e menu Iniciar),
    # deixando apenas o helper deste script gerenciar atalhos. /D= precisa ser o último argumento sem aspas.
    $process = Start-Process -FilePath $InstallerPath -ArgumentList "/S /NS /D=$TargetInstallDir" -Wait -PassThru
    if ($process.ExitCode -ne 0) {
        throw "Instalador NSIS falhou com código $($process.ExitCode)."
    }
}

function Test-IsOurPilotTarget {
    param(
        [string]$TargetPath,
        [string]$KnownTargetPath
    )
    if ([string]::IsNullOrWhiteSpace($TargetPath)) {
        return $false
    }
    $cleanTarget = $TargetPath.Trim().Trim('"')
    if (-not [string]::IsNullOrWhiteSpace($KnownTargetPath) -and
        $cleanTarget.Equals($KnownTargetPath.Trim().Trim('"'), [System.StringComparison]::OrdinalIgnoreCase)) {
        return $true
    }
    $leaf = Split-Path -Leaf $cleanTarget
    return $leaf.Equals("taticanalytics-pilot.exe", [System.StringComparison]::OrdinalIgnoreCase)
}

function Test-IsBrokenPilotTempTarget {
    param([string]$TargetPath)
    if (-not (Test-IsOurPilotTarget -TargetPath $TargetPath)) {
        return $false
    }
    $cleanTarget = $TargetPath.Trim().Trim('"')
    if ($cleanTarget -inotmatch '[\\/]orca[\\/]acp-temp[\\/]') {
        return $false
    }
    # Só considera quebrado se o executável alvo não existir mais.
    return (-not (Test-Path -LiteralPath $cleanTarget -PathType Leaf))
}

function Test-SafeShortcutPath {
    param(
        [Parameter(Mandatory = $true)][string]$ShortcutPath,
        [Parameter(Mandatory = $true)][string]$AllowedDir
    )
    if ([string]::IsNullOrWhiteSpace($AllowedDir) -or -not (Test-Path -LiteralPath $AllowedDir)) {
        return $false
    }
    if (Test-PathHasReparsePoint -Path $AllowedDir) {
        return $false
    }
    $canonicalDir = [System.IO.Path]::GetFullPath($AllowedDir).TrimEnd('\', '/')
    $canonicalShortcut = [System.IO.Path]::GetFullPath($ShortcutPath)
    $parentDir = (Split-Path -Parent $canonicalShortcut).TrimEnd('\', '/')
    if (-not $parentDir.Equals($canonicalDir, [System.StringComparison]::OrdinalIgnoreCase)) {
        return $false
    }
    if (Test-Path -LiteralPath $canonicalShortcut) {
        $item = Get-Item -LiteralPath $canonicalShortcut -Force -ErrorAction Stop
        if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
            return $false
        }
        try {
            $currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent()
            if (-not $currentUser -or -not $currentUser.User) {
                return $false
            }
            $ownerSid = (Get-Acl -LiteralPath $canonicalShortcut).GetOwner([System.Security.Principal.SecurityIdentifier])
            if (-not $ownerSid -or -not $ownerSid.Equals($currentUser.User)) {
                return $false
            }
        }
        catch {
            return $false
        }
    }
    return $true
}

function Remove-BrokenTempShortcuts {
    param(
        [Parameter(Mandatory = $true)][string[]]$Directories,
        [string]$ShortcutFileName = "TaticAnalytics Pilot.lnk"
    )
    $wsh = New-Object -ComObject WScript.Shell
    $removed = @()
    foreach ($dir in $Directories) {
        if ([string]::IsNullOrWhiteSpace($dir) -or -not (Test-Path -LiteralPath $dir)) {
            continue
        }
        $candidatePath = Join-Path $dir $ShortcutFileName
        if (-not (Test-Path -LiteralPath $candidatePath)) {
            continue
        }
        if (-not (Test-SafeShortcutPath -ShortcutPath $candidatePath -AllowedDir $dir)) {
            Write-Warning "Atalho ignorado por segurança (caminho, reparse point ou proprietário inválido): $candidatePath"
            continue
        }
        $shortcut = $wsh.CreateShortcut($candidatePath)
        if (Test-IsBrokenPilotTempTarget -TargetPath $shortcut.TargetPath) {
            Remove-Item -LiteralPath $candidatePath -Force -ErrorAction Stop
            $removed += $candidatePath
        }
    }
    return $removed
}

function Set-AppShortcut {
    param(
        [Parameter(Mandatory = $true)][string]$ShortcutPath,
        [Parameter(Mandatory = $true)][string]$AllowedDir,
        [Parameter(Mandatory = $true)][string]$TargetExePath,
        [Parameter(Mandatory = $true)][string]$WorkingDirectory,
        [string]$Description = "TaticAnalytics Pilot"
    )
    if (-not (Test-SafeShortcutPath -ShortcutPath $ShortcutPath -AllowedDir $AllowedDir)) {
        throw "Caminho de atalho recusado por segurança: $ShortcutPath"
    }
    $wsh = New-Object -ComObject WScript.Shell
    if (Test-Path -LiteralPath $ShortcutPath -PathType Leaf) {
        $existing = $wsh.CreateShortcut($ShortcutPath)
        $existingTarget = [string]$existing.TargetPath
        if (-not (Test-IsOurPilotTarget -TargetPath $existingTarget -KnownTargetPath $TargetExePath)) {
            Write-Warning "Atalho homônimo '$ShortcutPath' aponta para outro destino ('$existingTarget') e foi preservado."
            return $false
        }
    }
    $shortcut = $wsh.CreateShortcut($ShortcutPath)
    $shortcut.TargetPath = $TargetExePath
    $shortcut.WorkingDirectory = $WorkingDirectory
    $shortcut.IconLocation = "$TargetExePath,0"
    $shortcut.Description = $Description
    $shortcut.Save()

    $verified = $wsh.CreateShortcut($ShortcutPath)
    if (-not ([string]$verified.TargetPath).Equals($TargetExePath, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Falha ao verificar o destino do atalho gravado: $ShortcutPath"
    }
    return $true
}

function Update-TaticAnalyticsApp {
    [CmdletBinding()]
    param(
        [switch]$Force,
        [switch]$SkipPull,
        [switch]$SkipNpmCi,
        [string]$RepoRoot,
        [string]$InstallDir,
        [string]$AllowedInstallBaseDir,
        [string]$UserDataDir,
        [string]$DesktopDir = [Environment]::GetFolderPath("Desktop"),
        [string]$StartMenuProgramsDir = [Environment]::GetFolderPath("Programs")
    )

    $resolvedRepoRoot = if ($RepoRoot) { (Resolve-Path -LiteralPath $RepoRoot).Path } else { Get-DefaultRepoRoot }

    if (-not $SkipPull) {
        $currentBranch = Invoke-GitCommand -RepositoryPath $resolvedRepoRoot -Arguments @("rev-parse", "--abbrev-ref", "HEAD")
        if ($currentBranch -ne "main") {
            throw "O repositório precisa estar na branch 'main' para atualizar (atual: '$currentBranch'). Use -SkipPull para testar outra branch."
        }
        $dirtyStatus = Invoke-GitCommand -RepositoryPath $resolvedRepoRoot -Arguments @("-c", "status.showUntrackedFiles=all", "-c", "diff.ignoreSubmodules=none", "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none")
        if (-not [string]::IsNullOrWhiteSpace($dirtyStatus)) {
            throw "A árvore de trabalho possui alterações não commitadas. Limpe ou guarde as alterações antes de atualizar."
        }
        Write-Host "==> Verificando remoto da branch main..."
        Invoke-GitCommand -RepositoryPath $resolvedRepoRoot -Arguments @("fetch", "--quiet") | Out-Null
        $upstreamRef = Invoke-GitCommand -RepositoryPath $resolvedRepoRoot -Arguments @("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
        $aheadBehindRaw = Invoke-GitCommand -RepositoryPath $resolvedRepoRoot -Arguments @("rev-list", "--left-right", "--count", "HEAD...$upstreamRef")
        $counts = $aheadBehindRaw -split '\s+'
        if ($counts.Count -lt 2) {
            throw "Não foi possível comparar HEAD com '$upstreamRef': '$aheadBehindRaw'"
        }
        $aheadCount = [int]$counts[0]
        if ($aheadCount -gt 0) {
            throw "A branch 'main' está à frente ou divergente de '$upstreamRef' ($aheadCount commit(s) local(is)). Resolva antes de atualizar."
        }
        Write-Host "==> Atualizando branch main (git pull --ff-only)..."
        Invoke-GitCommand -RepositoryPath $resolvedRepoRoot -Arguments @("pull", "--ff-only") | Out-Null
    }

    # Lê a configuração somente após o pull para refletir a revisão mais recente.
    $tauriConfPath = Join-Path $resolvedRepoRoot "desktop-pilot\src-tauri\tauri.conf.json"
    if (-not (Test-Path -LiteralPath $tauriConfPath)) {
        throw "Arquivo de configuração Tauri não encontrado: $tauriConfPath"
    }
    $tauriConf = Get-Content -Raw -LiteralPath $tauriConfPath | ConvertFrom-Json
    $productName = $tauriConf.productName
    if ([string]::IsNullOrWhiteSpace($productName)) {
        throw "productName ausente em $tauriConfPath"
    }

    $baseInstallDir = if ($AllowedInstallBaseDir) { $AllowedInstallBaseDir } else { Get-DefaultInstallBaseDir }
    $rawInstallDir = if ($InstallDir) { $InstallDir } else { Join-Path $baseInstallDir $productName }
    $resolvedInstallDir = Resolve-ValidatedInstallDir -TargetInstallDir $rawInstallDir -AllowedBaseDir $baseInstallDir -ProductName $productName

    $resolvedUserDataDir = if ($UserDataDir) { $UserDataDir } else { Get-DefaultUserDataDir }
    $commitFile = Join-Path $resolvedUserDataDir "installed-commit.txt"
    $installedExe = Join-Path $resolvedInstallDir "taticanalytics-pilot.exe"

    $isShallow = Invoke-GitCommand -RepositoryPath $resolvedRepoRoot -Arguments @("rev-parse", "--is-shallow-repository")
    if ($isShallow -eq "true") {
        throw "Repositório em clone raso (shallow clone) detectado. Execute 'git fetch --unshallow' para gerar uma versão monotônica válida."
    }

    $headCommit = Invoke-GitCommand -RepositoryPath $resolvedRepoRoot -Arguments @("rev-parse", "HEAD")
    $shortCommit = if ($headCommit.Length -ge 7) { $headCommit.Substring(0, 7) } else { $headCommit }
    $installedCommit = Get-InstalledCommit -CommitFilePath $commitFile

    $isInstalledExePresent = Test-Path -LiteralPath $installedExe -PathType Leaf
    $isRegistryMatching = Test-UninstallRegistryMatches -ProductName $productName -ExpectedInstallDir $resolvedInstallDir

    if (-not $Force -and $installedCommit -eq $headCommit -and $isInstalledExePresent -and $isRegistryMatching) {
        Write-Host "Aplicativo já está atualizado (commit $shortCommit)."
        return [PSCustomObject]@{
            Status     = "UpToDate"
            Commit     = $headCommit
            InstallDir = $resolvedInstallDir
        }
    }

    $commitCountRaw = Invoke-GitCommand -RepositoryPath $resolvedRepoRoot -Arguments @("rev-list", "--count", "HEAD")
    $commitCount = 0
    if (-not [int]::TryParse($commitCountRaw, [ref]$commitCount)) {
        throw "Não foi possível obter a contagem de commits do Git: '$commitCountRaw'"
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

    if (-not (Test-Path -LiteralPath $installedExe -PathType Leaf)) {
        throw "Executável instalado não encontrado após a instalação: $installedExe"
    }
    if (-not (Test-UninstallRegistryMatches -ProductName $productName -ExpectedInstallDir $resolvedInstallDir)) {
        throw "O aplicativo foi instalado em '$resolvedInstallDir', mas a entrada de desinstalação no registro não aponta para esse diretório (marcador não atualizado)."
    }

    Write-Host "==> Atualizando atalhos..."
    $shortcutFileName = "$productName.lnk"
    $shortcutDirs = @($DesktopDir, $StartMenuProgramsDir)
    try {
        Remove-BrokenTempShortcuts -Directories $shortcutDirs -ShortcutFileName $shortcutFileName | Out-Null
        if (-not [string]::IsNullOrWhiteSpace($DesktopDir)) {
            Set-AppShortcut -ShortcutPath (Join-Path $DesktopDir $shortcutFileName) -AllowedDir $DesktopDir -TargetExePath $installedExe -WorkingDirectory $resolvedInstallDir -Description $productName | Out-Null
        }
        if (-not [string]::IsNullOrWhiteSpace($StartMenuProgramsDir)) {
            Set-AppShortcut -ShortcutPath (Join-Path $StartMenuProgramsDir $shortcutFileName) -AllowedDir $StartMenuProgramsDir -TargetExePath $installedExe -WorkingDirectory $resolvedInstallDir -Description $productName | Out-Null
        }
        Set-InstalledCommit -CommitFilePath $commitFile -CommitHash $headCommit
    }
    catch {
        throw "O aplicativo foi instalado em '$resolvedInstallDir', mas falhou na etapa pós-instalação (atalhos/marcador): $($_.Exception.Message)"
    }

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
        Write-Error -Message ("Falha ao atualizar o aplicativo: {0}" -f $_.Exception.Message) -ErrorAction Continue
        exit 1
    }
}
