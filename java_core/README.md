# Java Core

O módulo roda com JDK 17 e Maven. Na pasta `java_core`, execute os testes e inicie a API em loopback.

```powershell
mvn test
mvn spring-boot:run "-Dspring-boot.run.arguments=--server.address=127.0.0.1 --server.port=18081"
```

Para executar apenas a integração HTTP, use `mvn "-Dtest=MatchUploadIntegrationTest" test`. O teste sobe o servidor em uma porta livre de loopback e cobre as consultas, os limites de multipart e os uploads concorrentes. Encerre a API iniciada manualmente com Ctrl+C.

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
| `400 Bad Request` | O arquivo contém JSON inválido ou falha na validação do parser, ou falta o campo multipart `file`. |
| `404 Not Found` | O `matchId` é vazio, desconhecido ou corresponde a uma partida já removida. |
| `413 Payload Too Large` | O arquivo ou a requisição excede o limite configurado. |
| `415 Unsupported Media Type` | O tipo de conteúdo do envio difere de `multipart/form-data`. |

O limite padrão é de 20 MiB por arquivo e 21 MiB por requisição multipart. As propriedades `spring.servlet.multipart.max-file-size` e `spring.servlet.multipart.max-request-size` permitem ajustar esses limites. A API mantém as quatro partidas enviadas mais recentemente por instância, além da amostra. Ao atingir a capacidade, o próximo upload válido remove a partida registrada há mais tempo. Um upload rejeitado preserva as partidas já registradas. Os IDs de uploads duram até a remoção da partida ou a reinicialização da instância.
