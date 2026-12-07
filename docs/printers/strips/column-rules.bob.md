---
# Paper strip for lines between columns (src/bobina/features.py "column-rules", rule=solid|dashed|dotted), about 7 cm.
# Print it, photograph it in daylight and compare each row with: bobina preview column-rules.bob.md -o strip.png
# It passes when each line runs straight down the middle of its gap, as tall as the row's lines (beside one line:
# its ascender to its descender, so the dotted rule shows three dots, not a colon), as dark as a --- rule of the same
# thickness (2 and 3 dots), the dashes and dots even, and no letter touches a line.
---
:::: {.columns rule=solid valign=middle}
::: {.column}
**Getnet**
:::
::: {.column}
Via Cliente
06/12/2026
:::
::: {.column}
VISA
\*\*\*\*0141
:::
::::

:::: {.columns rule=dashed}
::: {.column}
dashed, 2 dots
:::
::: {.column}
two lines
here
:::
::::

:::: {.columns rule=dotted thickness=3}
::: {.column}
dotted, 3 dots
:::
::: {.column}
B
:::
::::

:::: {.columns rule=solid orientation=vertical length=30mm}
::: {.column}
TURNED
:::
::: {.column}
ACROSS
:::
::::
