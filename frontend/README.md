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

Na tela inicial, clique em **Testar ação** para mudar o texto de `Aguardando o clique.` para `Botão acionado pelo controller.`. Feche a janela para encerrar a execução.

Na IDE, importe `frontend/pom.xml` como projeto Maven. Configure o executor Maven da IDE para usar o JDK 17 e execute `clean javafx:run` em uma configuração Maven do módulo `frontend`. O goal `javafx:run` configura os módulos JavaFX no lançamento. O botão **Run** padrão da classe principal exige essa configuração de JavaFX para iniciar a aplicação.

## Estrutura

Os pacotes Java ficam em `src/main/java/com/taticanalytics/frontend/`.

| Pacote | Responsabilidade |
| --- | --- |
| `app` | Entrada JavaFX e troca da raiz FXML da `Scene` pelo `SceneManager`. |
| `controller` | Tratamento dos eventos e atualização dos controles da tela. O `HomeController` recebe o `Label` injetado pelo FXML e responde ao botão. |
| `client` | Comunicação HTTP com a API REST, prevista na TA-90. |
| `model` | Tipos que representam os dados usados pelo frontend. |
| `component` | Controles JavaFX reutilizáveis pelas telas. |

Os pacotes `client`, `model` e `component` serão adicionados quando houver classes para essas responsabilidades. Os arquivos das telas ficam em `src/main/resources/fxml/` e são carregados do classpath.

Passe o caminho a partir da raiz do classpath, como `sceneManager.show("/fxml/home.fxml")`. A barra inicial é opcional. `sceneManager.show("fxml/home.fxml")` encontra o mesmo arquivo.

## Abrir o FXML no Scene Builder

1. Use o [Scene Builder 21.0.0 da Gluon](https://github.com/gluonhq/scenebuilder/releases/tag/21.0.0), a versão testada com o FXML do frontend.
2. Selecione **File → Open** e abra `frontend/src/main/resources/fxml/home.fxml`.
3. No painel **Document**, expanda **Controller** e confira a classe `com.taticanalytics.frontend.controller.HomeController`.
4. Selecione o `Label` e confira `statusLabel` no campo **fx:id** da seção **Code** do Inspector.
5. Selecione o botão **Testar ação** e confira o vínculo de **On Action** com `handleTestAction` na mesma seção. No FXML, esse vínculo aparece como `onAction="#handleTestAction"`.

Para verificar a mudança de texto do controller, execute o frontend pelo Maven e clique em **Testar ação**.

## Gerar o JAR

Em `frontend`, execute `mvn package` para gerar `target/frontend-1.0-SNAPSHOT.jar`. Esse JAR fino contém as classes e os recursos FXML do projeto e é gerado sem as dependências JavaFX, os componentes nativos e a entrada `Main-Class` no manifesto. A execução direta com `java -jar` requer o empacotamento executável previsto na TA-105.
