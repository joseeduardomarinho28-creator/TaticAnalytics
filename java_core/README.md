# Java Core

O módulo roda com JDK 17 e Maven. Na pasta `java_core`, execute os testes e inicie a API em loopback.

```powershell
mvn test
mvn spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081"
```

Para executar apenas a integração HTTP, use `mvn "-Dtest=MatchUploadIntegrationTest" test`. O teste sobe o servidor em uma porta livre de loopback e cobre as consultas, os limites de multipart e os uploads concorrentes. Encerre a API iniciada manualmente com Ctrl+C.

### Uso local em loopback vs. exposição da API

O comando acima fixa `--server.address=127.0.0.1` para restringir a API ao loopback local. Sem esse argumento, o Spring Boot escuta em todas as interfaces de rede (`0.0.0.0`). Atualmente, `POST /api/v1/analytics/matches` não possui autenticação e o CORS em `WebConfig` ainda permite todas as origens (`*`, escopo reservado à TA-83): qualquer origem capaz de alcançar o servidor pode enviar quatro arquivos e expulsar as partidas mantidas em memória. Por isso, mantenha o bind em `127.0.0.1` no uso local e não exponha a API diretamente em redes compartilhadas ou públicas sem autenticação, proxy reverso e restrição de CORS.

## Enviar e selecionar uma partida

A TA-81 usa upload multipart para receber o JSON de rastreamento v1. O cliente pode trocar de partida sem reiniciar a API nem compartilhar um diretório com o produtor do arquivo. O Java Core reutiliza o `JsonFrameParser` e guarda os frames processados em memória para as consultas seguintes. Veja o [contrato de rastreamento v1](../docs/README.md#tracking-json-v1-contract).

Em outro terminal PowerShell, ainda na pasta `java_core`, envie um arquivo no campo `file`. O exemplo usa uma partida sintética de dois frames.

```powershell
$api = "http://127.0.0.1:18081/api/v1/analytics"
$upload = curl.exe --fail-with-body -sS -F "file=@src/test/resources/tracking_upload.json" "$api/matches"
$matchId = ($upload | ConvertFrom-Json).matchId

curl.exe "$api/players"
curl.exe "$api/players?matchId=$matchId"
curl.exe "$api/player/81/stats?matchId=$matchId"
curl.exe "$api/possession/players?matchId=$matchId&radius=1"
curl.exe "$api/possession/teams?matchId=$matchId"
curl.exe "$api/player/81/heatmap?matchId=$matchId&rows=1&cols=1"
```

`POST /api/v1/analytics/matches` responde `201 Created` com um objeto `{"matchId":"<UUID>"}`. As cinco consultas aceitam `matchId` como parâmetro opcional, junto com os parâmetros que já aceitavam. Ao omitir o parâmetro, a consulta usa a amostra incluída no módulo. Na partida sintética, o jogador 81 percorre 1,5 m e mantém a posse por 0,5 s.

| HTTP | Quando ocorre |
| --- | --- |
| `400 Bad Request` | O arquivo contém JSON inválido ou falha na validação do parser (com resposta amigável ao cliente e diagnóstico sanitizado registrado em `WARN` no servidor), ou falta o campo multipart `file`. |
| `404 Not Found` | O `matchId` é vazio, desconhecido ou corresponde a uma partida já removida. |
| `413 Payload Too Large` | O arquivo ou a requisição excede o limite configurado. |
| `415 Unsupported Media Type` | O tipo de conteúdo do envio difere de `multipart/form-data`. |
| `500 Internal Server Error` | Ocorre falha interna de I/O ao ler o upload ou outro erro inesperado no servidor (registrado em `ERROR`). |

O limite padrão é de 20 MiB por arquivo e 21 MiB por requisição multipart. As propriedades `spring.servlet.multipart.max-file-size` e `spring.servlet.multipart.max-request-size` permitem ajustar esses limites. A API mantém as quatro partidas enviadas mais recentemente por instância, além da amostra. Ao atingir a capacidade, o próximo upload válido remove a partida registrada há mais tempo. Um upload rejeitado preserva as partidas já registradas. Os IDs de uploads duram até a remoção da partida ou a reinicialização da instância.

**Decisão atual.** Manter o limite de quatro partidas enviadas por instância para limitar a quantidade de dados de tracking em memória. Revisar essa capacidade quando houver medições do consumo de memória com partidas reais ou necessidade de manter mais partidas disponíveis. Se os IDs precisarem sobreviver a reinícios, avaliar a persistência na mesma revisão.

### Limites de upload e clientes HTTP/1.1 (Java 17)

O servidor mantém os limites de multipart e o descarte limitado padrão do Tomcat (`max-swallow-size`) para não drenar corpos ilimitados após rejeitar um upload grande. Por isso, ao rejeitar um arquivo muito acima do limite em HTTP/1.1, o servidor pode encerrar a conexão logo após enviar `413 Payload Too Large`. Em testes locais em loopback, `curl.exe` e `http.client` (Python) leem `413` de forma consistente, mas o `java.net.http.HttpClient` do JDK 17 pode receber `IOException` (com ou sem `expectContinue(true)`) antes de ler o status `413`.

Clientes HTTP — especialmente clientes Java 17 — devem:

1. **Validar o tamanho do arquivo antes do envio**, rejeitando localmente arquivos acima do limite configurado (20 MiB por padrão) com mensagem clara ao usuário.
2. **Tratar `IOException` durante o upload** considerando que um encerramento antecipado da conexão pode representar rejeição por tamanho no servidor, evitando depender exclusivamente de receber o status `413` ou usar `expectContinue(true)` como contorno.
