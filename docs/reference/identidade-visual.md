<a name="identidade-visual"></a>

# Visual identity

Application design decisions (TA-124). The implementation is in [`application.css`](../../frontend/src/main/resources/css/application.css).

<a name="tema-e-cores"></a>

## Theme and colors

Dark theme, with the stadium blurred and darkened at the bottom, translucent panels and light headers with red stripe.

| Use | Color |
| --- | --- |
| Brand: surfaces and highlights, never small text | red `#E30613` |
| Ink: text and backgrounds on light surfaces | `#111111` |
| Paper: light headers and text on dark | `#F4F2ED` |
| Grey: secondary text on light | `#4a4a47` |
| Team 1 | `#4C8DFF` |
| Team 2 | `#F2A93B` |

The color of a team always comes up with the team's name.

<a name="tipografia"></a>

## Typography

Oswald in the titles and highlighted numbers; Inter Tight in the text and controls.

## Logo

A heat map of 3 × 3 cells that forms the letter T.

<a name="referências"></a>

## References

The references below are described in text. The repository contains no third-party images.

- SofaScore, for the heat map.
- List-detail layout, with the selection on the left and the analysis on the right.
- Bar comparison for ball possession.
- Landing page with light blocks and red stripes.
- Hero with hands holding the device.

<a name="mapa-de-calor"></a>

## Heatmap

The drawing keeps the grid cells returned by the API without smoothing. Each colored cell corresponds to the time indicated in the legend.
