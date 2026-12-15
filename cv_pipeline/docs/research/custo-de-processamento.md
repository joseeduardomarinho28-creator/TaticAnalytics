<a name="custo-de-processamento-da-visão-computacional"></a>

# Computer vision processing costs

This topic is open for future research. The options below are pending approval and implementation. The app does not process video.

<a name="onde-estamos"></a>

## Current measurements

Project measurements on a 41.6-second clip at 30 frames per second:

| Environment | Approximate time |
|---|---|
| CPU (Ryzen 7 7735HS), person and ball detectors | 8 s per frame |
| GPU T4 (Kaggle), full pipeline | 28 min, about 1.3 s per frame |

A linear extrapolation from the clip puts a 90-minute match at about 60 hours on a T4. This estimate still needs to be measured on a full match.

<a name="onde-rodar"></a>

## Where to run the pipeline

| Option | Benefits | Drawbacks |
|---|---|---|
| Standard computer | No extra cost. The video stays on the machine. | Impractical with the current pipeline |
| Computer with a GPU | Low cost per match | Requires a graphics card and setup |
| Free GPU (Kaggle, Colab) | Suits research | Quotas, queues, and manual steps |
| Rented GPU | No upfront investment | Cost per match. A third party receives the video. |
| Self-hosted service with a queue | Simple for users | Requires someone to maintain and pay for it |

Changing environments leaves the cost per minute of play unresolved. Reducing that cost is the research objective.

<a name="o-que-a-literatura-faz"></a>

## Approaches in the literature

This quick survey on 11 December 2026 covered abstracts and excerpts. **The figures and methods below still need to be checked against the full papers and reproduced.**

<a name="em-análise-esportiva"></a>

### In sports analytics

- Lightweight detection with adaptive tracking and edge deployment. [Scientific Reports, 2026](https://www.nature.com/articles/s41598-026-58180-z)
- Selection among models of different sizes based on scene difficulty. [EdgeFuser, iScience, 2026](https://www.cell.com/iscience/fulltext/S2589-0042(26)00952-1)
- Player detection with a reduced parameter budget. [Neurocomputing, 2026](https://www.sciencedirect.com/science/article/abs/pii/S0925231226014839)
- Event detection from player trajectories alone, without ball tracking. [PathCRF, preprint](https://arxiv.org/abs/2602.12080)

<a name="em-outras-áreas"></a>

### In other fields

- **Frame filtering ahead of an expensive model** in cameras and surveillance. Reducto reports dropping 51% to 97% of frames while maintaining target accuracy on its tasks. [Reducto, SIGCOMM 2020](https://www.cs.princeton.edu/~ravian/publications/reducto_sigcomm20.pdf)
- **Specialized models and cascades** for video queries, including NoScope and other techniques. [Survey of video analytics performance](https://arxiv.org/abs/2105.14195)
- **Keyframes and propagation** of results between them. The trade-off is a delay in detecting new objects. [Deep Feature Flow](https://arxiv.org/abs/1611.07715), [new-object detection delay](https://arxiv.org/abs/1908.06368)
- **Model compression** through quantization, pruning, and distillation for constrained devices. [Survey of detection in TinyML](https://arxiv.org/abs/2508.08352)

<a name="hipóteses-para-testar-aqui"></a>

## Hypotheses to test

In order of effort:

1. Use half precision, batching, and TensorRT with the current models.
2. Run detection at 10 frames per second and propagate results to the remaining frames. Tracking may get worse, and the small, fast-moving ball may be lost.
3. Distill a smaller detector from the current model.
4. Use a lightweight model most of the time and switch to a heavier model when the ball disappears or players crowd together.
5. Automate calibration to reduce manual work.

Combining these techniques may yield smaller gains than multiplying their individual gains would suggest.

<a name="como-medir"></a>

## How to measure

**What is the cheapest setup that still provides the same tactical answer?**

For each configuration, record GPU time per minute of play and the effect on distance, possession, player identities, and the ball. Compare against annotated references for manual calibration, player collisions, and possession when available. Use more than one video.
