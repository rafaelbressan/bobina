"""Nudges: warnings with a suggestion and the evidence behind them. They never stop a print
(except security errors, and --strict)."""

from __future__ import annotations

from dataclasses import dataclass, field

# code -> (severity, short title, evidence)
CATALOG: dict[str, tuple[str, str, str]] = {
    # B drawing
    "B101": ("warning", "stroke thinner than 2 dots prints broken", "R4-01"),
    "B102": ("note", "free rotation angles look jagged", ""),
    # C charts and data= files
    "C101": ("note", "what a chart drew: its points, series, X spacing, Y ticks and the values read (check only)", ""),
    "C102": ("note", "more chart points than its width can show: neighbours averaged (aggregate=max: the largest)", ""),
    "C103": ("warning", "a chart value is not a number: its row is left out", ""),
    "C104": ("note", "chart dates out of order: drawn in the order written, evenly spaced", ""),
    "C105": ("note", "a chart too small for its labels: fewer or smaller labels", ""),
    "C106": ("warning", "chart= on a table with nothing to draw (no value column, no number): printed as a table", ""),
    "C107": ("note", "repeated chart labels combined into one point (summed; aggregate= says how)", ""),
    "C108": ("warning", "a table title names no column of its data= file (the file's columns are listed)", ""),
    "C109": ("warning", "data= file not found, unreadable or outside the allowed folders: no rows from it", ""),
    "C110": ("note", "rows with a label and no value at a chart's ends are left out (between values: a gap)", ""),
    "C111": ("note", "a line chart of one point: drawn as a mark", ""),
    "C112": ("warning", "more series than a chart has looks: some alike", ""),
    # F fonts / glyphs
    "F301": ("note", "glyph not in the printer font: line printed as an image", "N5"),
    "F302": ("warning", "glyph missing in every available font", ""),
    "F303": ("note", "a size the printer font lacks: its nearest size, or the document drawn in Terminus", "N1"),
    "F304": ("note", "font for another script downloaded (once; used offline from then on)", ""),
    "F305": ("warning", "font for this script not downloaded (off, or no network): letters print as boxes", ""),
    "F306": ("note", "no font for the locale's script (none, or downloads off): English words, its formats", ""),
    "F201": ("warning", "font below its tested minimum size", "F1, F2"),
    "F202": ("warning", "untested font with strokes thinner than 2 dots", "R4-01"),
    "F203": ("warning", "font not found, a bundled font was used", ""),
    "F204": ("warning", "inverted raster text too thin or small", "R2-12"),
    "F205": ("warning", "font size out of range (6 to 400 px), clamped", ""),
    "F206": ("note", "small white-on-black text printed bold: ink fills thin white strokes", ""),
    "F207": ("note", "small grey text may fade: half its dots are left out", ""),
    "F208": ("warning", "characters lose a stroke at this size and print as others ($ as S, a comma as a period)", ""),
    "F209": ("warning", "digits of uneven weight at this size: some print heavier than the others", ""),
    "F210": ("note", "no bold face at this size: bold drawn a dot wider", ""),
    "F211": ("warning", "variable font printed at its default weight: this Pillow cannot choose another", ""),
    # Q codes
    "Q101": ("warning", "QR module too small to scan reliably", "N6, R5-05"),
    "Q102": ("warning", "QR error correction L reads with difficulty", "N6"),
    "Q103": ("warning", "QR wider than the paper", ""),
    "Q104": ("warning", "code wider than the paper", ""),
    "Q105": ("note", "barcode preview is approximate (no encoder for this type)", ""),
    "Q106": ("warning", "barcode type not supported by this printer", "N6"),
    "Q107": ("warning", "barcode type prints but phones struggle to read it", "N6"),
    "Q108": ("warning", "barcode module too thin to scan", "N6"),
    "Q109": ("warning", "content a code cannot hold, or none", ""),
    "Q110": ("warning", "barcode turned vertical to fit the paper", ""),
    "Q111": (
        "warning",
        "payment code not built: an attribute is missing or invalid (left out, the rest prints, exit 9)",
        "",
    ),
    "Q112": (
        "warning",
        "contact code not built: the network or its value is wrong (left out, the rest prints, exit 9)",
        "",
    ),
    "Q113": (
        "note",
        "native QR with fixed modules: this QR printed as an image",
        "",
    ),
    "Q114": ("note", "a code in an inverted box keeps black on white, in a white margin (scanners need it)", ""),
    "Q115": ("warning", "a code in an inverted box without its whole white margin, or white on black", ""),
    "Q116": ("warning", "EAN/UPC check digit wrong: printed right", ""),
    # L layout
    "L101": ("warning", "word longer than the line was split", ""),
    "L102": ("note", "long print", ""),
    "L103": ("warning", "preformatted line longer than the paper was wrapped", ""),
    "L104": ("warning", "rotated block wider than the paper was cropped", ""),
    "L105": ("warning", "nothing printable: every block was skipped", ""),
    "L106": ("note", "table turned vertical to fit the paper (header on the right)", ""),
    "L107": ("warning", "table columns narrowed to fit the paper (widths scaled down, or too many columns)", ""),
    "L108": ("note", "the width each table column got (said by bobina check only)", ""),
    "L109": ("warning", "box title cut (…)", ""),
    "L110": ("note", "a column that did not fit moved to a new row", ""),
    "L111": ("warning", "no room for a box or columns here: what they hold printed without them", ""),
    "L112": ("note", "turned columns too tall for the label: more labels, or a picture drawn smaller", ""),
    "L113": ("note", "rotate=90 on columns turns their picture: orientation=vertical lays them out along the roll", ""),
    "L114": ("warning", "turned columns: a block cut across its lines between two labels (read them together)", ""),
    "L115": ("note", "an empty box: only its frame prints", ""),
    "L118": ("warning", "a width, gap or length= that does not fit: the nearest that fits is used", ""),
    "L119": ("warning", "a number wider than its line printed a size smaller: a number is never cut", ""),
    # I images
    "I101": ("warning", "image not found or unreadable", ""),
    "I102": ("note", "image downscaled to the paper width", ""),
    "I103": ("warning", "network image skipped: fetching reveals the print and could reach your network", ""),
    "I104": ("note", "image fetched from the network", ""),
    "I105": ("warning", "PDF/SVG support not installed", ""),
    "I107": ("warning", "image path with a space must be written between < >", ""),
    "I106": ("warning", "network source refused (private address, redirect, type or size)", ""),
    "I108": ("warning", "image outside the document folder and image_dirs (--sandbox, MCP)", ""),
    "I109": (
        "note",
        "what an image looks like (drawing or photo) and how it was printed; the other look is one class away",
        "",
    ),
    "I110": ("note", "a turned image prints smaller: its corners need room on the paper", ""),
    "I111": ("warning", "crop= outside the image: cut to the image, or printed uncropped", ""),
    "I112": ("warning", "image longer than a metre of paper", ""),
    "I113": ("warning", "image with no ink: it prints blank paper", ""),
    # E errors: the job stops, nothing prints (exit code in docs/CLI.md)
    "E101": ("error", "command line usage", ""),
    "E102": ("error", "this command takes one document", ""),
    "E103": ("error", "a job option was given twice with different values", ""),
    "E104": ("error", "--then / --compact misuse", ""),
    "E105": ("error", "--last / --again misuse, or nothing printed yet", ""),
    "E106": ("error", "only one part can read stdin", ""),
    "E107": ("error", "a terminal is needed (confirmation or --ask)", ""),
    "E201": ("error", "file not found or unreadable", ""),
    "E202": ("error", "file type not supported as a target", ""),
    "E203": ("error", "image, PDF page or page range not usable", ""),
    "E204": ("error", "network target needs --allow-net", ""),
    "E205": ("error", "nothing to print", ""),
    "E206": ("error", "saved label (library) problem", ""),
    "E207": ("error", "unknown template, profile, font or help topic", ""),
    "E208": ("error", "output file problem (exists, format)", ""),
    "E209": ("error", "a bobina state file is damaged or busy (counters, paper, library, config)", ""),
    "E301": ("error", "data file unreadable or in an unsupported format", ""),
    "E302": ("error", "no data rows (or none match --rows/--where)", ""),
    "E303": ("error", "unknown column or sheet", ""),
    "E304": ("error", "invalid value (--rows, --copies-from, --set, length)", ""),
    "E305": ("error", "job too large (1000 labels, 100 copies)", ""),
    "E401": ("error", "no printer configured or unknown printer", ""),
    "E402": ("error", "printer unreachable", ""),
    "E403": ("error", "printer not ready (paper, cover, error)", ""),
    "E405": ("error", "printer busy: another bobina job kept it too long", ""),
    "E406": ("error", "bobina init found no printer to set up", ""),
    "E501": ("error", "document error", ""),
    "E601": ("error", "no AI found, or an unknown AI name", ""),
    "E602": ("error", "the AI did not answer", ""),
    "E701": ("error", "could not check for a new bobina (no network, or PyPI did not answer)", ""),
    # P printer
    "P101": ("warning", "the paper roll is almost over (estimate)", ""),
    "P102": ("warning", "the print is longer than the paper left on the roll (estimate)", ""),
    "P103": ("warning", "the roll is not as wide as this printer's paper (recorded anyway)", ""),
    "P104": ("note", "the roll length is not set: no estimate of the paper left", ""),
    "P105": ("note", "--compact: the labels print at once, glued, without stopping between them", ""),
    "P106": ("note", "--step: no terminal to wait on, so every label prints at once", ""),
    "P301": ("note", "this job uses a feature not tested on paper yet", ""),
    "P302": ("note", "a payment code nobody has scanned with its app yet", ""),
    "P303": ("note", "a contact code nobody has scanned with its app yet", ""),
    "P201": ("warning", "raw bytes bypass every check and are not previewed", ""),
    "P401": ("note", "Bluetooth or USB printers cannot be looked for on this machine (the message says why)", ""),
    "P402": ("note", "the printer's name does not settle the profile (no match, or several widths): one was taken", ""),
    "P403": ("warning", "a USB printer this user cannot write to", ""),
    "P404": ("warning", "a printer in config.toml names a profile bobina does not know", ""),
    # M markup / templates
    "M101": ("warning", "unknown attribute", ""),
    "M102": ("note", "unknown block type, printed as preformatted text", ""),
    "M103": ("note", "attribute not implemented yet (ignored)", ""),
    "M104": ("note", "a {…} after a table's title row: GitHub and Obsidian show that table as text", ""),
    "M105": ("warning", "a ::: block is never closed", ""),
    "M106": ("note", "four or more asterisks printed as asterisks, not bold (literal_asterisks)", ""),
    "M107": ("note", "***text*** read as bold italic: the asterisks do not print", ""),
    "M108": ("note", "a long line of = or - right under text made it a title (the line does not print)", ""),
    "M109": ("warning", "a table row with more cells than its title row: the extra cells are left out", ""),
    "M120": ("note", "field rendered as Markdown", ""),
    "M121": ("warning", "raw block removed from a variable", ""),
    "M122": ("warning", "image removed (not the author's value)", ""),
    "M123": ("warning", "code block, ::: or link definition removed (not the author's value)", ""),
    "M124": ("warning", "reserved characters removed", ""),
    "M130": ("warning", "undefined variable printed as empty", ""),
    "M131": ("warning", "required template field is empty", ""),
    "M140": ("warning", "counter passed its stop value", ""),
    "M150": ("warning", "data rows without a match in the joined source", ""),
    "M151": ("warning", "the joined source repeats a key (first row used)", ""),
    "M152": ("warning", "a column exists in two sources; the bare name uses the main one", ""),
    "M153": ("warning", "data values lost: extra fields in a row, or values under an empty header", ""),
    "M154": ("warning", "the data header repeats a column name (the last one is used)", ""),
    "M155": ("note", "a data source was renamed because a column has its name", ""),
    "M156": ("note", "an option has no effect here (--sheet on a CSV, --repeat with --data)", ""),
    "M157": ("warning", "--set replaces a data column of the same name in every row", ""),
    "M158": ("note", "data columns renamed to names usable in {{ }} (Product Name → product_name)", ""),
    "M159": ("warning", "two data columns would get the same usable name; the first keeps it", ""),
    "M160": ("note", "Excel formula cells without a saved value print empty", ""),
    "M161": ("warning", "no icon with that :name: (printed as written)", ""),
    "M201": ("warning", "date pattern looks like Moment.js", ""),
    "M202": ("warning", "a value is not a number, or a date moved out of the calendar (printed as it is)", ""),
    "M203": ("note", "this machine's locale, from its time zone, saved in config.toml (said once)", ""),
    "M204": ("note", "no locale for this machine: dates, numbers and money in English", ""),
    "M205": ("warning", "the document's locale: is not a locale bobina knows (the machine's is used)", ""),
    "M310": ("error", "templates cannot read files", ""),
    "M311": ("error", "unsafe template operation", ""),
    "M312": ("error", "a variable cannot choose a file path", ""),
    "M313": ("error", "template limit exceeded", ""),
    "M314": ("error", "variables cannot be used inside raw blocks", ""),
    "M315": ("error", "template path outside the allowed folders", ""),
}


@dataclass
class Nudge:
    code: str
    message: str
    line: int | None = None
    suggestion: str = ""
    evidence: str = ""
    severity: str = field(default="")
    source: str = ""  # in a multi-part job: "part 2 (jar.bob.md)"
    part: int | None = None  # the same, for programs: 2
    file: str = ""  # … and "jar.bob.md"

    def __post_init__(self):
        sev, _title, ev = CATALOG.get(self.code, ("warning", "", ""))
        self.severity = self.severity or sev
        self.evidence = self.evidence or ev

    def format(self) -> str:
        hint = self.suggestion + (f"  (evidence: {self.evidence})" if self.evidence else "")
        return problem_line(self.severity, self.code, self.source, self.line, self.message, hint)

    def as_dict(self) -> dict:
        return {
            "schema": "bobina.problem/1",
            "code": self.code,
            "severity": self.severity,
            "line": self.line,
            "message": self.message,
            "suggestion": self.suggestion,
            "evidence": self.evidence,
            **({"source": self.source, "part": self.part, "file": self.file} if self.source else {}),
        }


CHECK_ONLY = frozenset({"L108", "C101"})  # notes only bobina check says: Nudges keeps them apart (Nudges.check_only)

MARK = {"error": "✗", "warning": "!", "note": "·"}


def problem_line(severity: str, code: str, source: str, line: int | None, message: str, hint: str = "") -> str:
    """The one format for every problem bobina reports (errors, warnings, notes), in every command:

    ! warning [I101] part 3 (photo.bob.md), line 3: image 'missing.png' not found
              → paths are relative to the document
    """
    where = ", ".join(x for x in (source, f"line {line}" if line else "") if x)
    head = (
        f"{MARK.get(severity, '·')} {severity:<7} " + (f"[{code}] " if code else "") + (f"{where}: " if where else "")
    )
    out = head + message
    if hint:
        out += "\n" + " " * 12 + "→ " + hint
    return out


def problems_header(errors: int, warnings: int, notes: int, printed: str) -> str:
    bits = [
        f"{n} {w}{'s' if n != 1 else ''}" for n, w in ((errors, "error"), (warnings, "warning"), (notes, "note")) if n
    ]
    return ", ".join(bits) + (f" — {printed}" if printed else "")


def not_a_value(key: str, given, then: str) -> str:
    """The message of an attribute given a value it does not take: what was written, and what prints instead (the
    suggestion lists the values it takes). One wording, so a reader never meets a bare 'valign=up'."""
    return f"{key}={given} is not a value it takes: {then}"


class Nudges(list):
    """The problems of a job. The notes only bobina check says (CHECK_ONLY) are kept apart, in check_only, where
    they are made: whatever lists or shows the problems never sees them, unless it asks (Result.visible_nudges)."""

    def __init__(self, *args):
        super().__init__(*args)
        self.check_only: list[Nudge] = []

    def add(self, code: str, message: str, line: int | None = None, suggestion: str = "", evidence: str = ""):
        n = Nudge(code, message, line, suggestion, evidence)
        into = self.check_only if code in CHECK_ONLY else self
        if not any(x.code == n.code and x.line == n.line and x.message == n.message for x in into):
            into.append(n)
        return n

    def filtered(self, allow: set[str]) -> list[Nudge]:
        return [n for n in self if n.code not in allow or n.severity == "error"]


class SecurityError(Exception):
    def __init__(self, code: str, message: str, line: int | None = None):
        super().__init__(message)
        self.nudge = Nudge(code, message, line)
