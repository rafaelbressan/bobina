# Layout: boxes

A **box** draws a frame around blocks. It opens with a line of three colons (`:::`) and its settings in braces,
and closes with a line of colons only. Inside, write any Markdown: text, lists, headings, QR codes, images,
tables, other boxes, [columns](layout-columns.md) (blocks side by side, `:::: {.columns}`).

```markdown
::: {.box title="TABLE"}
# 109 {.center size=huge}
:::
```

- A line of three or more colons with `{…}` after it opens a block; `::: box` (one word) is `::: {.box}`.
- A line of colons only always closes the innermost open block. When blocks are inside each other, give the outer
  one more colons (`::::`) so the file reads well: they change nothing.
- Names and values are lowercase; a value needs quotes only with a space: `title="TABLE 4"`.
- On GitHub and Obsidian the `:::` lines show as text; the content still reads.

## Settings

`::: {.box}` draws a 2-dot frame with one letter of room inside.

| Setting | What it does |
|---|---|
| `title="…"` | a title; without it, only the frame |
| `title-style=border` | the title cuts the top line, centred (the default) |
| `title-style=inside` | the title is the first line inside, bold |
| `title-style=band` | the title in white on a black band across the top |
| `.dashed` `.dotted` `.double` | the frame's line (default: `.solid`) |
| `thickness=3` | a thicker line, in dots (at least 2: `B101`) |
| `width=half` | a narrower box: `full` (the default), `half`, `third`, `50%`, `30mm`, `16ch` (letters) |
| `.center` `.right` | where a narrower box goes (left by default) |
| `.shade` | a light grey background, kept off the letters |
| `.invert` | all black to its edges; what it holds prints white, images inverted, text below 48 dots bold ([`F206`](white-text.md)) |
| `corner=chamfer` `round` `pill` | corners cut, rounded, or ends half circles as tall as the box (⚠ not tested on paper) |
| `radius=small` | a corner's size: `small` 1 mm (8 dots), `medium` 2 mm (default), `large` 3 mm, or `2mm`, `16px`, `16` |

A long title wraps with `band` and `inside`; on the border it is cut with "…" (`L109`).

## Recipes

A card-machine slip's amount, its corners cut:

```markdown
::: {.box corner=chamfer radius=small thickness=3}
| | |
|---|--:|
| CRÉDITO À VISTA | R$ 40,82 |
:::
```

Waiters, on a band:

```markdown
::: {.box title="SERVED BY" title-style=band}
- Ana
- Bruno
:::
```

A tag, its ends round:

```markdown
::: {.box corner=pill width=half .center}
PAID {.center .bold}
:::
```

An order slip, dashed, the title inside:

```markdown
::: {.box .dashed title="Order 42" title-style=inside}
2x Coffee
1x Cheese bread
:::
```

## On paper

- A box is never wider than its room (the paper, or what a quote or list item leaves) and keeps 4 letters inside:
  a frame too thick for it is drawn thinner (`M101`). Frame and room take a letter each side: a full box holds 30
  letters on 58 mm, 46 on 80 mm, on the grid of the text around it.
- A box prints as one image, its text in the printer font's look (the same dots); a QR code is sized to fit.
- `bobina view FILE` draws it in the terminal: `┌─ TABLE ─┐`, the text, `└───┘` (`.invert`: `┏━┓`; corners:
  `╱╲`, `╭╮`).
- Text keeps 4 dots clear of a corner: a large one makes the box taller, a pill moves its text in. A
  `radius=` over half the box is made smaller (`M101`). Lines, `.invert`, `.shade` and titles follow the corners.
- In an `.invert` box, `.invert` on an image swaps it back, on text does nothing (`M101`); raster text under 20 px
  or not bold: `F204`; a code stays black on white, so it scans (`Q114`, `Q115`).
- Text on `.shade`: prefer bold, thin strokes fade on the grey (MTP-II, 18/11).

## When something is wrong

bobina prints anyway and says what to fix (`bobina check FILE` lists it without printing):

| Code | When | Example message |
|---|---|---|
| `M101` | an unknown name or value | `title-style=strip` → border, inside or band; `corner=hexagon` → chamfer, round or pill |
| `M101` | a value with spaces and no quotes | `title=TABLE 4: a value with spaces goes in quotes` |
| `M101` | a line of colons with nothing open | `a line of ::: with no ::: block open: ignored` |
| `M101` | `radius=` with no `corner=`, or a pill | `radius= does nothing without corner=` |
| `M105` | a block that is never closed | `::: {.box} at line 1 is never closed: the heading 109 … inside it` → add a line of `:::` where it ends |
| `L109` | a title longer than the border holds | `title "…" is longer than the border holds (26 letters): cut with …` |
| `B101` | a line thinner than 2 dots | `box thickness 1 prints broken` |
