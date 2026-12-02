---
# Paper strip for box corners (src/bobina/features.py "box-corners", corner=chamfer|round|pill), about 7 cm.
# Print it, photograph it in daylight and compare each box with: bobina preview box-corners.bob.md -o strip.png
# It passes when every diagonal and curve prints as one even line, as dark as the straight sides (2 and 3 dots),
# the dashes and dots on the corners read as the frame's, the inverted box's cut corners stay white, and no letter
# touches a corner.
---
::: {.box corner=chamfer radius=small}
chamfer, small (1 mm)
:::

::: {.box corner=round title="ROUND"}
round, medium (2 mm)
:::

::: {.box corner=pill .center width=half}
PILL {.center .bold}
:::

::: {.box corner=chamfer radius=small thickness=3}
| | |
|---|--:|
| CRÉDITO À VISTA | R$ 40,82 |
:::

::: {.box .invert corner=chamfer radius=large}
**TOTAL R$ 93,50** {.center}
:::

::: {.box .dashed corner=round radius=large}
dashed, round, large (3 mm)
:::

::: {.box .dotted corner=chamfer}
dotted, chamfer
:::
