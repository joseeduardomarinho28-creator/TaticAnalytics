# Câmera assistida e radar • validação da integração

Estas instruções cobrem a combinação dos PRs de acompanhamento da TA-65.
O método padrão continua manual. A câmera fixa é experimental e deve ser usada
em uma tomada contínua da câmera principal alta, em campo de 105 × 68 m.
Leia também o [guia da câmera fixa](camera-fixa.md).

## Ordem de revisão

| Entrega | PRs na ordem de dependência |
| --- | --- |
| Divergência entre duas calibrações | #386 |
| Corte, orientação, inicialização, estabilidade | #389 → #391 → #393 → #396 |
| Comparação de execuções | #398 |
| Sessão, editor e radar | #399 → #401 → #403 |

Revise cada mudança contra sua base imediata. Depois de integrar a base,
confira a base do próximo PR e rode o CI contra main. Teste o conjunto antes
de disponibilizar o editor. A branch do editor sozinha não contém as proteções
da outra sequência.

## Executar a partir do código-fonte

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

## Registro do ensaio local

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
