<#
.SYNOPSIS
    Confere os pré-requisitos e empacota o TaticAnalytics no Windows x64.
.DESCRIPTION
    Procura JDK 17 x64 e Maven e reutiliza uma imagem existente.
    Responda s ou sim para confirmar uma ação.
.PARAMETER Check
    Confere os itens solicitados sem perguntar, instalar, baixar ou compilar.
.PARAMETER Pipeline
    Confere ou prepara o ambiente Python 3.12 x64 em cv_pipeline/.venv.
.PARAMETER Models
    Verifica o peso YOLO26n por SHA-256 e oferece o download se necessário.
    Com -Check, verifica somente o arquivo local. Respeita TATIC_MODELS_DIR.
.EXAMPLE
    .\setup-windows.ps1 -Check -Pipeline -Models
#>

#requires -Version 5.1
[CmdletBinding()]
param(
    [switch]$Check,
    [switch]$Pipeline,
    [switch]$Models
)

function Get-SetupJdk {
    $jpackage = Get-Command jpackage.exe -CommandType Application -ErrorAction SilentlyContinue
    $candidates = @($env:JAVA_HOME)
    if ($jpackage) {
        $candidates += Split-Path -Parent (Split-Path -Parent $jpackage.Source)
    }
    foreach ($candidate in $candidates) {
        if (-not $candidate) { continue }
        $release = Join-Path $candidate 'release'
        if ((Test-Path -LiteralPath (Join-Path $candidate 'bin/jpackage.exe') -PathType Leaf) -and
            (Test-Path -LiteralPath (Join-Path $candidate 'bin/javac.exe') -PathType Leaf) -and
            (Test-Path -LiteralPath $release -PathType Leaf)) {
            $metadata = Get-Content -LiteralPath $release -Raw
            if ($metadata -match '(?m)^JAVA_VERSION="17(?:[.+-][^"]*)?"\r?$' -and
                $metadata -match '(?m)^OS_ARCH="(?:amd64|x86_64)"\r?$') {
                return $candidate
            }
        }
    }
}

function Find-SetupApplication {
    param([string]$Name)
    $command = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($command) { return $command.Source }
}

function Test-SetupPython {
    param([string]$Executable)
    $ErrorActionPreference = 'SilentlyContinue'
    & $Executable -I -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32)' *> $null
    return ($? -and $LASTEXITCODE -eq 0)
}

function Get-SetupPython {
    $launcher = Find-SetupApplication 'py.exe'
    if ($launcher) {
        # Liste instalações sem pedir ao launcher para instalar uma versão ausente.
        $ErrorActionPreference = 'SilentlyContinue'
        foreach ($entry in (& $launcher -0p 2>$null)) {
            if ($entry -match '^\s+-(?:V:(?:PythonCore/)?)?3\.12(?:-64)?\s+\*?\s*(.+python\.exe)\s*$') {
                $candidate = $Matches[1]
                if ($candidate -notlike '*\Microsoft\WindowsApps\*' -and
                    (Test-SetupPython $candidate)) { return $candidate }
            }
        }
    }

    $python = Find-SetupApplication 'python.exe'
    if ($python -and $python -notlike '*\Microsoft\WindowsApps\*' -and (Test-SetupPython $python)) {
        return $python
    }
}

function Confirm-SetupAction {
    param([string]$Question)
    return ((Read-Host "$Question [s/N]") -match '^(s|sim)$')
}

function Invoke-SetupNative {
    param([string]$Executable, [string[]]$ArgumentList, [string]$Action, [int[]]$AdditionalSuccessCodes = @())
    & $Executable @ArgumentList | Out-Host
    if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -notin $AdditionalSuccessCodes) {
        throw "$Action falhou (código $LASTEXITCODE)."
    }
}

function Show-SetupCommand {
    param([string]$Executable, [string[]]$ArgumentList)
    $tokens = foreach ($token in $ArgumentList) {
        if ($token -match '^[\w.-]+$') { $token }
        else { "'" + $token.Replace("'", "''") + "'" }
    }
    Write-Host ("Comando: & '" + $Executable.Replace("'", "''") + "' " + ($tokens -join ' '))
}

function Test-SetupRequirements {
    param([string]$VenvPython, [string]$Requirements)
    $ErrorActionPreference = 'SilentlyContinue'
    $packages = & $VenvPython -I -B -m pip --disable-pip-version-check list --format=json 2>$null
    if ($LASTEXITCODE -ne 0) { return $false }
    $versions = @{}
    foreach ($package in ($packages | ConvertFrom-Json)) {
        $versions[($package.name -replace '[-_.]+', '-')] = $package.version
    }
    foreach ($line in (Get-Content -LiteralPath $Requirements)) {
        $pin = $line.Trim()
        if (-not $pin -or $pin.StartsWith('#')) { continue }
        if ($pin -notmatch '^([\w.-]+)==(\S+)$' -or
            $versions[($Matches[1] -replace '[-_.]+', '-')] -ne $Matches[2]) {
            return $false
        }
    }
    return $true
}

function Invoke-SetupPackage {
    param([string]$Root, [string]$Jdk, [string]$Image)
    $previousJavaHome = $env:JAVA_HOME
    $staging = Join-Path (Split-Path -Parent $Image) ('.setup-' + [guid]::NewGuid().ToString('N'))
    try {
        $env:JAVA_HOME = $Jdk
        & (Join-Path $Root 'frontend/package-windows.ps1') -Destination $staging | Out-Host
        [IO.Directory]::Move((Join-Path $staging 'TaticAnalytics'), $Image)
        Remove-Item -LiteralPath $staging
    } finally {
        $env:JAVA_HOME = $previousJavaHome
    }
}

function Invoke-WindowsSetup {
    param([string]$Root, [switch]$Check, [switch]$Pipeline, [switch]$Models)
    $ErrorActionPreference = 'Stop'
    if ($env:OS -ne 'Windows_NT' -or
        ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64' -and $env:PROCESSOR_ARCHITEW6432 -ne 'AMD64')) {
        throw 'Execute este script no Windows x64.'
    }

    $ready = $true
    $jdk = Get-SetupJdk
    if ($jdk) {
        Write-Host 'JDK 17 x64 com jpackage: disponível.'
    } else {
        $ready = $false
        Write-Host 'Falta um JDK 17 x64 com jpackage. Se já estiver instalado, aponte JAVA_HOME para ele.'
        Write-Host 'Instalação manual: https://learn.microsoft.com/java/openjdk/install'
        $winget = Find-SetupApplication 'winget.exe'
        if ($winget) {
            $install = @('install', '--id', 'Microsoft.OpenJDK.17', '--exact', '--source', 'winget', '--architecture', 'x64', '--no-upgrade')
            Write-Host "Comando disponível: winget $($install -join ' ')"
            if (-not $Check -and (Confirm-SetupAction 'Instalar o JDK 17 x64 via winget?')) {
                # O WinGet e o instalador têm códigos próprios para pacote já instalado.
                Invoke-SetupNative $winget $install 'A instalação do JDK' -AdditionalSuccessCodes @(0x8A150061, 0x8A15010D)
                Write-Host 'O JDK foi instalado ou já estava presente. Abra outro PowerShell e execute o setup novamente.'
                return
            }
        }
    }

    if (Find-SetupApplication 'mvn.cmd') {
        Write-Host 'Maven: disponível no PATH.'
    } else {
        $ready = $false
        Write-Host 'Falta o Maven. Baixe a distribuição binária oficial, confira a integridade e adicione a pasta bin ao PATH.'
        Write-Host 'Instruções: https://maven.apache.org/install.html'
    }

    $image = Join-Path $Root 'frontend/target/windows-app/TaticAnalytics'
    $exe = Join-Path $image 'TaticAnalytics.exe'
    $packaged = (Test-Path -LiteralPath $exe -PathType Leaf) -and
        (Test-Path -LiteralPath (Join-Path $image 'app/server/TaticAnalyticsServer.jar') -PathType Leaf)
    if ($packaged) {
        Write-Host "Imagem existente: $exe"
    } elseif (Test-Path -LiteralPath $image) {
        $ready = $false
        Write-Host "Imagem incompleta em $image. Mova a pasta e execute novamente."
    } else {
        Write-Host 'Imagem do aplicativo: ainda precisa ser gerada.'
    }
    $canPackage = $ready -and -not $packaged

    if ($Pipeline -or $Models) {
        $cv = Join-Path $Root 'cv_pipeline'
        $venv = Join-Path $cv '.venv'
        $venvPython = Join-Path $venv 'Scripts/python.exe'
        $requirements = Join-Path $cv 'requirements.txt'
        $venvExists = Test-Path -LiteralPath $venv
        $venvValid = (Test-Path -LiteralPath $venvPython -PathType Leaf) -and
            (Test-SetupPython $venvPython)
        if ($venvValid) {
            $python = $venvPython
        } else {
            $python = Get-SetupPython
        }

        if ($Models) {
            Write-Warning 'O peso yolo26n.pt é AGPL-3.0. Outros pesos do pipeline podem ter licença não confirmada. Consulte cv_pipeline/docs/inputs.md.'
        }
        if (-not $python) {
            $ready = $false
            Write-Host 'Falta o Python 3.12 x64. Instale pela distribuição oficial, habilite o launcher py ou adicione o Python ao PATH e abra outro PowerShell.'
            Write-Host 'Download: https://www.python.org/downloads/windows/'
        } else {
            Write-Host 'Python 3.12 x64: disponível.'
        }

        if ($Pipeline) {
            if ($venvValid -and (Test-SetupRequirements $venvPython $requirements)) {
                Write-Host 'Ambiente do pipeline: dependências já disponíveis.'
            } elseif ($venvExists -and -not $venvValid) {
                $ready = $false
                Write-Host 'O ambiente cv_pipeline/.venv está incompleto ou usa outro Python. Mova a pasta e execute novamente.'
            } else {
                Write-Host 'Ambiente do pipeline: faltam dependências de cv_pipeline/requirements.txt.'
                if ($python -and -not $Check) {
                    $venvArgs = @('-I', '-m', 'venv', $venv)
                    $pipArgs = @('-I', '-m', 'pip', 'install', '-r', $requirements)
                    if (-not $venvValid) {
                        Show-SetupCommand $python $venvArgs
                    }
                    Show-SetupCommand $venvPython $pipArgs
                    if (Confirm-SetupAction 'Preparar cv_pipeline/.venv e instalar as dependências do pipeline?') {
                        if (-not $venvValid) {
                            Invoke-SetupNative $python $venvArgs 'A criação do ambiente Python'
                        }
                        Invoke-SetupNative $venvPython $pipArgs 'A instalação das dependências Python'
                    } else {
                        $ready = $false
                    }
                }
            }
        }

        if ($Models -and $python) {
            $fetchArgs = @('-B', (Join-Path $cv 'scripts/fetch_models.py'))
            if ($Check) {
                Write-Host 'Pesos em modo de checagem (SHA-256, sem download):'
                try {
                    Invoke-SetupNative $python ($fetchArgs + '--verify-only') 'A verificação do peso'
                } catch {
                    Write-Host 'Peso ausente, inválido ou inacessível. Confira a mensagem do verificador e execute com -Models para baixar se necessário.'
                }
            } else {
                Show-SetupCommand $python $fetchArgs
                if (Confirm-SetupAction 'Verificar o peso e baixar se necessário?') {
                    Invoke-SetupNative $python $fetchArgs 'A obtenção do peso'
                } else {
                    $ready = $false
                }
            }
        }
    }

    if ($Check) {
        Write-Host 'Checagem concluída. Nenhuma instalação, download ou compilação foi executada.'
        return
    }
    if ($canPackage -and (Confirm-SetupAction 'Gerar o aplicativo? O Maven poderá baixar dependências de build.')) {
        Invoke-SetupPackage $Root $jdk $image
        Write-Host "Aplicativo gerado: $exe"
    } elseif ($canPackage) {
        $ready = $false
    }
    if (-not $ready) {
        throw 'Setup pendente. Resolva os itens indicados e execute novamente.'
    }
}

if ($MyInvocation.InvocationName -ne '.') {
    Invoke-WindowsSetup -Root $PSScriptRoot -Check:$Check -Pipeline:$Pipeline -Models:$Models
}
