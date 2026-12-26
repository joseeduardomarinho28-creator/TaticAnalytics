# Piloto de calibração e radar • acompanhamento da TA-65

**Decisão atual** — a revisão do pipeline pode continuar. Manter os PRs
#399, #401 e #403 em Draft até a migração para Tauri e nova avaliação da equipe.
A correção pontual do #403 não libera a integração do radar JavaFX.

A calibração manual continua sendo o padrão. A câmera fixa é experimental,
para uma tomada contínua da câmera principal alta, em campo de 105 × 68 m.
Consulte o [guia da câmera fixa](camera-fixa.md).

## Revisão do pipeline

| Tarefa e PR | Entrega | Próxima verificação |
| --- | --- | --- |
| TA-231 · #386 | Divergência entre duas calibrações | Separar a concordância entre métodos da precisão medida com cliques independentes. |
| TA-232 · #389 | Interrupção por corte e aviso no terminal | Conferir a retomada de caches antigos, o aviso e o intervalo sem matrizes no vídeo emendado. |
| TA-233 · #391 | Orientação da câmera | Revisar após #389 e testar inversões. |
| TA-234 · #393 | Nova amostragem na inicialização | Revisar após #391 e testar trechos com poucas linhas. |
| TA-235 · #396 | Estabilidade por trecho | Revisar após #393 e conferir as lacunas. |
| TA-236 · #398 | Comparação de execuções | Repetir com detectores reais e cliques independentes. |
| TA-240 · #405 | Documentação do piloto | Registrar o aceite e as decisões pendentes quando a equipe as confirmar. |

A sequência de câmera é #389 → #391 → #393 → #396. Os demais PRs da
tabela apontam para main. Os PRs encadeados podem ser revisados em paralelo,
mas o workflow do repositório só executa automaticamente contra main.
Revise cada mudança contra a base imediata. Depois de integrar cada base,
confira a base do próximo PR e rode o CI contra main. A revisão do pipeline
independe da sequência de PRs de JavaFX.

### Correções solicitadas

- [x] **#389** — emitir um aviso em stderr com o primeiro e o último quadro
  afetados. A calibração é interrompida no corte. O aviso recomenda separar
  as tomadas. Na retomada ou ao fornecer um relatório, conferir se o corte
  está registrado e se todo o trecho final está sem matriz. Lacunas comuns
  não devem gerar esse aviso.
- [x] **#403** — verificar o tamanho do arquivo aberto antes de interpretar o
  JSON. Reutilizar o limite inclusivo de 640 MiB da importação. Acima dele,
  recusar com a mensagem traduzida de arquivo muito grande. Isso não garante
  memória suficiente para materializar todo arquivo abaixo do limite.

Na revisão pontual, passaram 30 testes da câmera fixa e 26 do pipeline.
O relatório do ensaio de 600 quadros produziu o aviso para o intervalo
301–600. No frontend, 249 testes passaram e quatro foram ignorados. O teste
do radar confirma que o tamanho exato permite chegar ao parser e que um
byte acima do limite impede a leitura do JSON.

### Integridade dos resultados e retomada

- **#386** — a auditoria decodifica o vídeo para conferir a contagem, compara
  a resolução com as lentes e verifica a identidade do vídeo em cada relatório.
  Dois arquivos truncados da mesma forma são recusados. Um quadro presente
  com matriz nula continua sendo uma lacuna válida. Uma projeção indefinida
  na grade interrompe a comparação para evitar um falso ponto no canto do campo.
- **#389 a #396** — o cache automático de câmera fixa registra
  `fixed_camera.cache_version` e `suspected_cut_frame`. Na retomada, a falta
  da versão atual ou do campo de corte força novo cálculo. Ao mudar o algoritmo
  ou os diagnósticos obrigatórios, atualize `FIXED_CAMERA_CACHE_VERSION`.
  Se a nova lente, as matrizes ou a proveniência divergirem dos lotes salvos,
  use uma pasta `--work-dir` nova. Não apague o trabalho anterior. O controle
  de versão do cache não altera as calibrações manuais nem migra relatórios
  fornecidos explicitamente com `--calibration`. Refaça relatórios antigos
  se precisar aplicar as novas proteções.
- **#393** — o teste sintético fornece 23 quadros, sem linhas nas 12 amostras
  iniciais. O estimador deve recuperar a posição com erro inferior a 0,6 m
  e o coeficiente de lente com tolerância de 0,004 nas amostras adicionais.
- **#398** — o comparador Python interpreta cada tracking uma vez e conserva
  posições apenas da referência e do candidato em análise. A verificação de
  hash e o cálculo opcional de posse pelo Java fazem leituras próprias.
  O script ainda carrega um JSON completo por vez. Para comparar, execute
  ambas as variantes sem `--skip-repeated-frames`. A proteção da TA-246
  recusa execuções com mapa de quadros renumerados. Preserve os mapas.

### Pendências para o aceite experimental

- [ ] Comparar execuções independentes com os mesmos detectores reais,
  máscaras, vídeo, configurações e regras de exportação.
- [ ] Medir o erro com cliques independentes e verificar a cobertura por trecho.
- [ ] Verificar visualmente os casos de corte, iluminação, panorâmica rápida
  e mudança de estádio. Manter a exigência de revisão antes da publicação.
- [ ] Após cada mudança de base, verificar os checks do CI antes do merge.

## O que aguarda o Tauri

A migração da interface mantém o Python no processamento e o Java Core
nas análises. Hoje o pipeline roda antes da importação. O app Tauri reúne
React, Rust e o Java Core local. O aceite comparativo [TA-229](https://linear.app/taticanalytics/issue/TA-229)
e a decisão da [TA-169](https://linear.app/taticanalytics/issue/TA-169) orientam a troca do aplicativo padrão.

- [ ] **TA-237 · #399** — preservar as regras e os testes da sessão. Após
  a migração, decidir onde ficarão os estados, a prévia e a confirmação.
- [ ] **TA-238 · #401** — aguardar também a decisão da
  [TA-137](https://linear.app/taticanalytics/issue/TA-137) sobre execução local
  ou externa. Medir tempo e uso de recursos antes de escolher. AWS é uma
  possibilidade em avaliação. Não há provedor definido. Definir progresso,
  cancelamento, retomada e tratamento de falhas antes de conectar o editor.
- [ ] **TA-239 · #403** — após a migração, avaliar com a equipe se o radar
  entra no Tauri. Se aprovado, investigar o compartilhamento das posições
  dos anéis em [ring-data.ts](../../../desktop-pilot/src/ring-data.ts) e
  [ring-overlay.tsx](../../../desktop-pilot/src/ring-overlay.tsx). O núcleo
  Rust limita cada consulta a 300 quadros. Validar sincronização e lacunas.

A ordem #399 → #401 → #403 descreve somente a dependência entre as branches
experimentais. A retomada exige uma nova decisão da equipe.

## Verificações independentes

A partir de cv_pipeline, use as mesmas entradas de vídeo, detecção,
máscara, configuração de tracking e regras de exportação em ambas as execuções.

```sh
python scripts/audit_camera_pair.py video.mp4 referencia.json candidata.json > diferencas.json
python scripts/compare_calibrations.py manual automatica --no-possession --json comparacao.json
python src/validate_calibration.py evaluate --camera-calibration candidata.json --validation validacao --video video.mp4 --json-output avaliacao.json
```

Cada diretório de execução contém tracking.json e work/camera_motion/camera_calibration.json.
A referência é o primeiro argumento. O comparador mede distância da bola e
distância simétrica ao jogador mais próximo entre formações. Ele não pressupõe
identidade entre IDs de execuções diferentes. A grade de pixels mede a divergência
entre métodos, restringindo a amostra ao gramado da referência.

Reserve cliques independentes antes de ajustar parâmetros. Por quadro anotado,
exija mediana de erro de até 1 m e pior clique de até 2 m. Apresente também cobertura,
quadros ausentes e intervalos sem medida. Uma lacuna nunca conta como erro zero.
Não use os cliques do editor como validação da mesma matriz.

## Limites

- A detecção de cortes usa diferença de cor e coerência de movimento em imagem
  reduzida. Pode confundir iluminação ou movimento brusco com um corte e perder
  mudanças sutis. A primeira suspeita encerra a tomada. Divida o vídeo para
  processar as demais câmeras. Não há recuperação automática entre câmeras.
- Uma segunda tentativa usa até 23 amostras se as 12 originais forem insuficientes.
  Ela não resolve a falta permanente de linhas. Uma orientação válida não garante
  que a posição do tripé esteja correta em outro estádio.
- O diagnóstico de estabilidade mede passos dentro de trechos aceitos. A mesma
  informação de movimento auxilia a estimação. Não equivale a validação externa.
- Não há suavização nova, interpolação de lacunas ou reaproveitamento automático
  da última matriz.

## Revalidação antes da revisão

Base `b85fad2`, Python 3.12 e dependências do CI. A integração de teste combinou
#386, #389, #391, #393, #396 e #398 sem as branches de JavaFX.
A suíte integrada teve 974 aprovações e três testes específicos do Windows
ignorados, sem falhas. O Ruff aprovou a análise e a formatação de 123 arquivos.

| Verificação | Resultado |
| --- | --- |
| Dois relatórios igualmente truncados ou com resolução divergente | Recusados. Um quadro sem matriz é aceito como lacuna. |
| Cache antigo simulado com 600 matrizes sobre o vídeo emendado | Recalculado. Corte no quadro 301 e 300 quadros calibrados. A identidade dos lotes antigos foi recusada. |
| Segunda retomada no mesmo diretório de ensaio | Cache atualizado reutilizado e aviso do corte preservado. |
| Comparação da Noruega com a variante linhas | 1.767 quadros comparados. Mediana das divergências por quadro de 0,0956 m. |
| Duas cópias da mesma execução da Noruega | Diferença mediana zero em 1.115 pares da bola e 1.765 pares de formações. |

A comparação entre cópias testa o comparador. A avaliação entre execuções
independentes continua na lista de pendências.

## Registro do ensaio local anterior às correções

Integração local sobre `4f0656d`, com os nove PRs acima e sem alterar a main.
Os vídeos privados, pesos e relatórios não são versionados.

| Ensaio | Resultado |
| --- | --- |
| Noruega × França em CPU, ROI 0,60,1920,1140 | 1.767/1.767 matrizes idênticas às da execução anterior às mudanças |
| Continuidade nesse clipe | 1.766 passos, p95 0,016 m, máximo 0,0692 m, nenhum acima de 0,20 m |
| Divergência contra a variante linhas do experimento TA-65 | Mediana das medianas por quadro 0,0956 m, p95 das medianas 0,1529 m |
| Triagem dos três vídeos originais do pacote, imagem inteira | Nenhuma suspeita de corte |
| MJPG a 29 FPS, primeiros 300 quadros da Noruega seguidos dos primeiros 300 da Argentina | Corte no quadro 301, 300 calibrados antes e nenhum depois |
| Pipeline com vídeo renderizado, detecções controladas e cliques simulados | Diferença mediana da bola e das formações inferior a 0,1 m |
| Python e Ruff | 720 testes, 3 ignorados, sem falhas. Verificação e formatação passaram |
| Frontend em JDK 21 | 251 testes, 4 ignorados, sem falhas. Abertura do radar com o exemplo e do editor com o vídeo da Noruega verificada |

O servidor da aplicação estava desligado no teste de abertura. A consulta de
jogadores da tela inicial falhou, mas as duas ferramentas locais abriram.
A ponte Python gerou uma cópia de 1.767 quadros com cliques simulados sobre
a projeção do primeiro quadro e preservou a marca de câmera fixa.

Continuam pendentes a revisão visual por uma pessoa, a avaliação com marcações
independentes, a comparação de execuções completas com os detectores reais
e a verificação em outros estádios. Os números desta seção não aprovam
automaticamente nenhum desses critérios.


## Apêndice histórico • reprodução do protótipo JavaFX

Somente para consulta nas branches experimentais. Estes passos descrevem
o protótipo anterior à migração. O fluxo Python local do editor não define
a arquitetura da TA-137.

Use o ambiente Python do pipeline e JDK 21 com Maven. Exemplo em macOS/Linux,
a partir da raiz do repositório, com o ambiente Python já ativado.

```sh
export TATIC_PYTHON="$(command -v python)"
export TATIC_CV="$PWD/cv_pipeline"
cd frontend
mvn javafx:run
```

Em PowerShell use `$env:TATIC_PYTHON = (Get-Command python).Source` e
`$env:TATIC_CV = (Resolve-Path .\cv_pipeline).Path` antes de entrar em frontend.
Aponte para uma instalação de confiança. A ponte chama o Python local e não
instala o pipeline no pacote Windows.

1. Escolha **Calibrar câmera** e o vídeo original. Escolha **Sim** para abrir um
   relatório v1 do mesmo vídeo. Escolha **Não** para executar a câmera fixa
   sobre a imagem inteira. Para recortar faixas ou mascarar o placar, gere
   primeiro um relatório pela CLI com a ROI adequada.
2. O editor abre a primeira lacuna ou o quadro 1. Para mudar, digite um índice
   a partir de 1 e use **Abrir quadro**. Mudar de quadro descarta cliques
   ainda não confirmados. Em caso de falha geométrica de inicialização, a sessão
   começa sem matrizes e assume lente sem distorção. Não use essa aproximação
   para medir um vídeo com distorção visível.
3. Selecione um marco pelo nome e pelas coordenadas em metros, com origem no
   canto superior esquerdo. Clique no ponto correspondente da imagem. Repita
   com pelo menos quatro marcos distribuídos, de preferência seis ou mais.
   Selecionar o mesmo nome substitui o clique. **Limpar** remove os cliques.
4. Use **Ver linhas**. Confira as linhas amarelas também longe dos cliques.
   Se coincidirem, confirme e salve com nome novo. A cópia preserva a lente,
   o hash do vídeo, os outros quadros e a exigência de revisão da câmera fixa.
   Só muda a matriz desse quadro. Cada confirmação passa a ser a base da próxima.
5. Reprocesse o vídeo com `--calibration camera_assisted.json`, configuração
   padrão e diretório de trabalho novo. Gere e assista ao vídeo de verificação.
   A confirmação de um quadro no editor não autoriza publicar o vídeo inteiro.
   Siga o fluxo de revisão de [fixed_camera](camera-fixa.md).
6. Em **Radar 2D**, abra o tracking.json reprocessado. Verifique o tempo pelo
   índice dos quadros e pelo FPS. O radar usa apenas o tracking. Em v2, uma
   calibração nula oculta as entidades. Em v1 a origem é desconhecida e um
   quadro vazio não permite distinguir falha da câmera de falta de detecções.
