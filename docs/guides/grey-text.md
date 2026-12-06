# Grey text, and text up the margin

`.shade` prints text grey: a paragraph or a heading (`Keep this slip {.shade}`), a ```` ```text {.shade} ```` block,
or some words (`Coffee [decaf]{.shade}`). The printer has no grey, so bobina draws the line and keeps half the dots
of its letters, a chessboard of 2-dot squares. In a [table cell](table-cells.md) or a [box](layout.md) `.shade` is
the light grey behind the text instead; on images and codes it does nothing (`M101`).

- ⚠ not tested on paper: a job with grey text gets `P301` until a strip passes
  ([docs/printers/strips/grey-text.bob.md](../printers/strips/grey-text.bob.md)).
- Thin strokes lose the most: below 16 px bobina says `F207`. Prefer 16 px or more, or bold.
- `bobina view` shows grey words dim (in colour).

## A card slip's margin

Text turned in a column of its own runs along the content beside it ([columns](layout-columns.md#text-up-the-margin)):

````markdown
:::: {.columns gap=1ch}
::: {.column}
Keep the receipt of the number above {rotate=270 .shade font="Atkinson Hyperlegible" size=16px}
:::
::: {.column}
CARD SLIP - CUSTOMER COPY
… the slip …
:::
::::
````

`rotate=270` reads from the foot upwards, `rotate=90` from the top down; `.center` or `.right` place a short line
along the column. Text longer than the slip is tall wraps into more turned lines; a column without `width=` widens
for them, a fixed one too narrow crops them (`L104`). A paragraph wraps between words, a ```` ```text ```` block at
any letter.
