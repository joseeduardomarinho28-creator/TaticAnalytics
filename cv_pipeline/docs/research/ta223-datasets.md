# TA-223: bases de dados de futebol para ampliar os testes

Pesquisa feita em 22/12/2026. Nada foi treinado nem executado no pipeline, nenhum termo foi aceito, nenhuma conta foi criada e nenhum vídeo ou conjunto de dados foi baixado. Esta é uma leitura técnica das licenças, não um parecer jurídico.

## Resumo

**Para a câmera automática, a base a usar primeiro é a [SoccerNet Game State Reconstruction (GSR)](https://huggingface.co/datasets/SoccerNet/SN-GSR-2025).** Ela tem trechos de 30 s da câmera principal de transmissão, com linhas do campo marcadas à mão, parâmetros de câmera, caixas, identidades e posições em metros ([artigo](https://arxiv.org/abs/2404.11335)). O download não pede cadastro, e dá para buscar só alguns trechos.

Recomendação, em ordem:

1. **SoccerNet-GSR:** câmera automática em outros jogos, detecção e rastreamento. Seis trechos somam cerca de 1 a 1,5 GB.
2. **[SoccerNet Raw HQ](https://huggingface.co/datasets/SoccerNet/SoccerNet_raw_HQ)** com as [anotações de corte de câmera](https://huggingface.co/datasets/SoccerNet/SN-Labels): cortes, replays e outras câmeras. **Exige que o José Eduardo aceite um acordo (NDA).**
3. **[IDSSE (Bundesliga)](https://github.com/spoho-datascience/idsse-data):** posições medidas em estádio, sem vídeo, para testar distância, velocidade e posse. Licença CC BY 4.0, sem cadastro.

Dois cuidados:

- **A posição em metros da GSR não é medida no estádio.** Ela é calculada a partir de uma calibração feita sobre as linhas marcadas ([artigo](https://arxiv.org/abs/2404.11335)). Serve para achar erros grandes, não para provar precisão de centímetros.
- **A licença da GSR é ambígua.** A página diz [GPL-3.0](https://huggingface.co/datasets/SoccerNet/SN-GSR-2025), mas as imagens são de transmissões com direitos autorais, e o SoccerNet diz que os dados são [só para pesquisa](https://www.soccer-net.org/faq). Recomendo usar só para pesquisa e não redistribuir nada.

---

## 1. O que medimos hoje e o que procuramos

- Testamos em [três clipes parecidos, de cerca de 1 min](ta221-camera-hibrida.md): câmera principal, sem cortes. O erro em metros vem de cliques manuais.
- A [câmera automática da TA-221](ta221-camera-hibrida.md) supõe **câmera parada em um ponto** (ela gira e dá zoom), do lado de baixo do campo, e campo de 105 × 68 m. Ela precisa de **vídeo em sequência**, porque mede o movimento na grama entre quadros.
- Já temos métricas de identidade (HOTA, IDF1 e trocas de ID) em [`identity_metrics.py`](../../src/identity_metrics.py).

Logo, a base ideal tem vídeo contínuo de transmissão, verdade sobre o campo ou a câmera, caixas com identidade e, para os cortes, a marcação de quando a câmera muda.

## 2. Comparação

"Câmera auto." quer dizer: serve para testar a câmera automática como ela é hoje.

| Base | Vídeo? | Câmera | Anotações | Licença dos dados | Acesso | Tamanho | Câmera auto.? |
|---|---|---|---|---|---|---|---|
| SoccerNet-GSR | Sim (imagens em sequência) | Transmissão principal | Linhas, câmera, caixas, IDs, posições | GPL-3.0 na página (ambígua) | Aberto | 35 GB | **Sim**, se a posição, o lado e a continuidade baterem |
| SoccerNet Raw HQ | Sim, jogos inteiros | Transmissão, com cortes | Cortes e tipo de câmera (à parte) | NDA, só pesquisa | Pedido e aprovação | 995 GB em 720p | **Sim**, por segmento contínuo, se a posição física e o lado baterem; sem verdade em metros |
| SoccerNet Tracking | Sim | Transmissão principal | Caixas e IDs | Não declarada na página | Aberto | 23,6 GB | Só para ver se aceita |
| SoccerNet Calibração | Imagens soltas | Transmissão | Linhas | Não declarada na página | Aberto | 4,0 GB | Não (sem sequência) |
| SoccerTrack v1 | Sim | Olho de peixe fixa e drone | Caixas, IDs, GNSS, pontos do campo | LGPL-3.0 | Conta Kaggle | 6,8 GB | Não |
| SoccerTrack v2 | Sim, jogos inteiros | Panorâmica fixa | Posições, IDs, camisas, eventos | CC BY 4.0 | Hugging Face com aceite, ou Drive | cerca de 145 GB | Não sem adaptar |
| TeamTrack | Sim | Olho de peixe fixa e drone | Caixas, IDs | MIT | Kaggle ou Drive | 17,7 GB (3 esportes) | Não |
| SportsMOT | Sim | Transmissão | Caixas e IDs (só jogadores em jogo) | CC BY-NC 4.0 | Cadastro e aceite | 36,5 GB (3 esportes) | Só para ver se aceita |
| WorldCup 2014 | Imagens soltas | Transmissão | Homografia | Não encontrei | Aberto | 59 MB | Não (sem sequência) |
| TS-WorldCup | Sequências curtas | Transmissão | Marcação do campo | Não encontrei para os dados | Aberto | 615 MB | Parcial |
| DFL (Kaggle) | Sim | Transmissão | Eventos | Só para a competição (não confirmado) | Conta Kaggle e regras | não conferido | Sim, sem verdade de campo |
| Alfheim | Sim | Fixas grande-angulares | Posições por sensor | Só pesquisa não comercial | Aberto | cerca de 100 GB | Não |
| Spiideo SynLoc | Imagens soltas | Fixas calibradas | Câmera e posições | Não encontrei | Cadastro | não conferido | Não (sem sequência) |
| IDSSE | Não | Rastreamento óptico | Posições e eventos | CC BY 4.0 | Aberto | 2,6 GB | Não |
| Metrica | Não | — | Posições e eventos | Sem licença formal | Aberto | cerca de 60 MB | Não |
| SkillCorner | Não | — (posições tiradas da transmissão) | Posições e eventos derivados | MIT | Aberto | cerca de 185 MB | Não |
| StatsBomb Open | Não | — | Eventos e "360" | Termos próprios | Aberto | cerca de 7,6 GB | Não |
| PFF FC (Copa 2022) | Não | — (posições tiradas da transmissão) | Posições e eventos | Termos próprios (não abri) | Formulário | não conferido | Não |

## 3. Base por base

### SoccerNet (família)

**Regras gerais.** Os vídeos têm direitos autorais, o uso é [só para pesquisa, não comercial](https://www.soccer-net.org/faq), e trechos ou capturas podem aparecer em artigos e apresentações citando a fonte ([mesma página](https://www.soccer-net.org/faq)). Os vídeos protegidos ficam no Hugging Face [com NDA](https://www.soccer-net.org/data). O [modelo do NDA](https://docs.google.com/document/d/1Efz8yP-baa8CtcMB7SYIID7Bn5sH7sGTB4-u1YdVRf4/export?format=pdf) (o do link da página da [GSR 2027](https://huggingface.co/datasets/SoccerNet/SN-GSR-2027)) é com a universidade KAUST, permite só pesquisa não comercial, proíbe repassar a terceiros, vale dois anos, segue a lei da Arábia Saudita e permite que eles peçam os dados de volta. A versão enviada a cada pessoa pode mudar: vale o texto que o José Eduardo receber.

**Game State Reconstruction (GSR).**

- 200 trechos de 30 s, com 9,37 milhões de pontos de linha e 2,36 milhões de posições de atletas ([artigo](https://arxiv.org/abs/2404.11335)). Imagens de 1920×1080 a 25 quadros por segundo, com caixa, papel, camisa, time, ID e posição no campo (mesmo artigo).
- Os arquivos das edições [2024](https://huggingface.co/datasets/SoccerNet/SN-GSR-2024) e [2025](https://huggingface.co/datasets/SoccerNet/SN-GSR-2025) têm os mesmos tamanhos. Abri só o índice dos zips: `train` tem 57 trechos, `valid` 58 e `test` 49, todos com um JSON (164 anotados), e cada um ocupa de 117 a 306 MB. O `challenge` tem 36 trechos sem JSON, o que completa os 200 do artigo. Não conferi o conteúdo dos JSON.
- A calibração é a melhor entre métodos automáticos e uma ferramenta industrial, sobre as linhas marcadas; a posição do atleta é o ponto de baixo da caixa projetado no campo ([artigo](https://arxiv.org/abs/2404.11335)). As linhas são marcadas à mão em quadros-chave e **interpoladas** nos demais, quando apropriado (mesmo artigo). Quadros com poucas linhas podem ficar mal calibrados.
- **Dá para testar:** câmera automática (erro nas linhas e nas posições, cobertura), detecção, rastreamento, times.
- **Não dá:** cortes e replays, métricas de um jogo inteiro, precisão absoluta, bola no ar.
- A [edição 2027](https://huggingface.co/datasets/SoccerNet/SN-GSR-2027) (sequências longas) exige NDA.

**Raw HQ (jogos inteiros).**

- [500 jogos, cerca de 764 h](https://huggingface.co/datasets/SoccerNet/SoccerNet_raw_HQ), de seis competições europeias, temporadas 2014 a 2017. Há versões em 720p a 25 quadros por segundo (995 GB no total, cerca de 1 GB por tempo de jogo) e na qualidade original (2,19 TB).
- Acesso: conta no Hugging Face, pedido com nome, afiliação e uso pretendido, aceite do NDA e [aprovação manual](https://huggingface.co/datasets/SoccerNet/SoccerNet_raw_HQ). É proibido compartilhar arquivos, quadros ou trechos.
- As marcações de câmera ficam no [SN-Labels](https://huggingface.co/datasets/SoccerNet/SN-Labels), aberto, em arquivos `Labels-cameras.json`. Li um deles sem cadastro: traz o instante da troca, o tipo de câmera (por exemplo "Main camera center", "Spider camera", close), o tipo de transição e se é replay. A página não declara licença.
- **Dá para testar:** o que hoje falta, que é corte, replay, close e outra câmera.
- **Não dá:** erro em metros, porque não há verdade de campo.

**Tracking.** 200 trechos de 30 s em 1080p a 25 quadros por segundo e um tempo inteiro de 45 min ([artigo](https://arxiv.org/abs/2204.06918), [repositório](https://github.com/SoccerNet/sn-tracking)). Os [zips](https://huggingface.co/datasets/SoccerNet/SN-Tracking-2023) baixam sem aceite. Como a GSR foi [construída sobre esses trechos](https://arxiv.org/abs/2404.11335) e tem mais anotações, não vale baixar os dois.

**Calibração.** Imagens soltas de transmissão com as linhas marcadas ([repositório](https://github.com/SoccerNet/sn-calibration), [arquivos](https://huggingface.co/datasets/SoccerNet/SN-Calibration-2023)). Serve para testar a detecção de linhas, não a câmera automática, que precisa de sequência.

### SoccerTrack

- **v1:** vídeo 8K de olho de peixe fixa e 4K de drone, caixas, IDs e GNSS a 10 Hz, em jogos universitários ([artigo](https://openaccess.thecvf.com/content/CVPR2022W/CVSports/papers/Scott_SoccerTrack_A_Dataset_and_Tracking_Algorithm_for_Soccer_With_Fish-Eye_CVPRW_2022_paper.pdf)). O Kaggle informa [LGPL-3.0 e 6,8 GB](https://www.kaggle.com/datasets/atomscott/soccertrack), e o histórico de versões cita pontos do campo anotados. O próprio autor avisou que já corrigiu dados errados.
- **v2:** 10 jogos universitários inteiros, panorâmica fixa 4K, posições em metros, IDs, camisas e eventos ([artigo](https://arxiv.org/abs/2508.01802), [site](https://atomscott.github.io/SoccerTrack-v2/)). Dados sob [CC BY 4.0](https://github.com/AtomScott/SoccerTrack-v2/blob/main/LICENSE-DATA) (o código é MIT); o artigo relata consentimento escrito dos jogadores. No [Hugging Face](https://huggingface.co/datasets/atomscott/soccertrack-v2) o acesso é liberado automaticamente depois do aceite; há também um [Google Drive](https://drive.google.com/drive/folders/1N2Qx2qkFgRtpbHitl2Vh6sLVYGgqkWwn) (não abri). Pelos metadados do Hugging Face: vídeos 83 GB, posições 56 GB, outros cerca de 6 GB.
- **Dá para testar:** rastreamento, identidade e métricas físicas em jogo inteiro, com redistribuição permitida (com crédito).
- **Não dá:** a câmera automática como está. A imagem panorâmica é costurada ou distorcida, e o nosso modelo é de uma lente comum que gira e dá zoom (inferência minha, não testada). É amador, visto de longe: caixa mediana de 25 × 55 px ([artigo](https://arxiv.org/abs/2508.01802)).

### TeamTrack

Futebol, basquete e handebol, em [olho de peixe lateral e drone](https://arxiv.org/abs/2404.13868), com caixas e IDs ([repositório](https://github.com/AtomScott/TeamTrack)). [MIT e 17,7 GB no Kaggle](https://www.kaggle.com/datasets/atomscott/teamtrack). Dá para testar rastreamento. Não serve para a câmera automática nem tem eventos.

### SportsMOT

Trechos de transmissão de basquete, vôlei e futebol, 720p a 25 quadros por segundo, sem troca de plano; anota [só os jogadores em jogo](https://github.com/MCG-NJU/SportsMOT) (sem árbitro nem bola). Licença [CC BY-NC 4.0](https://github.com/MCG-NJU/SportsMOT#terms), e os termos proíbem redistribuir sem autorização escrita. Acesso por cadastro no CodaLab ou pelo [Hugging Face](https://huggingface.co/datasets/MCG-NJU/SportsMOT), que pede o reconhecimento da licença. Cerca de 36,5 GB (metadados do Hugging Face). Serve para identidade de jogadores; não tem campo.

### WorldCup 2014 e TS-WorldCup

- **WorldCup:** imagens de transmissão da Copa de 2014 com o registro do campo ([artigo](https://openaccess.thecvf.com/content_cvpr_2017/papers/Homayounfar_Sports_Field_Localization_CVPR_2017_paper.pdf)). O link "Soccer Data" está na [página do autor](https://nhoma.github.io/); o arquivo tem 59 MB. Não encontrei licença.
- **TS-WorldCup:** 3.812 imagens em sequência, de 43 vídeos das Copas de 2014 e 2018 ([repositório](https://github.com/ericsujw/KpSFR)), 615 MB ([arquivo](https://cgv.cs.nthu.edu.tw/KpSFR_data/TS-WorldCup.zip)). A [licença MIT](https://github.com/ericsujw/KpSFR/blob/main/LICENSE) é do trabalho publicado no repositório; não encontrei termo próprio para as imagens.
- **Dá para testar:** erro de homografia em outros estádios. As sequências são curtas (em média, cerca de 90 imagens), o que pode não bastar para achar a posição da câmera (não testado).

### DFL Bundesliga Data Shootout (Kaggle)

Vídeos de jogos da Bundesliga para reconhecer [lateral, passe e desarme](https://www.bundesliga-group.com/innovation/bundesliga-data-shootout-machine-learning-competition-on-football-data/). **Não consegui abrir as [regras](https://www.kaggle.com/competitions/dfl-bundesliga-data-shootout/rules)**, que só carregam com JavaScript. Um resumo do buscador diz que o uso é só para a competição. Até alguém ler as regras, não usar. Cópias publicadas por terceiros com outra licença não mudam os termos originais.

### Alfheim

Vídeo de câmeras fixas e posições por sensor no estádio do Tromsø, cerca de 100 GB, [só para pesquisa não comercial](https://datasets.simula.no/alfheim/), proibido tentar identificar jogadores. Tem verdade medida de posição, mas são lentes grande-angulares com distorção, e a página avisa que quase todas as matrizes de transformação se perderam. Não serve para a câmera automática.

### Spiideo SoccerNet SynLoc

Imagens soltas de câmeras fixas calibradas, com posições dos atletas; o download é feito [após registro](https://github.com/Spiideo/sskit). Não encontrei a licença dos dados. Sem sequência, não testa a nossa câmera.

### Bases sem vídeo

Servem para testar o Java (distância, velocidade, posse, mapas), convertendo para o nosso JSON. Não testam nada de visão.

- **IDSSE:** 7 jogos da Bundesliga e da 2ª divisão, rastreamento óptico a 25 quadros por segundo e eventos, [CC BY 4.0](https://github.com/spoho-datascience/idsse-data) citando a DFL e o artigo. [Arquivos no Figshare](https://doi.org/10.6084/m9.figshare.28196177), 2,6 GB. É a melhor verdade de movimento desta lista.
- **Metrica Sports:** [3 jogos anonimizados](https://github.com/metrica-sports/sample-data), campo de 105 × 68 m. Só pede uso responsável e citar a fonte; não há arquivo de licença, então não redistribuir.
- **SkillCorner:** [10 jogos da liga australiana](https://github.com/SkillCorner/opendata), a 10 quadros por segundo, [MIT](https://github.com/SkillCorner/opendata/blob/master/LICENSE). As posições vêm da transmissão e parte é extrapolada: não é verdade de referência.
- **StatsBomb Open Data:** [eventos e quadros "360"](https://github.com/statsbomb/open-data), hoje redirecionado para `hudl/open-data`. Os [termos](https://github.com/statsbomb/open-data/blob/master/LICENSE.pdf) proíbem redistribuir e explorar comercialmente, pedem o logotipo nas publicações e um registro com nome e e-mail.
- **PFF FC, Copa de 2022:** posições e eventos dos 64 jogos, pedidos por [formulário](https://www.blog.fc.pff.com/blog/pff-fc-release-2022-world-cup-data). Não traz vídeo. Não abri os termos.
- **Outras:** [Wyscout](https://doi.org/10.6084/m9.figshare.c.4415000) (só eventos; licença não conferida) e [Last Row](https://github.com/Friends-of-Tracking-Data-FoTD/Last-Row) (lances de gol, uso livre com crédito; o autor diz que não tem precisão para pesquisa).

## 4. Quais servem para a câmera automática

- **Servem, com condições:** SoccerNet-GSR (com referência de campo) e SoccerNet Raw HQ (cortes, sem verdade em metros). Vale só para segmentos contínuos, filmados da mesma posição física e do lado esperado; clipes incompatíveis ou sem inicialização são reportados.
- **Servem em parte:** SoccerNet Tracking, SportsMOT, TS-WorldCup e DFL têm transmissão, mas faltam sequência longa, verdade de campo ou termos claros.
- **Não servem como está:** SoccerTrack, TeamTrack e Alfheim (olho de peixe, drone, grande-angular ou panorama), SynLoc, WorldCup e a calibração do SoccerNet (imagens soltas) e todas as sem vídeo.

## 5. Plano de teste pequeno

Uma tarefa pesada por vez. Nada de vídeo, quadro ou anotação entra no Git; só as métricas.

### Fase A: seis trechos da GSR (sem treinar nada)

1. **Congelar** código e parâmetros da câmera automática e anotar o commit.
2. **Fixar** a revisão do conjunto (hoje, `ce84ee7d9acb2f9fe999ceed2b38e303ffa5efb9` no [SN-GSR-2025](https://huggingface.co/datasets/SoccerNet/SN-GSR-2025)) e **sortear** com semente fixa seis trechos do `test`, **antes** de ver qualquer resultado; anotar os IDs (`SNGS-…`). Sortear de jogos diferentes **se os JSON trouxerem um identificador de jogo** (o exemplo do [artigo](https://arxiv.org/abs/2404.11335) mostra `game_id`; não conferi os arquivos). Sem ele, registrar que os jogos podem se repetir. Também conferir se há linhas, caixas e posições antes de planejar cada métrica. Os trechos são lidos um a um de dentro do zip por HTTP, sem baixar os 8,8 GB (testei só a leitura do índice).
3. **Preparar:** juntar as imagens em um vídeo de 25 quadros por segundo, com pouca perda, porque o protótipo lê vídeo. **Se os JSON confirmarem** origem no centro do campo e os mesmos eixos, o nosso é x + 52,5 e y + 34. Verificar a convenção em um quadro, sobre a imagem, antes de medir.
4. **Rodar** a câmera automática, só com linhas, em cada trecho.
5. **Medir:**

| Métrica | Como | Meta proposta |
|---|---|---|
| Reprojeção das linhas (**principal**) | distância em pixels entre os pontos marcados à mão e o campo projetado pela nossa câmera | mediana até 5 px |
| Diferença de posições | metros entre as duas projeções do pé da mesma caixa anotada | mediana até 1,0 m; p95 até 2,0 m |
| Cobertura e lacuna | quadros com câmera aceita | 95% e até 0,5 s |
| Discordância (diagnóstico) | quadros aceitos com diferença mediana acima de 2 m para a GSR | sem meta; contar e inspecionar |

As metas são propostas minhas, baseadas no critério da [TA-221](ta221-camera-hibrida.md). A **métrica principal é a reprojeção das linhas marcadas à mão**, que não passa pela calibração da GSR (parte dos pontos é interpolada entre quadros-chave).

Para os metros, o pé é o mesmo nos dois lados: o ponto de baixo da **caixa anotada** da GSR, não a de um detector. A posição da GSR também vem de uma calibração, e o [artigo](https://arxiv.org/abs/2404.11335) exclui da avaliação quadros sem calibração confiável. Por isso, diferença acima de 2 m é **discordância a investigar**, não erro comprovado da nossa câmera. Quadros sem referência (sem linhas ou sem posição) são contados à parte e não entram como acerto nem erro; a cobertura usa todos os quadros.

Trechos incompatíveis com a suposição de câmera (outro lado, mais de uma vista) ou em que ela **não consegue se inicializar** entram no relatório, sem troca por outro trecho.

6. **Depois**, se a câmera passar: detecção (precisão e revocação nas caixas) e identidade (HOTA e IDF1) nos mesmos trechos.

### Fase B: cortes (depois do NDA)

A câmera automática só se aplica a segmentos contínuos da **mesma posição física**, do lado esperado (y maior que 68 m). O nome "câmera principal" na anotação não garante isso: conferir no vídeo.

1. Um tempo de um jogo em 720p (cerca de 1 GB). Usar uma janela de 10 min escolhida **pelas anotações, antes de rodar**, com positivos (câmera principal em tempo real) e negativos (close, replay, outra câmera) anotados.
2. Antes, conferir no vídeo como o instante marcado se relaciona com o corte e se o tempo do arquivo 720p bate com o da anotação. Em seguida, **demarcar o início e o fim de cada transição** e excluir os quadros de transição das taxas, contando-os à parte.
3. **Reiniciar a cada mudança de vista:** cortar o vídeo nas transições e tratar cada segmento à parte, sem levar movimento nem direção de um para o outro. A posição só é reaproveitada (`--camera`) em segmentos da mesma câmera física. O protótipo não detecta cortes sozinho; este passo é do roteiro de teste.
4. Medir a **taxa de aceite fora da câmera principal** (close, replay, outra câmera): o esperado é zero. Medir também a cobertura nos segmentos compatíveis. Segmentos incompatíveis ou sem inicialização são listados e contados, não descartados em silêncio.
5. **Risco:** os limites do detector de linhas foram ajustados em imagens maiores. Falha em 720p não deve ser confundida com falha por corte.

### Fase C: métricas do Java (independente, sem cadastro)

Converter um jogo da IDSSE para o nosso JSON e comparar o Java com um cálculo independente (*oracle*) sobre **o mesmo JSON**, para testar as contas e não a visão. O erro da conversão contra os dados originais é medido à parte (proposta: até 0,01 m por coordenada).

O *oracle* segue as regras atuais do Java:

- **Estado do jogo:** a [inferência de bola parada](../../../java_core/src/main/java/com/taticanalytics/io/GameStatusClassifier.java) fica desligada, como no padrão; todos os quadros contam como jogo em andamento, nos dois lados.
- **[Distância e velocidade](../../../java_core/src/main/java/com/taticanalytics/service/strategy/DistanceSpeedStrategy.java):** só trechos de quadros consecutivos; distância sobre média móvel de ±0,1 s; velocidade máxima sobre posições sem suavizar, em janelas a partir de 0,5 s (tolerância de 1 ms).
- **[Posse](../../../java_core/src/main/java/com/taticanalytics/service/strategy/PossessionStrategy.java):** jogador mais próximo da bola, raio de 2,0 m, confirmação de 0,3 s, falha de bola tolerada de até 0,2 s; árbitro não conta; a posse de time usa a mesma regra, com o time como chave.

Tolerâncias propostas, por jogador e por time: 0,01 m na distância, 0,01 m/s na velocidade e um quadro (0,04 s) na posse.

### Custo

| Item | Disco | Processamento |
|---|---|---|
| Fase A, câmera (6 trechos, 4.500 quadros) | 1 a 1,5 GB de imagens, mais o vídeo gerado e a evidência | CPU; estimo 20 a 40 min ao todo, extrapolando a [TA-221](ta221-camera-hibrida.md). Sem GPU |
| Fase A, detecção e identidade | o mesmo | GPU T4: cerca de 1 h 40 min, extrapolando os [1,3 s por quadro já medidos](custo-de-processamento.md). Em CPU, cerca de 10 h |
| Fase B | cerca de 1 GB por tempo de jogo | CPU: estimo 1 h para 10 min de vídeo, sem GPU |
| Fase C | até 2,6 GB | CPU, minutos |

São estimativas, não medições.

## 6. O que só o José Eduardo pode fazer

Para a fase A:

1. **Decidir** se aceita usar a GSR só para pesquisa, apesar da licença ambígua, e autorizar o download. Se ficar em dúvida, perguntar ao SoccerNet em soccernet.dataset@gmail.com (contato que está no NDA).

Para a fase B:

2. Criar ou usar uma conta no [Hugging Face](https://huggingface.co/join).
3. **Ler o [NDA](https://docs.google.com/document/d/1Efz8yP-baa8CtcMB7SYIID7Bn5sH7sGTB4-u1YdVRf4/export?format=pdf) e os [termos de direitos autorais da ficha](https://huggingface.co/datasets/SoccerNet/SoccerNet_raw_HQ) antes de enviar o pedido**, porque o envio já declara o aceite.
4. Aceitar e enviar o pedido de acesso ao Raw HQ, informando nome, afiliação e uso pretendido.
5. Esperar a **revisão manual** e o **PDF personalizado do NDA**, enviado ao e-mail da conta ([ficha do Raw HQ](https://huggingface.co/datasets/SoccerNet/SoccerNet_raw_HQ)). Conferir o texto recebido.
6. Só depois de aprovado, entrar na conta no computador com `hf auth login`, sem colar o token em conversa nem no repositório.

Para a fase C: nada, só manter o crédito à DFL e ao artigo.

Opcionais: ler as [regras do DFL no Kaggle](https://www.kaggle.com/competitions/dfl-bundesliga-data-shootout/rules); aceitar o acesso ao [SoccerTrack v2](https://huggingface.co/datasets/atomscott/soccertrack-v2), se quisermos jogo inteiro com redistribuição permitida.

**Atenção para o futuro:** se o projeto virar produto, os dados e vídeos do SoccerNet, SportsMOT e Alfheim não podem ser usados comercialmente.

## 7. O que não consegui abrir ou conferir

- **Regras do DFL no Kaggle:** a página só carrega com JavaScript.
- **[Artigo da IDSSE na Nature](https://www.nature.com/articles/s41597-025-04505-y)** e a cópia no [PMC](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC11787359/): bloquearam o acesso automático. Os dados da IDSSE vêm do repositório dos autores, da API do Figshare e do [espelho no Hugging Face](https://huggingface.co/datasets/pysport/idsse-data).
- **[Roboflow Universe](https://universe.roboflow.com/roboflow-jvuqo/football-field-detection-f07vi)** (pontos do campo): respondeu 403; ficou fora da comparação.
- **Base ISSIA-CNR** (câmeras fixas): o site não respondeu; ficou fora.
- **Fichas do Raw HQ, da GSR 2027 e do SoccerTrack v2** em texto puro: pedem conta. Li a página pública dos dois primeiros e, do terceiro, os metadados públicos e o repositório.
- **SynLoc:** não abri o portal de registro, então não sei os termos.
- **Termos da PFF FC** e **pasta do Google Drive do SoccerTrack v2 e do TeamTrack:** não abri.
- **Conteúdo dos arquivos de dados:** não conferi. Os tamanhos vêm de índices, metadados ou cabeçalhos; os do GitHub podem não contar arquivos grandes.

Para pesquisar, li páginas, artigos, o modelo do NDA, um arquivo de marcação de câmera e os índices dos zips da GSR. Nada disso foi versionado.
