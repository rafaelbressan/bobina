# What was tested on paper

bobina's defaults come from printed and photographed tests (docs/printers/). A few features are implemented from
the ESC/POS specification and tested on the bytes only, because the printer bobina was built on does not need them
(it takes UTF-8 and has no cutter). They are marked **⚠ not tested on paper** here and in the docs sections, a job
that uses one gets the note `P301`, and `bobina profile show` lists the ones a profile turns on.

The list lives in `src/bobina/features.py`: when a feature is confirmed on a real printer, set `tested_on_paper`
there with the evidence (printer, date, what was printed), and the mark and the note go away.

| Feature | Tested on paper | Where it is used |
|---|---|---|
| Native text, buttons and lists in UTF-8 | ✅ Goldensky MTP-II (docs/printers/mtp-ii-58.md) | the measured profile `mtp-ii-58` |
| Raster images, QR (native and raster), codes on the MTP-II | ✅ MTP-II (its native QR: always 5-dot modules, versions 3–7; version 8 and above print `2QR CREAT ERR!`, 13/11 and 16/11) | every profile |
| Feeds after images as white raster rows (safe mode) | ✅ MTP-II, 08/11 | every profile not calibrated with `bobina calibrate feed` |
| `--marks` cut and tear lines | ✅ MTP-II, 08/11 | any profile, when asked |
| Label by label (`--step`): one send per label, the Bluetooth link closed while you tear | ✅ MTP-II, 13/11 (3 labels, 20 s and 60 s idle between them: each whole, above the tear bar) | any print of several labels at a terminal |
| native text through code pages (ESC t) | ⚠ not tested on paper | profiles with `encoding = "codepage"` (most imported profiles) |
| automatic cutter (GS V) where a label ends (not between --compact labels: glued on purpose) | ⚠ not tested on paper | profiles with `cutter = "full"` or `"partial"` |
| native barcodes (GS k) on an imported profile | ⚠ not tested on paper | imported profiles whose printer has barcode commands |
| a drawing in two inks: the lighter ink printed grey (the chessboard of grey text) under the dark one | ⚠ not tested on paper | images read as a drawing with a light fill and a dark ink (`I109` says so; [FORMAT.md §6.5](FORMAT.md)) |
| small white-on-black text made bold (a dot taller in the printer font's look; ESC E under GS B) | ✅ MTP-II, 07/12 (band titles, inverted words, a table's inverted titles and row, an inverted box's small text and a QR in its tile: legible, bold, not closed up) | `.invert` lines and words, band titles, inverted table cells, what an inverted box holds ([guides/white-text.md](guides/white-text.md)) |
| bold drawn a dot wider for a font with no bold at that size (Terminus 12px; F210) | ✅ MTP-II, 07/12 (Terminus 12px drawn bold beside its regular and 14px's own bold: reads as bold, not closed up) | bold text in a raster font whose bold face is no bolder at its size |
| the light grey dots behind table text (style=zebra, .shade on a cell or row) | ✅ MTP-II, 16/11 (four patterns: 2-dot squares every 4 dots chosen; grid strokes of 2 dots) | tables with `style=zebra` or `.shade` ([guides/tables.md](guides/tables.md), [table-cells](guides/table-cells.md)) |
| boxes (::: {.box}): a frame around blocks, its title and grey, printed as one image | ✅ MTP-II, 18/11 (a border title box, a dashed band box with `.shade`: as the preview; on the grey a thin stroke fades, the top bar of a "T": text on `.shade`, prefer bold) | documents with `::: {.box}` ([guides/layout.md](guides/layout.md)) |
| inverted boxes (::: {.box .invert}): one black band, what it holds printed white | ✅ MTP-II, 24/11 (a box with a band title, an inverted logo, a `2x` span and plain text, and a box with a QR in its white tile: as the preview, the QR scanned, the black even; plain small white text prints thin, prefer bold) | documents with `::: {.box .invert}` ([guides/layout.md](guides/layout.md)) |
| grey text (.shade on a paragraph, a ```text block or [words]{.shade}): half its dots, a chessboard | ✅ MTP-II, 07/12 (20px and up read well, 16px faint, 14px barely: F207 below 20px) | text with `.shade` ([guides/grey-text.md](guides/grey-text.md)) |
| box corners (corner=chamfer, round, pill): a frame's diagonal and curved lines | ✅ MTP-II, 07/12 (chamfer, round with a title, pill, a 3-dot chamfer, inverted, dashed and dotted: lines continuous, as the preview) | documents with `::: {.box corner=…}` ([guides/layout.md](guides/layout.md)) |
| columns side by side (:::: {.columns}), each row of them printed as one image | ✅ MTP-II, 18/11 (an NFC-e footer, a QR at 40% beside two lines at its middle, and two text columns, the right one `.right`: as the preview; QR in a column scanned) | documents with `:::: {.columns}` ([guides/layout-columns.md](guides/layout-columns.md)) |
| lines between columns (:::: {.columns rule=solid}, dashed or dotted): one down the middle of each gap | ✅ MTP-II, 07/12 (solid between three columns, dashed beside two lines, across a turned label; a dotted rule beside one line reads as a colon) | documents with `:::: {.columns rule=…}` ([guides/layout-columns.md](guides/layout-columns.md)) |
| turned columns (:::: {.columns orientation=vertical}): a label along the roll, read sideways | ✅ MTP-II, 18/11 (a 100 mm shelf label, its EAN-13 at module 4 with 10-module margins: as the preview, read with the right edge up, the EAN-13 scanned; the first strip that day: at module 2 in a 72 mm label it did not scan, and a box drawn at 75% blurred letters, both changed) |
| Barcode bars 40 dots tall (the shortest a barcode fitted to a turned label gets, `BAR_MIN_DOTS`) | ✅ MTP-II, 18/11 (a standing EAN-13 with `height=40` scanned) | barcodes in turned columns | documents with `:::: {.columns orientation=vertical}` ([guides/layout-columns-turned.md](guides/layout-columns-turned.md)) |
| charts drawn from a table (chart=line, bar, area, sparkline) | ✅ MTP-II, 24/11 (line with `.grid` and dates, two-series bars with a legend, area with negative values, a sparkline in a column: as the preview) | tables with `chart=` ([guides/charts.md](guides/charts.md)) |
| Imported printer profiles as a whole | ⚠ not tested on paper (model facts only) | every profile with `measured = false` |

Have one of these printers? Print `bobina calibrate tear`, `bobina calibrate feed` and a label with accents and a
barcode, and say what came out.

## Payment codes

A payment QR code prints fine on any printer; what needs a test is the **app**: a banking app, wallet or payment
app must read the printed code and show the right receiver and amount. The payloads follow each scheme's
specification and are checked against reference examples, but only the ones below marked ✅ were scanned by the
real app. The others give the note `P302` and read **⚠ not tested in a payment app** in FORMAT §6.3 and
`bobina help pay`. The list lives in `SCHEMES` in `src/bobina/pay.py` (`tested=` with the evidence).

| Scheme | Tested in the app |
|---|---|
| `pix` | ✅ Brazilian banking apps, MTP-II, 05/11 (CPF, e-mail and phone keys) |
| `picpay`, `mercadopago`, `paypal`, `wise`, `revolut` | ✅ each app, MTP-II, 09/11: opened the pay or profile screen |
| `bitcoin` | ✅ a bitcoin wallet, MTP-II, 09/11: address and amount read |
| `upi`, `epc`, `promptpay`, `paynow`, `lightning`, `cashapp`, `venmo` | ⚠ not tested in a payment app (apps used outside Brazil) |
| `other` | ⚠ reprinted as pasted, never checked |

Live somewhere these apps are used? Print `bobina help pay`'s example for your scheme, scan it with your app and
say what it showed.

## Contact codes

A contact code is a plain QR of the network's public link (or a vCard / MeCard), so any phone camera reads it;
what needs a test is the **app**: the link must open the right chat or profile. The links follow each network's
published format (`source=` in `NETWORKS`, `src/bobina/contact.py`), but none was scanned with the real app yet:
each gives the note `P303` and reads **⚠ not tested in the app** in `bobina help contact` and
[contact.md](contact.md). When one is, set `tested=` there with the evidence.

| Networks | Tested in the app |
|---|---|
| `whatsapp`, `telegram`, `signal`, `wechat`, `line`, `viber`, `kakao`, `kik`, `messenger`, `discord` | ⚠ not tested in the app |
| `instagram`, `facebook`, `threads`, `tiktok`, `x`, `youtube`, `linkedin`, `vk`, `snapchat`, `pinterest`, `reddit`, `twitch`, `spotify`, `baidu` | ⚠ not tested in the app |
| `phone`, `sms`, `email`, `vcard`, `mecard` | ⚠ not tested with a phone camera |
