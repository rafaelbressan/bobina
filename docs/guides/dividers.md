# Dividers and blank space

A line of three dashes (`---`, `***` or `___`) on its own is a **divider**: a line drawn across the paper.
Its settings go in braces on the same line.

| Divider | What it prints |
|---|---|
| `---` | a solid line, 2 dots thick |
| `--- {.dashed}` `.dotted` `.double` `.wavy` | the line dashed, dotted, doubled, waved |
| `--- {.cut}` | dashed, with scissors: a place to tear |
| `--- {thickness=3}` | a thicker line, in dots (at least 2: `B101`) |
| `--- {char="="}` | the character repeated to fill the line: `=`, `-`, `*`, `·`, `─`, any one |

`char=` writes the line in the text's font: the printer font, 32 characters on 58 mm and 48 on 80 mm, or
the body font of the front matter; `font=` and `size=` on the same line change it. It fills a box, a column or
a quote as wide as they are, so it never needs counting again for another font or paper.

```markdown
CUPOM FISCAL {.center}

--- {char="="}
--- {char="-" font=Terminus size=16px}
--- {char="*" size=2x}
```

Divider lines with braces can follow each other, or text, without a blank line: each is a divider.

## Lines typed as characters

Receipts often type their lines; Markdown reads three of them its own way:

| Written | Markdown reads | To print the line |
|---|---|---|
| `TOTAL` then `==========` on the next line | `TOTAL` as a title, the `=` gone (`M108`) | a blank line before it, or `--- {char="="}` |
| `TOTAL` then `----------` on the next line | `TOTAL` as a title (`M108`) | a blank line before it (a drawn line), or `--- {char="-"}` |
| a line of `****` (4 or more) | printed as written (`M106`) | `--- {char="*"}` fills the line exactly |

`M108` speaks when the line is 8 characters or more, or longer than the text: a short `Title` over `=====`
is a title on purpose. `***` alone stays a divider.

## Blank space

Empty lines between blocks make one gap, however many there are. For more space, keep the lines inside a
paragraph: a line with only `\` is an empty line (the text must go on after it), and so is a line with only
`&nbsp;`.

```markdown
TOTAL R$ 12,00
\
\
\
SiTef from Fiserv
```

## When something is wrong

| Code | When | Example message |
|---|---|---|
| `M101` | `char=` given more than one character | `char="-=" is not a value it takes: "-" repeated` |
| `M101` | `char=` with `.dashed` or `thickness=` | `.dashed and char= on one divider: char= repeats the character, .dashed does nothing` |
| `M101` | `font=` or `size=` on a drawn line | `font= does nothing on a drawn divider: --- {char="-" font=…} repeats a character` |
| `M108` | a long line of `=` or `-` right under text | `a line of "=" under "CUPOM: 00000" made it a title` |
