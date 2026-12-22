#requires -Version 5.1

. (Join-Path $PSScriptRoot 'atualizar-app.ps1')

Describe 'Atualizar App (scripts/atualizar-app.ps1)' {
    BeforeEach {
        $script:repo = Join-Path $TestDrive ('repo-' + [guid]::NewGuid().ToString('N'))
        $tauriDir = Join-Path $script:repo 'desktop-pilot\src-tauri'
        $scriptsDir = Join-Path $script:repo 'scripts'
        New-Item -ItemType Directory -Force -Path $tauriDir, $scriptsDir | Out-Null
        '{"productName":"TaticAnalytics Pilot","version":"0.1.0"}' | Set-Content -Path (Join-Path $tauriDir 'tauri.conf.json') -Encoding UTF8
        '# stub' | Set-Content -Path (Join-Path $scriptsDir 'build-windows-installer.ps1') -Encoding UTF8

        $script:installDir = Join-Path $TestDrive ('install-' + [guid]::NewGuid().ToString('N'))
        $script:userDataDir = Join-Path $TestDrive ('userdata-' + [guid]::NewGuid().ToString('N'))
        $script:desktopDir = Join-Path $TestDrive ('desktop-' + [guid]::NewGuid().ToString('N'))
        $script:startMenuDir = Join-Path $TestDrive ('startmenu-' + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Force -Path $script:installDir, $script:userDataDir, $script:desktopDir, $script:startMenuDir | Out-Null
    }

    It 'gera versao SemVer valida a partir da contagem de commits' {
        Get-InstallerVersionFromCommitCount -CommitCount 220 | Should Be '0.1.220'
        Get-InstallerVersionFromCommitCount -CommitCount 0 | Should Be '0.1.0'
        { Get-InstallerVersionFromCommitCount -CommitCount -1 } | Should Throw
    }

    It 'identifica atalhos quebrados apontando para orca\acp-temp' {
        Test-IsBrokenOrcaTempTarget -TargetPath 'C:\Users\josee\AppData\Roaming\orca\acp-temp\antigravity\run-1\ta194\taticanalytics-pilot.exe' | Should Be $true
        Test-IsBrokenOrcaTempTarget -TargetPath 'C:\Users\josee\AppData\Local\TaticAnalytics Pilot\taticanalytics-pilot.exe' | Should Be $false
        Test-IsBrokenOrcaTempTarget -TargetPath '' | Should Be $false
    }

    It 'nao reconstroi quando o commit instalado ja coincide com HEAD' {
        $commit = '1111111111111111111111111111111111111111'
        Set-InstalledCommit -CommitFilePath (Join-Path $script:userDataDir 'installed-commit.txt') -CommitHash $commit

        Mock Invoke-GitCommand {
            if ($Arguments -contains '--abbrev-ref') { return 'main' }
            if ($Arguments -contains 'pull') { return 'Already up to date.' }
            if ($Arguments -contains 'HEAD') { return $commit }
        }
        Mock Invoke-InstallerBuild {}
        Mock Invoke-SilentInstaller {}

        $result = Update-TaticAnalyticsApp -RepoRoot $script:repo -InstallDir $script:installDir -UserDataDir $script:userDataDir -DesktopDir $script:desktopDir -StartMenuProgramsDir $script:startMenuDir

        $result.Status | Should Be 'UpToDate'
        Assert-MockCalled Invoke-InstallerBuild -Times 0 -Scope It
        Assert-MockCalled Invoke-SilentInstaller -Times 0 -Scope It
    }

    It 'reconstroi quando -Force e informado mesmo com o mesmo commit' {
        $commit = '2222222222222222222222222222222222222222'
        Set-InstalledCommit -CommitFilePath (Join-Path $script:userDataDir 'installed-commit.txt') -CommitHash $commit

        Mock Invoke-GitCommand {
            if ($Arguments -contains '--count') { return '221' }
            if ($Arguments -contains 'HEAD') { return $commit }
        }
        Mock Invoke-InstallerBuild {}
        Mock Invoke-SilentInstaller {
            New-Item -ItemType File -Force -Path (Join-Path $TargetInstallDir 'taticanalytics-pilot.exe') | Out-Null
        }

        $result = Update-TaticAnalyticsApp -Force -SkipPull -RepoRoot $script:repo -InstallDir $script:installDir -UserDataDir $script:userDataDir -DesktopDir $script:desktopDir -StartMenuProgramsDir $script:startMenuDir

        $result.Status | Should Be 'Updated'
        $result.Version | Should Be '0.1.221'
        Assert-MockCalled Invoke-InstallerBuild -Times 1 -Exactly -Scope It -ParameterFilter { $Version -eq '0.1.221' }
        Assert-MockCalled Invoke-SilentInstaller -Times 1 -Exactly -Scope It
        (Test-Path -LiteralPath (Join-Path $script:desktopDir 'TaticAnalytics Pilot.lnk')) | Should Be $true
        (Test-Path -LiteralPath (Join-Path $script:startMenuDir 'TaticAnalytics Pilot.lnk')) | Should Be $true
    }

    It 'preserva commit gravado e app instalado quando o build falha' {
        $oldCommit = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        $newCommit = 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'
        $commitFile = Join-Path $script:userDataDir 'installed-commit.txt'
        Set-InstalledCommit -CommitFilePath $commitFile -CommitHash $oldCommit
        $existingExe = Join-Path $script:installDir 'taticanalytics-pilot.exe'
        'existing' | Set-Content -Path $existingExe -Encoding UTF8

        Mock Invoke-GitCommand {
            if ($Arguments -contains '--count') { return '222' }
            if ($Arguments -contains 'HEAD') { return $newCommit }
        }
        Mock Invoke-InstallerBuild { throw 'Falha simulada no build' }
        Mock Invoke-SilentInstaller {}

        { Update-TaticAnalyticsApp -SkipPull -RepoRoot $script:repo -InstallDir $script:installDir -UserDataDir $script:userDataDir -DesktopDir $script:desktopDir -StartMenuProgramsDir $script:startMenuDir } | Should Throw 'Falha simulada no build'

        Get-InstalledCommit -CommitFilePath $commitFile | Should Be $oldCommit
        (Test-Path -LiteralPath $existingExe) | Should Be $true
        Assert-MockCalled Invoke-SilentInstaller -Times 0 -Scope It
    }

    It 'recusa pull quando a branch atual nao e main' {
        Mock Invoke-GitCommand {
            if ($Arguments -contains '--abbrev-ref') { return 'feature/outra' }
        }

        { Update-TaticAnalyticsApp -RepoRoot $script:repo -InstallDir $script:installDir -UserDataDir $script:userDataDir -DesktopDir $script:desktopDir -StartMenuProgramsDir $script:startMenuDir } | Should Throw "branch 'main'"
    }

    It 'remove atalho quebrado de orca\acp-temp e recria apontando para o exe instalado' {
        $brokenLink = Join-Path $script:desktopDir 'TaticAnalytics Pilot Antigo.lnk'
        Set-AppShortcut -ShortcutPath $brokenLink -TargetExePath 'C:\Users\josee\AppData\Roaming\orca\acp-temp\antigravity\run-1\ta194\taticanalytics-pilot.exe' -WorkingDirectory 'C:\Users\josee\AppData\Roaming\orca\acp-temp\antigravity\run-1\ta194'

        $removed = Remove-BrokenTempShortcuts -Directories @($script:desktopDir)
        $removed.Count | Should Be 1
        (Test-Path -LiteralPath $brokenLink) | Should Be $false
    }
}
