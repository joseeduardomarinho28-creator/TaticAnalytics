# Empacotar o frontend JavaFX no Windows

## Gerar a imagem

Na máquina de build, use Windows x64, JDK 17 x64 com `jpackage` e Maven no `PATH`. O script usa `JAVA_HOME` quando definido e, na ausência dele, localiza o JDK pelo `jpackage.exe` no `PATH`. O Maven resolve as dependências do frontend e executa seus testes. O `jpackage` gera uma pasta executável com o runtime Java e os módulos JavaFX para Windows.

Execute este comando no PowerShell a partir da raiz do repositório.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\frontend\package-windows.ps1
```

A imagem fica em `frontend\target\windows-app\TaticAnalytics`. Para gerar outra imagem, mova a pasta anterior ou informe um novo diretório de saída com `-Destination`, por exemplo `-Destination "$env:TEMP\ta105-imagem"`. O script preserva uma imagem existente. `mvn clean` no frontend remove a saída padrão junto dos demais arquivos em `target`.

## Iniciar o backend separadamente

No host do backend, use um terminal com JDK 17 e Maven e execute este comando na raiz do repositório.

```powershell
mvn -f java_core/pom.xml spring-boot:run
```

O endereço padrão do frontend é `http://localhost:8080`. Para usar outro endereço, defina `TATICANALYTICS_API_BASE_URL` no ambiente que vai iniciar o executável. Informe a URL base, sem o sufixo `/api/v1/analytics`.

## Abrir em um computador Windows x64

Copie a pasta `TaticAnalytics` inteira para o computador de destino e abra `TaticAnalytics.exe`. O computador precisa acessar o backend para consultar as métricas. O launcher usa o Java incluído na pasta `runtime`, e a execução dispensa instalação de Java ou Maven.

Se o backend estiver em outro endereço, ajuste a variável e abra a imagem pelo mesmo PowerShell.

```powershell
$env:TATICANALYTICS_API_BASE_URL = 'http://servidor:8080'
& '.\TaticAnalytics\TaticAnalytics.exe'
```

Na Home, clique em **Consultar entidades** e verifique se aparece a contagem retornada pelo backend.
