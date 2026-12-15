#requires -Version 5.1

. (Join-Path (Split-Path -Parent $PSScriptRoot) 'setup-windows.ps1')

Describe 'Setup Windows' {
    BeforeEach {
        Mock Get-SetupJdk { 'jdk17' }
        Mock Find-SetupApplication { $Name }
        Mock Get-SetupPython { 'python.exe' }
        Mock Test-SetupPython { $true }
        Mock Test-SetupRequirements { $true }
        Mock Confirm-SetupAction { $true }
        Mock Invoke-SetupNative {}
        Mock Invoke-SetupPackage {}
    }

    It 'checks without prompting, installing, or packaging when tools are missing' {
        Mock Get-SetupJdk {}
        Mock Find-SetupApplication { if ($Name -eq 'winget.exe') { $Name } }
        Mock Get-SetupPython {}

        Invoke-WindowsSetup -Root $TestDrive -Check -Pipeline -Models

        Assert-MockCalled Confirm-SetupAction -Times 0 -Scope It
        Assert-MockCalled Invoke-SetupNative -Times 0 -Scope It
        Assert-MockCalled Invoke-SetupPackage -Times 0 -Scope It
    }

    It 'checks the model hash offline when explicitly requested' {
        Invoke-WindowsSetup -Root $TestDrive -Check -Models

        Assert-MockCalled Invoke-SetupNative -Times 1 -Exactly -Scope It -ParameterFilter {
            $ArgumentList -contains '--verify-only'
        }
        Assert-MockCalled Confirm-SetupAction -Times 0 -Scope It
        Assert-MockCalled Invoke-SetupPackage -Times 0 -Scope It
    }

    It 'checks missing pipeline requirements without running any setup command' {
        $root = Join-Path $TestDrive 'missing-requirements'
        $venvScripts = Join-Path $root 'cv_pipeline/.venv/Scripts'
        New-Item -ItemType Directory -Path $venvScripts | Out-Null
        New-Item -ItemType File -Path (Join-Path $venvScripts 'python.exe') | Out-Null
        Mock Test-SetupRequirements { $false }

        Invoke-WindowsSetup -Root $root -Check -Pipeline

        Assert-MockCalled Test-SetupRequirements -Times 1 -Exactly -Scope It
        Assert-MockCalled Confirm-SetupAction -Times 0 -Scope It
        Assert-MockCalled Invoke-SetupNative -Times 0 -Scope It
        Assert-MockCalled Invoke-SetupPackage -Times 0 -Scope It
    }

    It 'honors a refusal to install the missing JDK' {
        Mock Get-SetupJdk {}
        Mock Confirm-SetupAction { $false }

        { Invoke-WindowsSetup -Root $TestDrive } | Should Throw 'Setup pendente'
        Assert-MockCalled Invoke-SetupNative -Times 0 -Scope It
        Assert-MockCalled Invoke-SetupPackage -Times 0 -Scope It
    }

    It 'uses the exact WinGet ID after confirmation and waits for a new session' {
        Mock Get-SetupJdk {}

        { Invoke-WindowsSetup -Root $TestDrive } | Should Not Throw
        Assert-MockCalled Invoke-SetupNative -Times 1 -Exactly -Scope It -ParameterFilter {
            $Executable -eq 'winget.exe' -and $ArgumentList -contains 'Microsoft.OpenJDK.17' -and
            $ArgumentList -contains '--exact' -and $ArgumentList -contains '--no-upgrade' -and
            $AdditionalSuccessCodes -contains 0x8A150061 -and $AdditionalSuccessCodes -contains 0x8A15010D
        }
        Assert-MockCalled Invoke-SetupPackage -Times 0 -Scope It
    }

    It 'packages with the existing tools without Python or model downloads by default' {
        Mock Get-SetupPython {}

        Invoke-WindowsSetup -Root $TestDrive
        Assert-MockCalled Get-SetupPython -Times 0 -Scope It
        Assert-MockCalled Invoke-SetupNative -Times 0 -Scope It
        Assert-MockCalled Invoke-SetupPackage -Times 1 -Exactly -Scope It
    }

    It 'installs pipeline requirements only after confirmation' {
        Invoke-WindowsSetup -Root $TestDrive -Pipeline
        Assert-MockCalled Invoke-SetupNative -Times 2 -Exactly -Scope It
        Assert-MockCalled Invoke-SetupNative -Times 1 -Exactly -Scope It -ParameterFilter {
            $ArgumentList -contains 'pip' -and $ArgumentList -contains 'install'
        }
    }

    It 'honors refusal of the package build alone' {
        Mock Confirm-SetupAction { $Question -notlike 'Gerar*' }

        { Invoke-WindowsSetup -Root $TestDrive -Pipeline -Models } | Should Throw 'Setup pendente'
        Assert-MockCalled Invoke-SetupNative -Times 3 -Exactly -Scope It
        Assert-MockCalled Confirm-SetupAction -Times 1 -Exactly -Scope It -ParameterFilter {
            $Question -like 'Gerar*'
        }
        Assert-MockCalled Invoke-SetupPackage -Times 0 -Scope It
    }

    It 'honors refusal of Python dependencies and model download' {
        Mock Confirm-SetupAction { $Question -like 'Gerar*' }

        { Invoke-WindowsSetup -Root $TestDrive -Pipeline -Models } | Should Throw 'Setup pendente'
        Assert-MockCalled Invoke-SetupNative -Times 0 -Scope It
        Assert-MockCalled Invoke-SetupPackage -Times 1 -Exactly -Scope It
    }

    It 'delegates an approved model download to the existing verifier' {
        Invoke-WindowsSetup -Root $TestDrive -Models
        Assert-MockCalled Invoke-SetupNative -Times 1 -Exactly -Scope It -ParameterFilter {
            ($ArgumentList -like '*scripts*fetch_models.py') -and
            $ArgumentList -notcontains '--models-dir' -and $ArgumentList -notcontains '--verify-only'
        }
    }

    It 'reuses a complete image and an existing Python environment' {
        $image = Join-Path $TestDrive 'frontend/target/windows-app/TaticAnalytics'
        $server = Join-Path $image 'app/server'
        $venvScripts = Join-Path $TestDrive 'cv_pipeline/.venv/Scripts'
        New-Item -ItemType Directory -Path $server, $venvScripts | Out-Null
        New-Item -ItemType File -Path (Join-Path $server 'TaticAnalyticsServer.jar'),
            (Join-Path $image 'TaticAnalytics.exe'), (Join-Path $venvScripts 'python.exe') | Out-Null

        Invoke-WindowsSetup -Root $TestDrive -Pipeline
        Assert-MockCalled Confirm-SetupAction -Times 0 -Scope It
        Assert-MockCalled Invoke-SetupNative -Times 0 -Scope It
        Assert-MockCalled Invoke-SetupPackage -Times 0 -Scope It
    }
}

Describe 'Confirm-SetupAction' {
    It 'prompts with N as the default and refuses Enter' {
        Mock Read-Host { '' }

        Confirm-SetupAction 'Continuar?' | Should Be $false
        Assert-MockCalled Read-Host -Times 1 -Exactly -Scope It -ParameterFilter {
            $Prompt -eq 'Continuar? [s/N]'
        }
    }

    It 'accepts s and sim, case-insensitively' {
        foreach ($answer in 's', 'sim', 'S', 'SIM') {
            Mock Read-Host { $answer }
            Confirm-SetupAction 'Continuar?' | Should Be $true
        }
    }

    It 'refuses other nonempty answers' {
        foreach ($answer in 'n', 'no', 'y', 'yes', 'sim!', ' s ') {
            Mock Read-Host { $answer }
            Confirm-SetupAction 'Continuar?' | Should Be $false
        }
    }
}

Describe 'Invoke-SetupNative' {
    It 'accepts the two already-installed exit codes only when allowed' {
        foreach ($code in 0x8A150061, 0x8A15010D) {
            $arguments = @('/d', '/c', 'exit', "$code")
            { Invoke-SetupNative 'cmd.exe' $arguments 'Teste' } | Should Throw "código $code"
            { Invoke-SetupNative 'cmd.exe' $arguments 'Teste' -AdditionalSuccessCodes $code } | Should Not Throw
        }
    }

    It 'reports unrelated native exit codes as errors' {
        { Invoke-SetupNative 'cmd.exe' @('/d', '/c', 'exit', '1') 'Teste' -AdditionalSuccessCodes 0x8A150061 } |
            Should Throw 'código 1'
    }
}
