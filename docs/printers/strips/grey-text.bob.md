---
# Paper strip for grey text (src/bobina/features.py "grey-text", .shade on text), about 9 cm.
# Print it, photograph it in daylight and compare with: bobina preview grey-text.bob.md -o strip.png
# It passes when every grey line reads as grey (lighter than the black line above it, not black, not specks), its
# letters whole at 24 dots and up, the turned margin line legible; say from which size the small lines fade (F207).
fonts: {body: Atkinson Hyperlegible}
---
Black line for comparison {font=native}

Grey line in the printer font {font=native .shade}

Grey and bold in the printer font {font=native .shade .bold}

# GREY TITLE 2x {.shade}

Black and [grey words]{.shade} on one line {font=native}

Atkinson 24px grey {size=24px .shade}

Atkinson 20px grey {size=20px .shade}

Atkinson 16px grey {size=16px .shade}

Atkinson 14px grey (F207) {size=14px .shade}

:::: {.columns gap=1ch}
::: {.column}
Exija o documento fiscal {rotate=270 .shade size=16px}
:::
::: {.column}
CARD SLIP {.bold font=native}

CRÉDITO À VISTA R$ 40,82 {font=native}

AUT P: 123456 {font=native}

PAN SEQ: 00 {font=native}
:::
::::
