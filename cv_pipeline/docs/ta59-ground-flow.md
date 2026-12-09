# TA-59: propagação pelo gramado e aceite da gravação de 30 s

**Resultado: pendente.** A cobertura passou, mas a precisão métrica e a sanidade da trajetória ainda não permitem aprovar este clipe. Esta entrega complementa o validador já integrado; não substitui o resultado do clipe canônico `teste_partida.mp4`.

## Método e proteção contra aprovação indevida

- `ground_flow` é opt-in. `orb_keyframe` permanece como padrão. Não muda o contrato Java nem a emissão de entidades em quadros sem calibração.
- Rastreia cantos no gramado com Lucas–Kanade ida/volta (erro ≤ 0,5 px), máscaras do campo/HUD/jogadores e composição nos dois sentidos a partir de referências manuais. Retém somente duas imagens decodificadas.
- Separa aproximadamente 25% dos rastros em cada célula 4×4, antes do ajuste. Exige ≥30 inliers de ajuste, ≥10 rastros separados, ≥50% de inliers e área ≥5% do quadro. Aceita homografia, affine ou similarity nesta ordem somente se mediana independente ≤1 px e ≥75% dos rastros separados tiverem erro ≤2 px.
- A continuidade final é medida em metros nesses rastros separados, nunca na mesma homografia usada para ajustar o movimento. Mantém o limite de 0,2 m, discordância mediana de 2 m e máxima de 4 m entre âncoras; não atravessa uma aresta perdida.
- A exigência ORB de 100 inliers para fonte única não é transferida para a população diferente de rastros ópticos. A fonte única exige os ≥30 inliers acima, limite de 150 quadros e confirmação temporal independente.
- Preserva referências manuais e lacunas. Não suaviza velocidades brutas e não preenche quadros recusados. O diagnóstico ORB leave-one-keyframe-out é omitido e recusado explicitamente para `ground_flow`; ele não representa este algoritmo.

## Procedência e separação dos dados

Vídeo: 1920×1080, 900 quadros, 30 fps, 30 s. Modelo de campo 105×68 m; a largura de 68 m continua sendo uma hipótese para esta gravação. A estimativa radial foi inconclusiva: `k1=0` é hipótese, não evidência de distorção nula. Não foi usado gabarito externo.

As 11 referências anteriores foram preservadas. Cinco referências adicionais (231, 496, 519, 564, 587) foram marcadas na imagem original com zoom 4×; as interseções da área do quadro 587 foram refinadas a 6×. Foram escolhidas nas lacunas do conjunto de desenvolvimento, sem usar os quadros de aceite para ajuste.

Os seis quadros antigos (46, 226, 406, 586, 766, 856) foram usados no desenvolvimento e não sustentam o aceite cego. Os seis novos quadros (31, 211, 391, 571, 751, 841), com oito pontos cada, foram marcados e congelados antes de avaliar a versão final. Nenhum parâmetro, referência, pixel ou limiar foi retocado após observar esse resultado. Se houver novo ajuste, reservar outro conjunto cego antes de repetir o aceite.

Vídeos, imagens originais e cliques ficam fora do Git. Este relatório versiona somente métricas e hashes. O relatório JSON completo externo inclui as medidas individuais e o motivo de cada omissão.

## Cobertura e comparação

| Método | Referências | Quadros válidos / 900 | Cobertura |
|---|---:|---:|---:|
| orb_keyframe | 11 | 71 | 7.89% |
| ground_flow | 11 | 635 | 70.56% |
| ground_flow | 16 | 892 | 99.11% |
| orb_keyframe | 16 | 98 | 10.89% |

Comparar métodos com a mesma quantidade de referências; a passagem de 11 para 16 também inclui trabalho de anotação. A maior lacuna final tem 2 quadros (0,0667 s), abaixo de 0,5 s. Oito quadros permanecem sem calibração: 85–86, 178–179, 308–309 e 881–882. A meta de cobertura ≥95% foi atingida.

## Pontos independentes: aceite por quadro

| Quadro | Média (m) | Mediana (m) | Máximo (m) | Mediana ≤1 m e máximo ≤2 m |
|---:|---:|---:|---:|---|
| 31 | 1.1667 | 1.1667 | 1.7845 | PENDENTE |
| 211 | 0.5233 | 0.2586 | 2.1947 | PENDENTE |
| 391 | 0.3478 | 0.3039 | 0.7577 | PASS |
| 571 | 0.2354 | 0.2379 | 0.4448 | PASS |
| 751 | 0.2953 | 0.2478 | 0.8224 | PASS |
| 841 | 0.9929 | 1.0513 | 1.3663 | PENDENTE |

Três quadros passam e três falham. A estatística global não substitui as metas por quadro.

## Nove distâncias conhecidas

| Quadro | Par | Região | Oficial (m) | Medido (m) | Erro | ≤5% |
|---:|---|---|---:|---:|---:|---|
| 46 | center_circle_top / center_circle_bottom | far | 18.3000 | 18.6477 | 1.900% | PASS |
| 46 | right_penalty_top_inner / right_arc_top | far | 12.8500 | 13.3742 | 4.080% | PASS |
| 46 | center_circle_bottom / halfway_bottom | near | 24.8500 | 25.7460 | 3.606% | PASS |
| 406 | right_penalty_top_inner / right_arc_top | far | 12.8500 | 12.6010 | 1.937% | PASS |
| 406 | right_arc_top / right_arc_bottom | far | 14.6200 | 14.7940 | 1.190% | PASS |
| 406 | right_arc_bottom / right_penalty_bottom_inner | near | 12.8500 | 13.1238 | 2.130% | PASS |
| 856 | right_penalty_top_inner / right_arc_top | far | 12.8500 | 12.6748 | 1.363% | PASS |
| 856 | right_arc_top / right_arc_bottom | far | 14.6200 | 14.7200 | 0.684% | PASS |
| 856 | right_arc_bottom / right_penalty_bottom_inner | near | 12.8500 | 13.5688 | 5.594% | PENDENTE |

O par final junto à área direita (meia-lua inferior → quina inferior da grande área) excede 5%. Não foi descartado da tabela.

## Trajetória, orientação e revisão visual

A trajetória do goleiro amarelo é contínua em 31 quadros (46–76), todos calibrados. Foram mantidos os pixels brutos existentes: 30 passos, máximo **41,52 km/h** no passo 75→76; máximo em janela de 0,5 s **2,97 km/h**. A janela não apaga nem aprova o pico bruto. A continuidade independente do gramado no quadro 76 é **0,0561 m**.

A revisão dos pés a 8× mostra borrão e mudança do contato selecionado. Os pixels brutos permanecem no arquivo externo de anotações. Não foi possível separar com segurança erro de seleção dos pés e erro geométrico local. O pico fica **inconclusivo**, sem afirmar que o goleiro correu a 41,52 km/h. Uma trilha curta/lenta não precisa atingir 20 km/h para ser válida.

Orientação algébrica passou em 892/892 quadros calibrados. A inspeção das sobreposições em 31, 571 e 841 confirmou lados/eixos sem espelhamento e foi vinculada ao SHA do JSON final. Isso não aprova alinhamento métrico: os desvios medidos nos quadros 31 e 841 continuam registrados. Foram gerados `verification.mp4`, três sobreposições e `speed-spike-zoom.png` para revisão. A geração do vídeo não equivale a uma revisão humana contínua de todos os 900 quadros.

## Reproduzir

Dependências e comando de teste seguem o README. Exemplos a partir de `cv_pipeline`; configure os diretórios externos sem copiar o vídeo ou os cliques para o repositório.

```sh
TA59_DATA="$HOME/.taticanalytics/ta59"
TA59_INPUT="$HOME/.taticanalytics/ta109"
python src/camera_motion.py \
  --video "$TA59_INPUT/trecho_mvp.mp4" \
  --calibration "$TA59_DATA/delivery-reference16" \
  --validation "$TA59_INPUT/validation" \
  --config configs/camera.ground_flow.json \
  --roi 0,0,1920,1050 --ignore 1520,970,1920,1050 --ignore 943,650,980,695 \
  --output "$TA59_DATA/reproduced"
python src/validate_calibration.py evaluate \
  --calibration "$TA59_DATA/delivery-reference16" \
  --camera-calibration "$TA59_DATA/reproduced/camera_calibration.json" \
  --validation "$TA59_DATA/delivery-holdout/validation_points.json" \
  --video "$TA59_INPUT/trecho_mvp.mp4" \
  --annotations "$TA59_DATA/delivery-final/annotations-reviewed.json" \
  --json-output "$TA59_DATA/reproduced/report.json" \
  --markdown-output "$TA59_DATA/reproduced/report.md" \
  --require-session-pass
```

O segundo comando salva o diagnóstico e retorna 2 enquanto houver critério pendente. As revisões visuais são vinculadas ao hash da câmera; uma nova execução com bytes diferentes exige nova revisão, nunca substituição automática do hash para obter aprovação. O JSON completo lista critérios individualmente.

## Pendências para fechar o aceite desta gravação

1. Corrigir os três quadros fora das metas: **31** (mediana 1,1667 m > 1 m), **211** (máximo 2,1947 m > 2 m) e **841** (mediana 1,0513 m > 1 m). Investigar condicionamento das referências e a hipótese de lente, sem usar os pontos cegos como ajuste; repetir com novo conjunto cego.
2. Repetir as nove medidas; manter o limite de 5% em todos os pares.
3. Resolver a incerteza do contato dos pés no pico 75→76 com evidência visual adicional, mantendo o passo bruto no relatório.
4. Rever o vídeo final e aprovar a precisão deste clipe apenas quando todas as metas passarem.

**Decisão de integração:** o responsável autorizou o merge do PR #188 com essas melhorias registradas como pendentes. A integração do código não aprova as métricas deste clipe nem altera os limites do validador.

## Verificação e hashes

356 testes locais, um skip; Ruff lint e formato aprovados. CI do GitHub fica registrada no PR. O caso canônico permanece no caminho padrão ORB; não se reivindica nova aprovação dele neste ensaio.

| Entrada/artefato | SHA-256 |
|---|---|
| video | `b103b2f0712495ca35138ea925a20e0b9e4dd74a84d693b38279e899782dbe03` |
| manual_reference_manifest | `f03990c0c1385dd53b061312b319bc99b12bbe81bf0e54f8e3c49419349b4eec` |
| blind_holdout | `efa2ffe409bf1900665243543afdf7afbc37ee4858f105a61fbfe5e8c8120146` |
| session_annotations | `3e9ff85e455ab18120d3c5a93b8d3406fccd4d534b95d7c74847aabdcb680aa4` |
| camera | `f8c0f037a94f9071edfa504e2032d1f0da93f59232911559ac3ae411c67e3045` |
| full_report | `bf4060534e4fd01d796fc6d4d27b916b08858fb8b3a04ee2f885ebcc64a7978f` |
