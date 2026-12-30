# TA-156: comparar formas de escolher a bola

Medições de 29/12/2026, sobre os mesmos candidatos salvos pela TA-155, sem rodar modelo e sem vídeo. São dois clipes de 60 s com a bola marcada à mão. **O pipeline não mudou.** Vídeos, marcações e detecções são locais e não estão no repositório.

## Resumo

- **A trajetória (programação dinâmica) escolhe melhor nos dois clipes.** Com parâmetros ajustados no *outro* clipe e usando o clipe inteiro, a cobertura vai de 59,4% para 63,2% na Noruega e de 39,0% para 52,4% na Argentina. A precisão vai de 81,6% para 99,6% e de 69,3% para 86,5%.
- **A regra da TA-141 só melhora a precisão.** Ela tira bolas erradas, mas não devolve nenhuma certa.
- **Nenhum dos clipes tem falta, escanteio, pênalti ou tiro de meta.** Há só um lateral, na Noruega, e ali o detector quase não viu a bola. **Não dá para dizer que a bola parada de verdade está segura.**
- **No teste sintético, a trajetória mantém a bola que chega rolando e perde a que é colocada com a mão sem ser vista.**
- **Recomendação:** levar a trajetória de clipe inteiro ao pipeline como opção desligada por padrão. Só ligar depois de medir em um clipe com bola parada.

## O que foi comparado

Todos recebem os mesmos candidatos, já com área útil e filtro do campo. Depois, todos passam pela regra de velocidade da exportação (100 km/h).

| Escolha | Como funciona | Olha o futuro? |
|---|---|---|
| Atual | o candidato mais confiante de cada quadro | não |
| Regra de parados (TA-141, 6 s) | a atual, menos o que se repete no mesmo lugar sem ninguém a 3 m | sim, para contar repetições |
| Trajetória causal | o melhor caminho até aquele quadro | não |
| Trajetória de clipe inteiro | o melhor caminho do clipe todo | **sim** |

Na trajetória, cada candidato soma `confiança − piso`. Começar um caminho tem custo, ficar "sem bola" não tem, e nenhum passo passa de 100 km/h. Um ponto fixo perde pontos se já aparecia ali **antes** de a bola chegar. Se o caminho nunca se moveu 2 m, conta também o próprio tempo parado. Marcas pintadas (pênalti, centro e as que ficam a 9,15 m do arco de canto) só valem se a bola chegou até elas em movimento.

**A regra de parados é uma aproximação.** Ela protege a bola que tem alguém a até 3 m, e aqui só conhece as pessoas já exportadas. O pipeline também considera pessoas que a exportação retira depois, como trilhas curtas e jogadores sem time. No pipeline ela pode apagar menos bolas do que aqui, certas ou erradas.

**Conferência:** a repetição da escolha atual deu a mesma bola da exportação real em todos os quadros, nos dois clipes e nas duas calibrações.

## Resultados

Câmera fixa. Acerto: até 20 px da marca. "Perdidos" são quadros que hoje saem certos e deixariam de sair.

### Noruega (1767 quadros)

| Escolha | Certas | Cobertura | Precisão | Erradas | Perdidos |
|---|---:|---:|---:|---:|---:|
| Atual | 1049 | 59,4% | 81,6% | 237 | – |
| Regra de parados | 1049 | 59,4% | 97,3% | 29 | 0 |
| Causal, ajustada na Argentina | 1115 | 63,1% | 98,7% | 15 | 21 |
| **Clipe inteiro, ajustada na Argentina** | **1117** | **63,2%** | **99,6%** | **4** | **17** |
| Causal, ajustada neste clipe (otimista) | 1131 | 64,0% | 99,1% | 10 | 8 |
| Clipe inteiro, ajustada neste clipe (otimista) | 1135 | 64,2% | 99,7% | 3 | 7 |

### Argentina (1789 quadros)

| Escolha | Certas | Cobertura | Precisão | Erradas | Perdidos |
|---|---:|---:|---:|---:|---:|
| Atual | 698 | 39,0% | 69,3% | 309 | – |
| Regra de parados | 698 | 39,0% | 73,9% | 246 | 0 |
| Causal, ajustada na Noruega | 915 | 51,1% | 85,9% | 150 | 32 |
| **Clipe inteiro, ajustada na Noruega** | **938** | **52,4%** | **86,5%** | **147** | **22** |
| Causal, ajustada neste clipe (otimista) | 939 | 52,5% | 93,5% | 65 | 26 |
| Clipe inteiro, ajustada neste clipe (otimista) | 950 | 53,1% | 99,2% | 8 | 21 |

- **A cobertura resiste à troca de clipe; a precisão da Argentina, não:** cai de 99,2% para 86,5%. O piso escolhido na Noruega (0,35) aceita mais objetos junto aos pés dos jogadores.
- **O limite** com estes candidatos é de 1154 quadros na Noruega e 1009 na Argentina. O resto depende do detector.
- **"Ajustada no outro clipe" ainda é um pouco otimista.** As ideias, a grade e os valores fixos nasceram da análise destes dois clipes na TA-155. Isso inclui a lista de marcas pintadas, a posição delas 0,2 m fora da linha e o uso dos candidatos recusados pelo filtro do campo para reconhecer um ponto fixo.

### Parâmetros

O ajuste testa 54 combinações no clipe inteiro e 108 na causal, e fica com o maior F1.

| Ajuste | Piso | Custo de começar | Perda do ponto fixo | Segundos para ser fixo | Folga causal |
|---|---:|---:|---:|---:|---:|
| Causal, Noruega | 0,35 | 2 | 0,5 | 3 | 1 |
| Causal, Argentina | 0,55 | 2 | 1 | 3 | 1 |
| Clipe inteiro, Noruega | 0,35 | 1 | 0,5 | 6 | – |
| Clipe inteiro, Argentina | 0,45 | 4 | 0,25 | 6 | – |

O padrão do script (piso 0,45; custo 2; perda 1; 3 s; folga 0) parte das regras da TA-155, que também viram estes clipes. Difere em dois pontos: lá a folga era 1 e o ponto fixo era ignorado, não só penalizado.

| Padrão do script | Noruega: cobertura / precisão | Argentina: cobertura / precisão |
|---|---:|---:|
| Causal | 61,0 / 99,5% | 48,4 / 91,4% |
| Clipe inteiro | 62,8 / 99,7% | 52,5 / 94,5% |
| Clipe inteiro, sem perda para ponto fixo | 63,1 / 92,8% | 50,0 / 85,4% |
| Clipe inteiro, sem confiar no movimento | 62,4 / 100% | 52,1 / 94,1% |

Em toda a grade de clipe inteiro, o F1 ficou entre 74,1% e 78,1% na Noruega (atual: 68,7%) e entre 63,7% e 69,2% na Argentina (atual: 49,9%). **Com câmera fixa, nenhuma combinação foi pior que a escolha atual**, também na causal.

### Com a calibração padrão

| Escolha | Noruega: cobertura / precisão | Argentina: cobertura / precisão |
|---|---:|---:|
| Atual | 22,2 / 85,4% | 42,6 / 78,3% |
| Causal, ajustada no outro clipe | 21,2 / 97,7% | 48,9 / 82,4% |
| Clipe inteiro, ajustada no outro clipe | **21,3** / 99,7% | 49,9 / 86,0% |

**Na Noruega a cobertura cai um pouco** (393 para 376 quadros certos). Só 618 quadros têm calibração. A causa provável é o custo de começar mais alto vindo da Argentina (4, contra 1), que descarta caminhos em trechos curtos. O F1 também fica um pouco abaixo do atual: 35,1% no clipe inteiro e 34,8% na causal, contra 35,3%.

## Bola parada

### O que existe nos clipes

Procurei nas marcações os trechos em que a bola fica pelo menos 1 s dentro de 0,5 m e olhei recortes do vídeo.

| Clipe | Quadros | O que é | Com candidato certo |
|---|---|---|---:|
| Noruega | 1–37 e 38–71 | jogador com a bola no pé, jogo aberto | 33 de 71 |
| Noruega | 285–315 | jogo aberto | 31 de 31 |
| Noruega | 430–496 | bola na linha antes de um **lateral** | 2 de 67 |
| Argentina | 33–65 | goleiro com a bola no pé | 33 de 33 |
| Argentina | 1244–1286 | goleiro com a bola parada à frente | 30 de 43 |

O mais longo tem 2,3 s, e nele o detector falha. **Uma cobrança real, com a bola parada por 10 a 60 s, não foi medida.**

Nesses trechos curtos, dos quadros com candidato certo:

| Escolha | Noruega (66) | Argentina (63) |
|---|---:|---:|
| Atual e regra de parados | 65 | 62 |
| Causal, ajustada no outro clipe | 60 | 59 |
| Clipe inteiro, ajustada no outro clipe | 62 | 63 |

### Teste sintético

**Não mede acerto real.** Mostra só quando a regra apaga uma bola parada. A cena tem jogo aberto, a bola parada por 10 ou 30 s, a cobrança e uma bola reserva sempre visível, com a confiança mediana da provável reserva da Argentina (0,76). O detector acha a bola em 85% dos quadros. Porcentagem dos quadros parados e detectados que saem certos, com 10 s / 30 s:

| Situação | Atual | Parados, cobrador a 5 m | Parados, cobrador a 2 m | Causal | Clipe inteiro |
|---|---:|---:|---:|---:|---:|
| Falta ou escanteio, bola chega rolando | 27 / 30 | 3 / 1 | 27 / 30 | 100 / 100 | 100 / 100 |
| Falta ou escanteio, **colocada com a mão sem ser vista** | 28 / 28 | 4 / 1 | 28 / 28 | **28 / 9** | **0 / 0** |
| Pênalti, bola chega rolando | 27 / 30 | 3 / 1 | 27 / 30 | 100 / 100 | 100 / 100 |
| Pênalti, colocada sem ser vista | 28 / 28 | 4 / 1 | 28 / 28 | 100 / 100 | 100 / 100 |

- **Ponto fraco:** quem coloca a bola costuma escondê-la. Se ela só reaparece parada, é igual a uma bola reserva para esta regra.
- **O 100% do pênalti colocado engana.** O caminho grudou na marca vazia antes de a bola chegar, e de 11% a 30% dos quadros da cena saíram errados.
- **Reduzir a perda do ponto fixo para 0,25** mantém de 75% a 86% das bolas colocadas, mas de 14% a 29% dos quadros da cena passam a sair com a bola reserva.
- **Confiar no movimento** é o que protege a bola que chega rolando: sem isso, a causal cai de 100% para entre 0% e 20%. Nos clipes reais essa proteção quase não muda o resultado.

## Lacunas curtas

Uma linha reta em metros entre duas bolas exportadas, em lacunas de até 0,5 s. **São posições estimadas e não entram nas tabelas acima.** Exigem a bola seguinte, então até a versão causal teria atraso.

| Escolha | Noruega: certas / preenchidas | Argentina: certas / preenchidas |
|---|---:|---:|
| Atual | 130 / 198 (66%) | 170 / 321 (53%) |
| Clipe inteiro, ajustada no outro clipe | 266 / 277 (96%) | 291 / 427 (68%) |
| Clipe inteiro, padrão | 267 / 278 (96%) | 341 / 439 (78%) |

## Posse e tempo

**Posse:** o Java Core recalculou a posse com cada escolha. A referência é a posse calculada com a bola marcada à mão. Ninguém tem a bola em 55,1% dos quadros da referência na Noruega e em 74,6% na Argentina. Por isso, **uma saída sem bola nenhuma já concordaria nessa proporção**. A coluna que importa é "com posse": só os quadros em que a referência dá a bola a um time.

| Escolha | Noruega: todos | Noruega: com posse | Argentina: todos | Argentina: com posse |
|---|---:|---:|---:|---:|
| *Sem bola nenhuma* | *55,1%* | *0%* | *74,6%* | *0%* |
| Atual | 72,2% | 39,5% | 82,8% | 38,5% |
| Regra de parados | 74,7% | 45,7% | 83,2% | 40,0% |
| Causal, ajustada no outro clipe | 81,4% | 61,5% | 85,6% | 51,0% |
| Clipe inteiro, ajustada no outro clipe | 79,1% | 56,3% | 85,5% | 51,2% |
| Clipe inteiro, padrão | 78,8% | 55,8% | 85,5% | 45,1% |

Segundos de posse, time 1 + time 2:

| Escolha | Noruega | Argentina |
|---|---:|---:|
| Bola marcada (referência) | 25,7 + 8,7 = 34,4 | 11,5 + 10,5 = 22,0 |
| Atual | 8,8 + 5,0 = 13,8 | 5,5 + 2,6 = 8,1 |
| Clipe inteiro, ajustada no outro clipe | 12,4 + 5,4 = 17,8 | 6,8 + 4,2 = 11,0 |
| Clipe inteiro, padrão | 12,2 + 5,4 = 17,6 | 6,6 + 2,0 = 8,6 |

- **A melhora é real, mas a posse continua muito incompleta.** Na Argentina, o padrão quase não aumenta o total, e o time 2 perde tempo (de 2,6 para 2,0 s).
- **A referência não é uma verdade completa.** Ela usa os jogadores rastreados, e a bola marcada também passa pela regra de 100 km/h, que retira 24 marcas na Noruega e 53 na Argentina.

**Tempo:** a trajetória levou de 0,13 a 0,31 s por clipe de 60 s nas opções das tabelas, em um processo de CPU. A escolha atual leva cerca de 1 ms. As duas são desprezíveis perto do detector.

## Recomendação

1. **Levar a trajetória de clipe inteiro ao pipeline, desligada por padrão.** O pipeline já exporta só no fim, então pode olhar o futuro. Ele precisa passar a guardar todos os candidatos, não só o escolhido.
2. **Começar com o padrão do script.** Ele fica no meio dos dois ajustes e tem precisão de 94,5% ou mais nos dois clipes. A escolha viu os dois clipes: precisa de um terceiro para confirmar.
3. **Não ligar por padrão antes de medir bola parada.** O clipe necessário tem:
   - câmera tática como a atual e a bola marcada em todos os quadros;
   - pelo menos uma falta e um escanteio, de preferência também um pênalti;
   - a bola parada por 10 s ou mais em cada um, com a colocação e a cobrança no vídeo;
   - ao menos uma cobrança em que a bola some na mão ou atrás do jogador antes de ser colocada.
4. **Manter a regra da TA-141 desligada.** A trajetória tira mais bolas erradas e recupera certas.

## Limites

- São dois clipes, e quadros vizinhos são parecidos. Não calculei margem de erro.
- Os trechos de bola parada são medidos a partir do primeiro quadro de cada um. Uma bola que desliza devagar vira dois trechos, como em 1–37 e 38–71 na Noruega.
- Não conferi no vídeo os quadros perdidos pela trajetória.
- O que cada caminho sabe sobre o próprio movimento vem do melhor caminho anterior. O resultado é muito bom para esses custos, mas não é garantido como o ótimo.
- Candidatos abaixo de 0,4 de confiança não foram salvos.

## Como repetir

Em `cv_pipeline`, uma opção `--clip` por clipe, com marcação, detecções e pasta da execução:

```powershell
python scripts/compare_ball_selectors.py clips --clip <marcas.json> <clipe.jsonl> <execução> `
  --clip <marcas2.json> <clipe2.jsonl> <execução2> --possession --output <relatório.json>
python scripts/compare_ball_selectors.py stress
```

`--possession` precisa de Java e Maven. Sem ela, os dois clipes levam cerca de 1 minuto, usando dois processos.
