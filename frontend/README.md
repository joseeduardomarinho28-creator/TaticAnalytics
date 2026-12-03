# Frontend TaticAnalytics

Aplicação desktop JavaFX 21. A janela inicial funciona de forma independente do backend.

## Pré-requisitos

- JDK 17, versão recomendada e usada como base de compilação do projeto. Aponte `JAVA_HOME` para a instalação do JDK e confirme com `mvn -version` que o Maven está usando Java 17.
- Apache Maven 3.9 disponível no `PATH`.
- Sessão gráfica para abrir a janela e acesso ao Maven Central no primeiro build.

O Maven baixa o JavaFX e as bibliotecas nativas da plataforma. O Scene Builder é opcional e serve para editar telas FXML.

## Executar

Na raiz do repositório, execute o comando abaixo para abrir a janela **TaticAnalytics**.

```sh
cd frontend
mvn clean javafx:run
```

Feche a janela para encerrar a execução.

Na IDE, importe `frontend/pom.xml` como projeto Maven. Configure o executor Maven da IDE para usar o JDK 17 e execute `clean javafx:run` em uma configuração Maven do módulo `frontend`. O goal `javafx:run` configura os módulos JavaFX no lançamento. O botão **Run** padrão da classe principal exige essa configuração de JavaFX para iniciar a aplicação.

## Gerar o JAR

Em `frontend`, execute `mvn package` para gerar `target/frontend-1.0-SNAPSHOT.jar`. Esse JAR fino contém as classes do projeto e é gerado sem as dependências JavaFX, os componentes nativos e a entrada `Main-Class` no manifesto. A execução direta com `java -jar` requer o empacotamento executável previsto na TA-105.
