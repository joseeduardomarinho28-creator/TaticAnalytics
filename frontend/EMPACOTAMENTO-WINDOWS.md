<a name="empacotar-o-frontend-javafx-no-windows"></a>

# Package the JavaFX frontend for Windows

<a name="imagem-do-aplicativo-para-windows"></a>

## Windows app image

From the repository root, run `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup-windows.ps1` to check the prerequisites and generate the image. Use `-Check` to just check. Setup reuses the existing image. To repackage after code changes, move the image or use the direct packaging command with another destination as below.

`-ExecutionPolicy Bypass` is only valid for the PowerShell process initiated by the command. With `-Models`, setup uses `%USERPROFILE%\.taticanalytics\models` by default. Set `TATIC_MODELS_DIR` to use another folder outside the repository.

The installation via WinGet and the full flow, including PATH in a new PowerShell, the creation of `.venv`, the first weight download and the opening of the executable, have not yet been validated on a clean Windows.

The distribution uses a **`app-image` for Windows x64** with JavaFX frontend and `java_core` server.

- **Why `app-image`:** the generated folder incorporates Java 17 x64 runtime and the required JavaFX 21 modules, avoiding installing JDK, Maven or configuring `--module-path` on the presentation machine.
- **Distribution:** just copy the entire `TaticAnalytics` folder. The app image requires no WiX installation, administrator privileges, or binaries checked into Git.

<a name="gerar-a-imagem"></a>

## Build the app image

On the build machine, use Windows x64, JDK 17 x64 with `jpackage` and Maven in `PATH`. The script uses `JAVA_HOME` when set and, in the absence of it, locates JDK by `jpackage.exe` in `PATH`. Maven compiles, tests and packages the frontend and server in isolated staging directories (`clean package`). `jpackage` includes Java runtime, JavaFX modules for Windows, locale data for English and English and JAR executable `app\server\TaticAnalyticsServer.jar`.

Run this command in PowerShell from the repository root.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\frontend\package-windows.ps1
```

The image is in `frontend\target\windows-app\TaticAnalytics`. To generate another image, move the previous folder or specify a new output directory with `-Destination`, for example `-Destination "$env:TEMP\ta105-imagem"` (paths with spaces are supported). The script preserves an existing image in the default destination even when generating new images in another `-Destination`. When calling the script via `powershell.exe -File`, avoid finishing a path between quotes with backslash (`\`) because of the Windows argument escape rule; in direct calls in PowerShell (`.\frontend\package-windows.ps1 -Destination ...`), trailing backslashes are automatically normalized.

`mvn clean` on the frontend (without packing profile) completely removes `frontend\target`, including the default `target\windows-app` output. Keep generated binaries out of version control and avoid publishing them (`frontend/target/` is ignored by Git).

The script passes `--icon` to `jpackage` to incorporate the 3×3 logo from the app to `TaticAnalytics.exe`. The `src/main/resources/images/taticanalytics.ico` file brings together the versions of 16, 32, 48 and 256 pixels from the logo.

<a name="iniciar-o-backend-separadamente-para-desenvolvimento"></a>

## Start the backend separately for development

In the backend host, use a terminal with JDK 17 and Maven and run this command at the root of the repository to restrict API to the local loopback (`127.0.0.1`):

```powershell
mvn -f java_core/pom.xml spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1"
```

The frontend opened via `mvn javafx:run` uses `http://localhost:8080` by default and depends on a server started separately. See [API CORS policy](../java_core/README.md#local-use-and-cors-policy) before configuring network access.

<a name="abrir-em-um-computador-windows-x64"></a>

## Open on a Windows x64 computer

Copy the entire `TaticAnalytics` folder to the target computer (including paths with spaces) and open `TaticAnalytics.exe`. The app prepares the server in the background and opens the Home when API is available in `http://127.0.0.1:8080`. The app and server use Java included in `runtime`. Execution does not install Java or Maven.

If there is already a supported server on this port, the app reuses the process and leaves it running when closing. In case of a port occupied by another service or failure at the beginning, the window shows the cause and allows you to click **Tentar novamente**. The records of the server started by the app are in `%LOCALAPPDATA%\TaticAnalytics\logs` or, if this variable is missing, in `%USERPROFILE%\.taticanalytics\logs`.

In server autostart mode, the image opens a window per Windows user. If you open the executable again, the app warns you that a window already exists and closes the new instance.

The server created by the app closes when the interface process closes, including if it is terminated by force. The server detects the closing of a channel kept open by the interface process. This mechanism depends on the server's JVM being able to execute the monitor and Windows closing the channel. A locked app that is still running keeps the server active. The native `jpackage` launcher can also appear as `TaticAnalytics.exe`. Closing only that launcher leaves the interface and its server active while the process of the window is running. Ongoing queries and uploads are interrupted when closing. Temporary server files, including incomplete uploads, are left in `server-tmp` next to `logs`. The app recreates that folder when starting the next embedded server after the previous process closes.

To use an external server, set `TATICANALYTICS_API_BASE_URL` before opening the image. The app uses this address and skips the autostart. Set the base URL without the `/api/v1/analytics` suffix.

```powershell
$env:TATICANALYTICS_API_BASE_URL = 'http://127.0.0.1:8080'
& '.\TaticAnalytics\TaticAnalytics.exe'
```

Na Home:

1. When opening, the `GET /api/v1/analytics/players` query window automatically in the background (showing `Carregando jogadores…`) and fills the **Player selector** player with the players returned by the backend (e.g. `Jogador 7 (Time 1)`).
2. Select a player and click **Analisar jogador** to open the **Player Analysis** screen.
3. Use **Back** to return to the home screen and reload the list.
4. If the backend is inaccessible, the Home displays the translated error message and the **Tentar novamente** button; if the match has no players, it displays `Nenhum jogador encontrado nesta partida.`.

<a name="runtime-incorporado-locale-e-cache-do-javafx"></a>

## Bundled runtime, locale, and JavaFX cache

- **Runtime included:** in addition to JavaFX and modules for HTTP, SQL, HTTPS and locale, the image includes the management modules, JNDI and instrumentation used by the server. The `runtime\bin\java.exe` executable starts the server's JAR and redirects the output to the log file.
- **Locale `pt-BR`:** the `jlink` uses `--include-locales=pt,en` to preserve numerical formatting in Brazilian Portuguese (e.g., `1.234,5` instead of `1,234.5`) keeping runtime lean.
- **Extraction of DLLs and JavaFX cache:** as packaging consumes OpenJFX platform JARs via Maven Central (without requiring external download of `jmods`), JavaFX native DLLs are embedded in the `runtime` and are extracted in the first run to `%USERPROFILE%\.openjfx\cache\<versão>\amd64`. When this folder does not allow writing, JavaFX uses `%TEMP%\.openjfx_<usuario>`.
- **Impact on tests and restricted environments:** on development machines, a pre-existing cache in `%USERPROFILE%\.openjfx\cache` can mask extraction problems. On computers with corporate policies that block the execution of DLLs on the user profile or `%TEMP%` (such as AppLocker or WDAC), opening of the application can be prevented even with embedded runtime.

<a name="validação-em-máquina-windows-limpa-e-independente"></a>

## Clear and independent Windows machine validation

The image was locally validated on Windows with path containing spaces, `PATH` restricted to the system and `JAVA_HOME` missing. The test covered server start, HTTP query and normal and forced closure. Validation on an independent Windows x64 computer remains pending.

1. On a computer or VM Windows 10/11 x64 independent, confirm that there is no JDK or Maven available (`where.exe java` and `where.exe mvn` should not return executables and `$env:JAVA_HOME` should be empty) and that `%USERPROFILE%\.openjfx` does not exist previously.
2. Copy the generated `TaticAnalytics` folder to a path with spaces (e.g. `C:\Teste TaticAnalytics\TaticAnalytics`).
3. Leave the 8080 port free and `TATICANALYTICS_API_BASE_URL` missing to exercise the automatic start.
4. Open `TaticAnalytics.exe` and confirm:
   - automatic loading of the player list in the Home;
   - selection of a player, navigation by **Analisar jogador** and return by **Back**;
   - no dependence on external JDK/Maven (modules loaded by the `TaticAnalytics` process come from `TaticAnalytics\runtime`, Windows system and native cache extracted in `%USERPROFILE%\.openjfx\cache` or `%TEMP%`).
5. See `http://127.0.0.1:8080/api/v1/analytics/players` and confirm with `netstat -ano` that the server listens to `127.0.0.1:8080`. Close the window and confirm that the port is free. Open again and repeat the verification after finishing only the `TaticAnalytics.exe` process that has the window in the Task Manager.
6. **Restoration after test:** remove the copied `TaticAnalytics` folder and the logs and cache created for the test.
