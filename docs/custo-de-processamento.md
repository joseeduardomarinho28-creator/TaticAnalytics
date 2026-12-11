# Custo de processamento da visão computacional

Tema registrado para pesquisa futura. Nada aqui está aprovado ou implementado, e o app não processa vídeo.

## Onde estamos

Medições do projeto, em um clipe de 41,6 s a 30 quadros por segundo:

| Ambiente | Tempo aproximado |
|---|---|
| CPU (Ryzen 7 7735HS), detectores de pessoas e bola | 8 s por quadro |
| GPU T4 (Kaggle), pipeline completo | 28 min, cerca de 1,3 s por quadro |

Extrapolando, uma partida de 90 minutos pediria cerca de 60 horas de T4. É uma extrapolação linear, não uma medição.

## Onde rodar

| Opção | A favor | Contra |
|---|---|---|
| Computador comum | Sem custo extra; o vídeo não sai da máquina | Inviável com o pipeline atual |
| Computador com GPU | Custo por jogo baixo | Exige a placa e instalação |
| GPU gratuita (Kaggle, Colab) | Boa para pesquisa | Cota, fila e processo manual |
| GPU alugada | Sem investimento inicial | Custo por jogo; o vídeo vai para terceiros |
| Serviço próprio com fila | Simples para quem usa | Alguém mantém e paga |

Mudar de ambiente não resolve o custo por minuto de jogo, que é o que a pesquisa precisa reduzir.

## O que a literatura faz

Levantamento rápido em 11/12/2026, feito sobre resumos e trechos. **Os números e métodos abaixo não foram reproduzidos nem conferidos no texto completo.**

### Em análise esportiva

- Detector leve com rastreamento adaptativo e implantação na borda: [Scientific Reports, 2026](https://www.nature.com/articles/s41598-026-58180-z).
- Escolha entre modelos de tamanhos diferentes conforme a dificuldade da cena: [EdgeFuser, iScience, 2026](https://www.cell.com/iscience/fulltext/S2589-0042(26)00952-1).
- Detector de jogadores com orçamento reduzido de parâmetros: [Neurocomputing, 2026](https://www.sciencedirect.com/science/article/abs/pii/S0925231226014839).
- Detecção de eventos só pelas trajetórias dos jogadores, sem rastrear a bola: [PathCRF, pré-publicação](https://arxiv.org/abs/2602.12080).

### Em outras áreas

- **Filtrar quadros antes do modelo caro** (câmeras e vigilância): [Reducto, SIGCOMM 2020](https://www.cs.princeton.edu/~ravian/publications/reducto_sigcomm20.pdf) relata descartar de 51% a 97% dos quadros mantendo a precisão alvo nas suas tarefas.
- **Modelos especializados e cascatas** para consultas em vídeo, como o NoScope, e outras técnicas: [revisão de desempenho em análise de vídeo](https://arxiv.org/abs/2105.14195).
- **Quadros-chave e propagação** do resultado entre eles: [Deep Feature Flow](https://arxiv.org/abs/1611.07715). A contrapartida é o [atraso para perceber objetos novos](https://arxiv.org/abs/1908.06368).
- **Compressão de modelos** (quantização, poda, destilação) para dispositivos limitados: [revisão sobre detecção em TinyML](https://arxiv.org/abs/2508.08352).

## Hipóteses para testar aqui

Em ordem de esforço:

1. Meia precisão, lotes e TensorRT nos modelos atuais.
2. Detectar a 10 quadros por segundo e propagar nos demais. Risco: pior rastreamento e perda da bola, que é pequena e rápida.
3. Detector menor, destilado do atual.
4. Modelo leve na maior parte do tempo e pesado quando a bola some ou há aglomeração.
5. Calibração automática, para reduzir o tempo humano.

Os ganhos não se multiplicam de forma garantida.

## Como medir

Pergunta: **qual é a configuração mais barata que ainda dá a mesma resposta tática?**

Para cada configuração, registrar o tempo de GPU por minuto de jogo e o efeito em distância, posse, identidades e bola, contra referências anotadas: calibração manual, gabarito de choques entre jogadores e, quando houver, gabarito de posse. Usar mais de um vídeo.
