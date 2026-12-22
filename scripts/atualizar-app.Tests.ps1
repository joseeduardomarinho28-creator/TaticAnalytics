#requires -Version 5.1

. (Join-Path $PSScriptRoot 'atualizar-app.ps1')

Describe 'Atualizar App (scripts/atualizar-app.ps1)' {
    BeforeEach {
        $script:baseDir = Join-Path $TestDrive ('base-' + [guid]::NewGuid().ToString('N'))
        $script:repo = Join-Path $script:baseDir 'repo'
        $tauriDir = Join-Path $script:repo 'desktop-pilot\src-tauri'
        $scriptsDir = Join-Path $script:repo 'scripts'
        New-Item -ItemType Directory -Force -Path $tauriDir, $scriptsDir | Out-Null
        '{"productName":"TaticAnalytics Pilot","version":"0.1.0"}' | Set-Content -Path (Join-Path $tauriDir 'tauri.conf.json') -Encoding UTF8
        '# stub' | Set-Content -Path (Join-Path $scriptsDir 'build-windows-installer.ps1') -Encoding UTF8

        $script:allowedBase = Join-Path $script:baseDir 'localappdata'
        $script:installDir = Join-Path $script:allowedBase 'TaticAnalytics Pilot'
        $script:userDataDir = Join-Path $script:baseDir 'userdata'
        $script:desktopDir = Join-Path $script:baseDir 'desktop'
        $script:startMenuDir = Join-Path $script:baseDir 'startmenu'
        New-Item -ItemType Directory -Force -Path $script:allowedBase, $script:installDir, $script:userDataDir, $script:desktopDir, $script:startMenuDir | Out-Null
    }

    It 'gera versão SemVer válida a partir da contagem de commits' {
        Get-InstallerVersionFromCommitCount -CommitCount 220 | Should Be '0.1.220'
        Get-InstallerVersionFromCommitCount -CommitCount 0 | Should Be '0.1.0'
        { Get-InstallerVersionFromCommitCount -CommitCount -1 } | Should Throw
    }

    It 'identifica apenas taticanalytics-pilot.exe inexistente em orca\acp-temp' {
        $missingTempExe = Join-Path $script:baseDir 'orca\acp-temp\run-1\taticanalytics-pilot.exe'
        Test-IsBrokenPilotTempTarget -TargetPath $missingTempExe | Should Be $true

        $otherExe = Join-Path $script:baseDir 'orca\acp-temp\run-1\outro-app.exe'
        Test-IsBrokenPilotTempTarget -TargetPath $otherExe | Should Be $false

        $existingTempDir = Join-Path $script:baseDir 'orca\acp-temp\run-live'
        New-Item -ItemType Directory -Force -Path $existingTempDir | Out-Null
        $existingTempExe = Join-Path $existingTempDir 'taticanalytics-pilot.exe'
        'alive' | Set-Content -Path $existingTempExe -Encoding UTF8
        Test-IsBrokenPilotTempTarget -TargetPath $existingTempExe | Should Be $false

        $normalExe = 'C:\Users\example\AppData\Local\TaticAnalytics Pilot\taticanalytics-pilot.exe'
        Test-IsBrokenPilotTempTarget -TargetPath $normalExe | Should Be $false
    }

    It 'valida caminho absoluto, pasta permitida, diretório personalizado com outro app e reparse point' {
        { Resolve-ValidatedInstallDir -TargetInstallDir 'TaticAnalytics Pilot' -AllowedBaseDir $script:allowedBase } | Should Throw 'absoluto'
        { Resolve-ValidatedInstallDir -TargetInstallDir (Join-Path $script:baseDir 'fora\TaticAnalytics Pilot') -AllowedBaseDir $script:allowedBase } | Should Throw 'deve ficar sob'
        Resolve-ValidatedInstallDir -TargetInstallDir $script:installDir -AllowedBaseDir $script:allowedBase | Should Be $script:installDir

        $otherAppDir = Join-Path $script:allowedBase 'OutroApp'
        New-Item -ItemType Directory -Force -Path $otherAppDir | Out-Null
        'outro' | Set-Content -Path (Join-Path $otherAppDir 'outro.exe') -Encoding UTF8
        { Resolve-ValidatedInstallDir -TargetInstallDir $otherAppDir -AllowedBaseDir $script:allowedBase -ProductName 'TaticAnalytics Pilot' } | Should Throw 'não está vazio'

        'ocupado' | Set-Content -Path (Join-Path $script:installDir 'outro-arquivo.txt') -Encoding UTF8
        { Resolve-ValidatedInstallDir -TargetInstallDir $script:installDir -AllowedBaseDir $script:allowedBase -ProductName 'TaticAnalytics Pilot' } | Should Throw 'não está vazio'
        Remove-Item -LiteralPath (Join-Path $script:installDir 'outro-arquivo.txt') -Force

        $junctionTarget = Join-Path $script:baseDir 'real-target'
        New-Item -ItemType Directory -Force -Path $junctionTarget | Out-Null
        $junctionPath = Join-Path $script:allowedBase 'JunctionApp'
        & cmd /c "mklink /J `"$junctionPath`" `"$junctionTarget`"" 2>&1 | Out-Null
        try {
            { Resolve-ValidatedInstallDir -TargetInstallDir $junctionPath -AllowedBaseDir $script:allowedBase } | Should Throw 'reparse point'
            Test-SafeShortcutPath -ShortcutPath (Join-Path $junctionPath 'TaticAnalytics Pilot.lnk') -AllowedDir $junctionPath | Should Be $false
        }
        finally {
            if (Test-Path -LiteralPath $junctionPath) {
                & cmd /c "rmdir `"$junctionPath`"" 2>&1 | Out-Null
            }
        }
    }

    It 'não reconstrói quando commit, executável e registro coincidem' {
        $commit = '1111111111111111111111111111111111111111'
        Set-InstalledCommit -CommitFilePath (Join-Path $script:userDataDir 'installed-commit.txt') -CommitHash $commit
        New-Item -ItemType File -Force -Path (Join-Path $script:installDir 'taticanalytics-pilot.exe') | Out-Null

        Mock Invoke-GitCommand {
            if ($Arguments -contains 'HEAD') { return $commit }
        }
        Mock Test-UninstallRegistryMatches { return $true }
        Mock Invoke-InstallerBuild {}
        Mock Invoke-SilentInstaller {}

        $result = Update-TaticAnalyticsApp -SkipPull -RepoRoot $script:repo -InstallDir $script:installDir -AllowedInstallBaseDir $script:allowedBase -UserDataDir $script:userDataDir -DesktopDir $script:desktopDir -StartMenuProgramsDir $script:startMenuDir

        $result.Status | Should Be 'UpToDate'
        Assert-MockCalled Invoke-InstallerBuild -Times 0 -Scope It
        Assert-MockCalled Invoke-SilentInstaller -Times 0 -Scope It
    }

    It 'reinstala mesmo com commit igual se o executável instalado foi removido' {
        $commit = '1111111111111111111111111111111111111111'
        Set-InstalledCommit -CommitFilePath (Join-Path $script:userDataDir 'installed-commit.txt') -CommitHash $commit

        Mock Invoke-GitCommand {
            if ($Arguments -contains '--is-shallow-repository') { return 'false' }
            if ($Arguments -contains '--count') { return '221' }
            if ($Arguments -contains 'HEAD') { return $commit }
        }
        Mock Test-UninstallRegistryMatches { return $true }
        Mock Invoke-InstallerBuild {}
        Mock Invoke-SilentInstaller {
            New-Item -ItemType File -Force -Path (Join-Path $TargetInstallDir 'taticanalytics-pilot.exe') | Out-Null
        }

        $result = Update-TaticAnalyticsApp -SkipPull -RepoRoot $script:repo -InstallDir $script:installDir -AllowedInstallBaseDir $script:allowedBase -UserDataDir $script:userDataDir -DesktopDir $script:desktopDir -StartMenuProgramsDir $script:startMenuDir

        $result.Status | Should Be 'Updated'
        Assert-MockCalled Invoke-InstallerBuild -Times 1 -Exactly -Scope It
        Assert-MockCalled Invoke-SilentInstaller -Times 1 -Exactly -Scope It
    }

    It 'recusa clone raso (shallow clone)' {
        Mock Invoke-GitCommand {
            if ($Arguments -contains '--is-shallow-repository') { return 'true' }
            if ($Arguments -contains 'HEAD') { return '3333333333333333333333333333333333333333' }
        }
        Mock Test-UninstallRegistryMatches { return $false }

        { Update-TaticAnalyticsApp -SkipPull -RepoRoot $script:repo -InstallDir $script:installDir -AllowedInstallBaseDir $script:allowedBase -UserDataDir $script:userDataDir -DesktopDir $script:desktopDir -StartMenuProgramsDir $script:startMenuDir } | Should Throw 'shallow clone'
    }

    It 'preserva commit gravado quando o build falha' {
        $oldCommit = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        $newCommit = 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'
        $commitFile = Join-Path $script:userDataDir 'installed-commit.txt'
        Set-InstalledCommit -CommitFilePath $commitFile -CommitHash $oldCommit
        $existingExe = Join-Path $script:installDir 'taticanalytics-pilot.exe'
        'existing' | Set-Content -Path $existingExe -Encoding UTF8

        Mock Invoke-GitCommand {
            if ($Arguments -contains '--is-shallow-repository') { return 'false' }
            if ($Arguments -contains '--count') { return '222' }
            if ($Arguments -contains 'HEAD') { return $newCommit }
        }
        Mock Test-UninstallRegistryMatches { return $true }
        Mock Invoke-InstallerBuild { throw 'Falha simulada no build' }
        Mock Invoke-SilentInstaller {}

        { Update-TaticAnalyticsApp -SkipPull -RepoRoot $script:repo -InstallDir $script:installDir -AllowedInstallBaseDir $script:allowedBase -UserDataDir $script:userDataDir -DesktopDir $script:desktopDir -StartMenuProgramsDir $script:startMenuDir } | Should Throw 'Falha simulada no build'

        Get-InstalledCommit -CommitFilePath $commitFile | Should Be $oldCommit
        (Test-Path -LiteralPath $existingExe) | Should Be $true
        Assert-MockCalled Invoke-SilentInstaller -Times 0 -Scope It
    }

    It 'não grava novo commit quando o instalador NSIS falha' {
        $oldCommit = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        $newCommit = 'cccccccccccccccccccccccccccccccccccccccc'
        $commitFile = Join-Path $script:userDataDir 'installed-commit.txt'
        Set-InstalledCommit -CommitFilePath $commitFile -CommitHash $oldCommit

        Mock Invoke-GitCommand {
            if ($Arguments -contains '--is-shallow-repository') { return 'false' }
            if ($Arguments -contains '--count') { return '223' }
            if ($Arguments -contains 'HEAD') { return $newCommit }
        }
        Mock Test-UninstallRegistryMatches { return $false }
        Mock Invoke-InstallerBuild {}
        Mock Invoke-SilentInstaller { throw 'Instalador NSIS falhou com código 2.' }

        { Update-TaticAnalyticsApp -SkipPull -RepoRoot $script:repo -InstallDir $script:installDir -AllowedInstallBaseDir $script:allowedBase -UserDataDir $script:userDataDir -DesktopDir $script:desktopDir -StartMenuProgramsDir $script:startMenuDir } | Should Throw 'Instalador NSIS falhou'

        Get-InstalledCommit -CommitFilePath $commitFile | Should Be $oldCommit
    }

    It 'preserva atalho homônimo que aponta para outro programa' {
        $homonymLink = Join-Path $script:desktopDir 'TaticAnalytics Pilot.lnk'
        $otherExe = Join-Path $script:baseDir 'outro-programa.exe'
        'other' | Set-Content -Path $otherExe -Encoding UTF8
        $wsh = New-Object -ComObject WScript.Shell
        $sc = $wsh.CreateShortcut($homonymLink)
        $sc.TargetPath = $otherExe
        $sc.WorkingDirectory = $script:baseDir
        $sc.Save()

        $ourExe = Join-Path $script:installDir 'taticanalytics-pilot.exe'
        'ours' | Set-Content -Path $ourExe -Encoding UTF8

        $written = Set-AppShortcut -ShortcutPath $homonymLink -AllowedDir $script:desktopDir -TargetExePath $ourExe -WorkingDirectory $script:installDir -WarningAction SilentlyContinue
        $written | Should Be $false

        $after = $wsh.CreateShortcut($homonymLink)
        $after.TargetPath | Should Be $otherExe
    }

    It 'preserva atalho homônimo de outro programa no fluxo completo de atualização' {
        $homonymLink = Join-Path $script:desktopDir 'TaticAnalytics Pilot.lnk'
        $otherExe = Join-Path $script:baseDir 'outro-programa.exe'
        'other' | Set-Content -Path $otherExe -Encoding UTF8
        $wsh = New-Object -ComObject WScript.Shell
        $sc = $wsh.CreateShortcut($homonymLink)
        $sc.TargetPath = $otherExe
        $sc.WorkingDirectory = $script:baseDir
        $sc.Save()

        Mock Invoke-GitCommand {
            if ($Arguments -contains '--is-shallow-repository') { return 'false' }
            if ($Arguments -contains '--count') { return '224' }
            if ($Arguments -contains 'HEAD') { return 'dddddddddddddddddddddddddddddddddddddddd' }
        }
        Mock Test-UninstallRegistryMatches { return $true }
        Mock Invoke-InstallerBuild {}
        Mock Invoke-SilentInstaller {
            New-Item -ItemType File -Force -Path (Join-Path $TargetInstallDir 'taticanalytics-pilot.exe') | Out-Null
        }

        $result = Update-TaticAnalyticsApp -SkipPull -RepoRoot $script:repo -InstallDir $script:installDir -AllowedInstallBaseDir $script:allowedBase -UserDataDir $script:userDataDir -DesktopDir $script:desktopDir -StartMenuProgramsDir $script:startMenuDir -WarningAction SilentlyContinue
        $result.Status | Should Be 'Updated'

        $after = $wsh.CreateShortcut($homonymLink)
        $after.TargetPath | Should Be $otherExe
    }

    It 'falha sem gravar marcador quando o registro HKCU não corresponde após o NSIS' {
        $commitFile = Join-Path $script:userDataDir 'installed-commit.txt'
        Mock Invoke-GitCommand {
            if ($Arguments -contains '--is-shallow-repository') { return 'false' }
            if ($Arguments -contains '--count') { return '225' }
            if ($Arguments -contains 'HEAD') { return 'eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee' }
        }
        Mock Test-UninstallRegistryMatches { return $false }
        Mock Invoke-InstallerBuild {}
        Mock Invoke-SilentInstaller {
            New-Item -ItemType File -Force -Path (Join-Path $TargetInstallDir 'taticanalytics-pilot.exe') | Out-Null
        }

        { Update-TaticAnalyticsApp -SkipPull -RepoRoot $script:repo -InstallDir $script:installDir -AllowedInstallBaseDir $script:allowedBase -UserDataDir $script:userDataDir -DesktopDir $script:desktopDir -StartMenuProgramsDir $script:startMenuDir } | Should Throw 'registro não aponta'
        (Test-Path -LiteralPath $commitFile) | Should Be $false
    }

    It 'remove apenas o atalho exato quebrado e ignora outros nomes' {
        $exactLink = Join-Path $script:desktopDir 'TaticAnalytics Pilot.lnk'
        $otherLink = Join-Path $script:desktopDir 'Outro Atalho.lnk'
        $missingTempExe = Join-Path $script:baseDir 'orca\acp-temp\run-1\taticanalytics-pilot.exe'
        $missingTempDir = Split-Path -Parent $missingTempExe

        Set-AppShortcut -ShortcutPath $exactLink -AllowedDir $script:desktopDir -TargetExePath $missingTempExe -WorkingDirectory $missingTempDir
        Set-AppShortcut -ShortcutPath $otherLink -AllowedDir $script:desktopDir -TargetExePath $missingTempExe -WorkingDirectory $missingTempDir

        $removed = Remove-BrokenTempShortcuts -Directories @($script:desktopDir) -ShortcutFileName 'TaticAnalytics Pilot.lnk'
        $removed.Count | Should Be 1
        (Test-Path -LiteralPath $exactLink) | Should Be $false
        (Test-Path -LiteralPath $otherLink) | Should Be $true
    }

}

Describe 'Atualizar App - fluxo real de git pull --ff-only' {
    BeforeEach {
        $script:gitBase = Join-Path $TestDrive ('git-' + [guid]::NewGuid().ToString('N'))
        $script:bareRepo = Join-Path $script:gitBase 'remote.git'
        $script:seedRepo = Join-Path $script:gitBase 'seed'
        $script:localRepo = Join-Path $script:gitBase 'local'
        $script:allowedBase = Join-Path $script:gitBase 'localappdata'
        $script:installDir = Join-Path $script:allowedBase 'TaticAnalytics Pilot'
        $script:userDataDir = Join-Path $script:gitBase 'userdata'
        $script:desktopDir = Join-Path $script:gitBase 'desktop'
        $script:startMenuDir = Join-Path $script:gitBase 'startmenu'
        New-Item -ItemType Directory -Force -Path $script:gitBase, $script:allowedBase, $script:installDir, $script:userDataDir, $script:desktopDir, $script:startMenuDir | Out-Null

            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            try {
                & git init --bare $script:bareRepo 2>&1 | Out-Null
                & git clone $script:bareRepo $script:seedRepo 2>&1 | Out-Null
                & git -C $script:seedRepo config user.email "test@example.com"
                & git -C $script:seedRepo config user.name "Test User"
                & git -C $script:seedRepo checkout -b main 2>&1 | Out-Null

                $seedTauri = Join-Path $script:seedRepo 'desktop-pilot\src-tauri'
                $seedScripts = Join-Path $script:seedRepo 'scripts'
                New-Item -ItemType Directory -Force -Path $seedTauri, $seedScripts | Out-Null
                '{"productName":"TaticAnalytics Pilot","version":"0.1.0"}' | Set-Content -Path (Join-Path $seedTauri 'tauri.conf.json') -Encoding UTF8
                '# stub' | Set-Content -Path (Join-Path $seedScripts 'build-windows-installer.ps1') -Encoding UTF8
                & git -C $script:seedRepo add -A
                & git -C $script:seedRepo commit -m "chore: initial commit" 2>&1 | Out-Null
                & git -C $script:seedRepo push -u origin main 2>&1 | Out-Null
                & git -C $script:bareRepo symbolic-ref HEAD refs/heads/main

                & git clone $script:bareRepo $script:localRepo 2>&1 | Out-Null
                & git -C $script:localRepo config user.email "test@example.com"
                & git -C $script:localRepo config user.name "Test User"
            }
            finally {
                $ErrorActionPreference = $prevEap
            }
        }

        It 'faz fast-forward real com commit novo no remoto mesmo com stderr do git' {
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            try {
                'v2' | Set-Content -Path (Join-Path $script:seedRepo 'change.txt') -Encoding UTF8
                & git -C $script:seedRepo add -A
                & git -C $script:seedRepo commit -m "feat: remote update" 2>&1 | Out-Null
                & git -C $script:seedRepo push origin main 2>&1 | Out-Null
            }
            finally {
                $ErrorActionPreference = $prevEap
            }

            Mock Test-UninstallRegistryMatches { return $true }
            Mock Invoke-InstallerBuild {}
            Mock Invoke-SilentInstaller {
                New-Item -ItemType File -Force -Path (Join-Path $TargetInstallDir 'taticanalytics-pilot.exe') | Out-Null
            }

            $result = Update-TaticAnalyticsApp -RepoRoot $script:localRepo -InstallDir $script:installDir -AllowedInstallBaseDir $script:allowedBase -UserDataDir $script:userDataDir -DesktopDir $script:desktopDir -StartMenuProgramsDir $script:startMenuDir

            $result.Status | Should Be 'Updated'
            $result.Version | Should Be '0.1.2'
            Assert-MockCalled Invoke-InstallerBuild -Times 1 -Exactly -Scope It
            Assert-MockCalled Invoke-SilentInstaller -Times 1 -Exactly -Scope It
        }

        It 'recusa árvore de trabalho suja antes do pull' {
            'dirty' | Set-Content -Path (Join-Path $script:localRepo 'untracked.txt') -Encoding UTF8
            { Update-TaticAnalyticsApp -RepoRoot $script:localRepo -InstallDir $script:installDir -AllowedInstallBaseDir $script:allowedBase -UserDataDir $script:userDataDir -DesktopDir $script:desktopDir -StartMenuProgramsDir $script:startMenuDir } | Should Throw 'não commitadas'
        }

        It 'recusa branch diferente de main antes do pull' {
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            try { & git -C $script:localRepo checkout -b feature/outra 2>&1 | Out-Null } finally { $ErrorActionPreference = $prevEap }
            { Update-TaticAnalyticsApp -RepoRoot $script:localRepo -InstallDir $script:installDir -AllowedInstallBaseDir $script:allowedBase -UserDataDir $script:userDataDir -DesktopDir $script:desktopDir -StartMenuProgramsDir $script:startMenuDir } | Should Throw "branch 'main'"
        }

        It 'recusa main divergente do upstream antes do pull' {
            $prevEap = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            try {
                'remote-only' | Set-Content -Path (Join-Path $script:seedRepo 'remote.txt') -Encoding UTF8
                & git -C $script:seedRepo add -A
                & git -C $script:seedRepo commit -m "feat: remote diverge" 2>&1 | Out-Null
                & git -C $script:seedRepo push origin main 2>&1 | Out-Null

                'local-only' | Set-Content -Path (Join-Path $script:localRepo 'local.txt') -Encoding UTF8
                & git -C $script:localRepo add -A
                & git -C $script:localRepo commit -m "feat: local diverge" 2>&1 | Out-Null
            }
            finally {
                $ErrorActionPreference = $prevEap
            }
            { Update-TaticAnalyticsApp -RepoRoot $script:localRepo -InstallDir $script:installDir -AllowedInstallBaseDir $script:allowedBase -UserDataDir $script:userDataDir -DesktopDir $script:desktopDir -StartMenuProgramsDir $script:startMenuDir } | Should Throw 'à frente ou divergente'
        }
}
