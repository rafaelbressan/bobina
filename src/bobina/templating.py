"""Front matter + Jinja (sandboxed) + CLDR filters + persistent counters.

Safety model (FORMAT.md §7): every `{{ expression }}` becomes a *placeholder* before Markdown is
parsed and is substituted back as literal text afterwards. Data therefore never changes the
document structure, is never evaluated again, and cannot produce raw printer bytes.
`| markdown` is the explicit opt-in to interpret a value as Markdown (raw blocks still removed).
"""

from __future__ import annotations

import bisect
import calendar
import contextlib
import contextvars
import decimal
import functools
import math
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from datetime import time as dtime
from typing import NamedTuple
from zoneinfo import ZoneInfo

import yaml
from babel import Locale
from babel import dates as bdates
from babel import numbers as bnumbers
from jinja2 import ChainableUndefined, TemplateSyntaxError, Undefined, UndefinedError, nodes, pass_context
from jinja2.compiler import CodeGenerator
from jinja2.exceptions import SecurityError as JinjaSecurityError
from jinja2.runtime import LoopContext
from jinja2.sandbox import ImmutableSandboxedEnvironment
from jinja2.utils import Namespace
from markupsafe import Markup

from . import paths
from .nudges import Nudges, SecurityError, not_a_value

PH_OPEN, PH_CLOSE = "", ""
PH_RE = re.compile(PH_OPEN + r"(\d+)" + PH_CLOSE)
PH_SPLIT = re.compile(PH_OPEN + r"(\d*)" + PH_CLOSE)  # a placeholder, or the shell of one (no number)
PH_KEEP = re.compile("(" + PH_OPEN + r"\d+" + PH_CLOSE + ")")
MAX_ITER = 2000  # loop steps: every {% for %} step, range() step, number taken
MAX_OUTPUT = 2_000_000  # characters
MAX_SECONDS = 10  # one render (a label of a batch, a document): a usual one takes milliseconds
RESERVED = {
    "bob",
    "spacing",
    "profile",
    "locale",
    "lang",  # alias of locale (a natural guess)
    "timezone",
    "fonts",
    "size",
    "align",
    "image",
    "tasks",
    "literal_asterisks",
    "counters",
    "allow",
    "template",
    "fields",
    "labels",
}


class Tainted(str):
    """A value that came from outside the document (--data, --set). String operations keep the mark, so a
    filter or a method (`p | lower`, `p.strip()`, `p[1:]`) cannot launder data into an image path."""

    def __getattribute__(self, name):
        attr = super().__getattribute__(name)
        if name in _STR_METHODS:

            def kept(*a, **k):
                return carry(attr(*a, **k), (self, *a, *k.values()))

            return kept
        return attr

    def __add__(self, other):
        return Tainted(str.__add__(self, other))

    def __radd__(self, other):
        return Tainted(str(other) + str.__str__(self))

    def __getitem__(self, key):
        return Tainted(str.__getitem__(self, key))

    def __mod__(self, other):
        return Tainted(str.__mod__(self, other))

    def __rmod__(self, other):  # '%s' % d
        return Tainted(str(other) % str.__str__(self)) if isinstance(other, str) else NotImplemented

    def __mul__(self, n):
        return Tainted(str.__mul__(self, n))

    __rmul__ = __mul__

    def __iter__(self):  # {% for c in d %}, d|list, d|map(...): each letter is data too
        return (Tainted(c) for c in str.__str__(self))


_STR_METHODS = {
    "capitalize", "casefold", "center", "expandtabs", "join", "ljust", "lower", "lstrip",
    "partition", "removeprefix", "removesuffix", "replace", "rjust", "rpartition", "rsplit", "rstrip", "split",
    "splitlines", "strip", "swapcase", "title", "translate", "upper", "zfill",
}  # fmt: skip


def taint(value):
    """Marks a result derived from data: strings become Tainted (an MdSafe too: data in it is no longer the
    author's Markdown), lists/tuples element by element."""
    if isinstance(value, Tainted):
        return value
    if isinstance(value, str):
        return Tainted(value)
    if isinstance(value, (list, tuple)):
        return type(value)(taint(v) for v in value)
    return value


_SCRUBBED: contextvars.ContextVar[list] = contextvars.ContextVar("bobina_scrubbed")  # the render's: M124


def _scrubbed(value):
    """A string without bobina's reserved characters: only finalize makes placeholders, so none an expression gives
    is real (|striptags of an entity, '%c' % 57344…). Said once per job (M124)."""
    if isinstance(value, str):
        if not RESERVED_CHARS.search(value):
            return value
        flag = _SCRUBBED.get(None)
        if flag is not None:
            flag.append(True)
        out = RESERVED_CHARS.sub("", PH_RE.sub("", str.__str__(value)))  # a placeholder whole, never its number
        return Tainted(out) if isinstance(value, Tainted) else Trusted(out) if isinstance(value, Trusted) else out
    if isinstance(value, (list, tuple)):
        return type(value)(_scrubbed(v) for v in value)
    return value


def _same(result, inputs) -> bool:
    """The result is one of the inputs, or an item of one, unchanged (default, first, last, x[0])."""
    for x in inputs:
        if result is x:
            return True
        items = x if isinstance(x, (list, tuple)) else x.values() if isinstance(x, dict) else ()
        if any(result is y for y in items):
            return True
    return False


def carry(result, inputs) -> object:
    """What an operation on values gives: never a reserved character; the author's own text stays Trusted only
    when it comes out unchanged (|default, |first), never when an operation made a new string ('{}'.format(…));
    a result from data is data (Tainted)."""
    if isinstance(result, (Trusted, MdSafe, Default, TaintedDefault)) and not _same(result, inputs):
        result = str.__str__(result)  # '{}'.format(literal): Jinja gives back the type of the format string
    result = _scrubbed(result)
    return taint(result) if any(_has_taint(x) for x in inputs) else result


PLAIN_TYPES = (str, bytes, int, float, complex, bool, type(None), Undefined, date, dtime, timedelta, decimal.Decimal,
               range)  # fmt: skip
VIEWS = (type({}.keys()), type({}.values()), type({}.items()))


def _has_taint(x, seen: set | None = None, depth: int = 0) -> bool:
    """Data, or something that may hold data: fails closed. Strings, numbers, dates and times, Decimal, ranges and
    bobina's counters are what they are; lists, tuples, sets, dicts (keys too), dict views and namespaces are looked
    into (a cycle or more than 64 levels: data); anything else (a loop, a template reference, a generator, an
    object) is counted as data, so what the template makes from it is data too."""
    if isinstance(x, Tainted):
        return True
    if isinstance(x, (PLAIN_TYPES, SafeRange, Seq, Counter)) or (callable(x) and not isinstance(x, LoopContext)):
        return False
    seen = set() if seen is None else seen
    if id(x) in seen or depth > 64:
        return True
    seen.add(id(x))
    if isinstance(x, Namespace):  # namespace(): what it holds
        x = dict(x._Namespace__attrs)
    if isinstance(x, dict):
        return any(_has_taint(k, seen, depth + 1) or _has_taint(v, seen, depth + 1) for k, v in x.items())
    if isinstance(x, (list, tuple, set, frozenset, *VIEWS)):
        return any(_has_taint(v, seen, depth + 1) for v in x)
    return True


def _data_texts(x) -> list[str]:
    if isinstance(x, Tainted):
        return [str.__str__(x)]
    if isinstance(x, dict):
        return [t for v in x.values() for t in _data_texts(v)]
    if isinstance(x, (list, tuple)):
        return [t for v in x for t in _data_texts(v)]
    return []


def keep_taint(f):
    """Wraps a Jinja filter: if any argument is data, the result is data too."""
    import functools

    skip = 1 if getattr(f, "jinja_pass_arg", None) else 0  # the environment, eval context or context it is handed

    @functools.wraps(f)  # keeps jinja_pass_arg (filters that receive the environment or the context)
    def wrapper(*a, **k):
        return carry(f(*a, **k), (*a[skip:], *k.values()))

    return wrapper


class MdSafe(str):
    """A value explicitly marked to be interpreted as Markdown."""


class Trusted(str):
    """The author's own text: a front matter value (the document's or its template's), a template field's default,
    a label. Only these get all of Markdown from | markdown. Anything computed from them (~, a filter, a method) is a
    plain str again, so it is not: trust is never inferred, it is only given here (render)."""


class Default(str):
    """A template field's default with {{ }}: its text (values resolved) for expressions, so `k | upper` and
    `k == 'Bob!'` work; _source (private: the sandbox hides it), the author's text with every value a
    placeholder, for the document (finalize). Never a value's text pasted into the author's Markdown."""

    _source: str | None = None
    _field = ""  # its field's name (M121)


class TaintedDefault(Tainted):
    """The same, with data among its values: expressions on it give data."""

    _source: str | None = None
    _field = ""


AUTHOR_OPEN, AUTHOR_CLOSE = "\ue002", "\ue003"  # where the author's Markdown goes into the document
AUTHOR_MARK = re.compile(AUTHOR_OPEN + r"(\d*)" + AUTHOR_OPEN + "|[" + AUTHOR_OPEN + AUTHOR_CLOSE + "]")


class Authored(NamedTuple):
    """The author's Markdown in the document: what M121 says for it, its first and last lines (0-based)."""

    why: str
    first: int
    last: int


def author_lines(text: str, said: list[str]) -> tuple[str, dict[int, Authored]]:
    """The document without the marks finalize put around the author's Markdown (a | markdown value, a field's
    default), and the lines that Markdown is on (0-based, as markdown-it counts them): the parser drops a raw
    block that opens on one of them (M121, said[i] for the mark's number). A mark never closed runs to the end."""
    if AUTHOR_OPEN not in text and AUTHOR_CLOSE not in text:
        return text, {}
    out, spans, open_, pos, size = [], [], [], 0, 0
    for m in AUTHOR_MARK.finditer(text):
        out.append(text[pos : m.start()])
        size += m.start() - pos
        pos = m.end()
        if m.group(1):
            open_.append((size, int(m.group(1))))
        elif m.group(0) == AUTHOR_CLOSE and open_:
            start, i = open_.pop()
            spans.append((start, size, i))
    out.append(text[pos:])
    clean = "".join(out)
    spans += [(start, len(clean), i) for start, i in open_]
    breaks = [m.end() for m in re.finditer(r"\r\n?|\n", clean)]
    lines: dict[int, Authored] = {}
    for start, end, i in sorted(spans):
        if end > start and i < len(said):  # an empty value brings no Markdown
            first, last = bisect.bisect_right(breaks, start), bisect.bisect_right(breaks, end - 1)
            for n in range(first, last + 1):
                lines.setdefault(n, Authored(said[i], first, last))
    return clean, lines


class MdData(str):
    """A value to render as Markdown that is not the author's own ({{ value | markdown }} on data, on a computed
    string, a literal, a number…). It never enters the document's source: like any value it is a placeholder there,
    and once the document is parsed the parser splices in the value parsed alone, with text markup only
    (parser.data_blocks)."""


class TaintedMd(Tainted):
    """The same for a --data/--set value: still data for the other rules (paths, raw blocks)."""


def trust(v):
    """The author's values marked Trusted: strings, and those inside lists and dicts (keys too)."""
    if isinstance(v, str) and not isinstance(v, (Tainted, MdSafe)):
        return Trusted(v)
    if isinstance(v, dict):
        return {trust(k): trust(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return type(v)(trust(x) for x in v)
    return v


RESERVED_CHARS = re.compile("[\ue000-\ue004]")  # bobina's own marks (PH_OPEN, PH_CLOSE, parser.ATTR_GUARD…); icons
# use another area (icons.PUA, Supplementary Private Use Area-B), untouched


def clean_data(fields: dict | None, nudges: Nudges) -> dict | None:
    """The data of a job (--data rows, --set, --ask answers, MCP and chat fields, joined sources; keys too) without
    the characters bobina reserves for its own marks: a value can then never point at another value's text (a
    placeholder). Said once (M124) when some were there; the same container when nothing changed. In NFC, as the
    document is (split_front_matter)."""

    found = False

    def clean(v):  # one walk; a container is copied only when something in it changed
        nonlocal found
        if isinstance(v, str):
            out = unicodedata.normalize("NFC", str.__str__(v))  # a combining accent joins its letter (é)
            if RESERVED_CHARS.search(out):
                found = True
                out = RESERVED_CHARS.sub("", out)
            if out == v:
                return v
            return Tainted(out) if isinstance(v, Tainted) else out
        if isinstance(v, dict):
            pairs = [(clean(k), clean(x)) for k, x in v.items()]
            same = all(a is k and b is x for (a, b), (k, x) in zip(pairs, v.items(), strict=True))
            return v if same else dict(pairs)
        if isinstance(v, (list, tuple)):
            items = [clean(x) for x in v]
            return v if all(a is x for a, x in zip(items, v, strict=True)) else type(v)(items)
        return v

    out = clean(fields) if fields else fields
    if found:
        nudges.add(
            "M124",
            "characters bobina reserves for its own marks were removed from a --data/--set value",
            suggestion="nothing to fix: they are private-use characters (U+E000 to U+E004) no text needs",
        )
    return out


@dataclass
class Value:
    text: str
    tainted: bool = False
    markdown: bool = False  # to splice as Markdown after parsing (MdData, TaintedMd); its text is as given
    trusted: bool = False  # the author's own (Trusted): a fence's kind may come from it


@dataclass
class Rendered:
    text: str
    values: list[Value]
    counters: CounterStore
    data: list[str] = field(default_factory=list)  # every --data/--set value given to this render
    authored: dict[int, Authored] = field(default_factory=dict)  # lines of the author's Markdown (author_lines)

    def resolve(self, s: str) -> str:
        """`s` with its placeholders as their values' text (a value holds none: finalize scrubs it); one that is no
        value (out of range) is dropped, and no reserved character is left."""
        from . import icons

        def value(m):  # a value never brings an icon, even typed in
            i = int(m.group(1))
            return icons.strip(self.values[i].text) if i < len(self.values) else ""

        return RESERVED_CHARS.sub("", PH_RE.sub(value, s)) if PH_OPEN in s else s

    def tainted_in(self, s: str) -> bool:
        seen = {i for i in PH_RE.findall(s) if int(i) < len(self.values)}
        if any(self.values[int(i)].tainted for i in seen):
            return True
        # last line of defence: a data value that reached the text some other way ('img/' ~ p joins plain strings)
        if not seen:
            return False
        resolved = PH_RE.sub(lambda m: self.values[int(m.group(1))].text, s).casefold()
        texts = [v.text for v in self.values if v.tainted] + self.data
        return any(len(t) >= 3 and t.casefold() in resolved for t in texts)


# ---------------------------------------------------------------- front matter

FM_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|\Z)", re.S)


def front_matter_lines(text: str) -> dict[str, int]:
    """The line each top-level key of the document's front matter is written on (problems are said there)."""
    m = FM_RE.match(text)
    if not m:
        return {}
    out: dict[str, int] = {}
    for n, line in enumerate(m.group(0).split("\n"), start=1):
        key = re.match(r"([A-Za-z_][\w-]*)\s*:", line)
        if key:
            out.setdefault(key.group(1), n)
    return out


def split_front_matter(text: str) -> tuple[dict, str, int]:
    """Returns (meta, body, number of lines taken by the front matter), both in NFC: an accent written as a
    combining mark (Cafe + U+0301) joins its letter (é), as the printer's code pages and the fonts have it."""
    text = unicodedata.normalize("NFC", text)
    m = FM_RE.match(text)
    if not m:
        return {}, text, 0
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as e:
        raise ValueError(f"front matter is not valid YAML: {e}") from e
    if not isinstance(meta, dict):
        raise ValueError("front matter must be a mapping (key: value)")
    return meta, text[m.end() :], m.group(0).count("\n")


# ---------------------------------------------------------------- counters

FMT_RE = re.compile(r"^[^{}]*\{(?::([^{}]*))?\}[^{}]*$")  # one {} or {:spec}; its numbers: width and precision


def letters(n: int) -> str:
    s = ""
    n = int(n)
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


COUNTER_KEYS = ("start", "step", "stop", "wrap", "format", "style")
COUNTER_STYLES = {"letters": "A, B …", "hex": "FF"}
COUNTER_NUMBERS = {  # key: (what it counts with when the value is not a whole number, the hint)
    "start": (1, "1, the default", "a whole number: start: 100"),
    "step": (1, "1, the default", "a whole number other than 0: step: 1, or step: -1 to count down"),
    "stop": (None, "no stop", "a whole number: stop: 99"),
}


def whole(v) -> int | None:
    """A counter's number as YAML gives it (5, "5", 5.0), or None when it is not a whole number (true is not 1)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str) and re.fullmatch(r"\s*[+-]?\d{1,18}\s*", v):
        return int(v)
    return None


def counter_settings(name: str, c, nudges: Nudges) -> dict:
    """A counter's settings as it counts with them. What it cannot take is said (M101) and left at its default: an
    unknown key, a number that is not one, step 0, a style it does not have, format= beside style=."""
    import difflib

    if c is None:  # ticket: with nothing under it: the defaults
        return {}
    if not isinstance(c, dict):
        hint = f"{name}: {{ start: {c} }}" if whole(c) is not None else f"{name}: {{ start: 1, step: 1 }}"
        nudges.add("M101", f"counter '{name}': {c!r} is not its settings (ignored)", None, hint)
        return {}
    out = dict(c)
    for k in c:
        if k not in COUNTER_KEYS:
            near = difflib.get_close_matches(str(k), COUNTER_KEYS, n=1)
            hint = f"did you mean {near[0]}?" if near else f"a counter takes {', '.join(COUNTER_KEYS)}"
            nudges.add("M101", f"counter '{name}': unknown key '{k}' (ignored)", None, hint)
            out.pop(k)
    for k, (default, then, hint) in COUNTER_NUMBERS.items():
        if k not in c:
            continue
        v = whole(c[k])
        if v is None or (k == "step" and v == 0):
            nudges.add("M101", f"counter '{name}': {not_a_value(k, c[k], then)}", None, hint)
            out.pop(k) if default is None else out.update({k: default})
        else:
            out[k] = v
    style = c.get("style")
    if style is not None and (not isinstance(style, str) or style not in COUNTER_STYLES):
        nudges.add("M101", f"counter '{name}': {not_a_value('style', style, 'digits, the default')}", None,
                   "style: " + " or ".join(f"{k} ({v})" for k, v in COUNTER_STYLES.items()))  # fmt: skip
        out.pop("style")
    elif style is not None and "format" in c:
        nudges.add("M101", f"counter '{name}': format= does nothing with style: {style}", None,
                   f"keep one: style: {style}, or format: \"A-{{:03}}\" for digits")  # fmt: skip
    return out


class CounterConflict(ValueError):
    """Two parts of one job declare the same counter differently (E304)."""

    code = "E304"


class CounterStore:
    """The values of {{ seq.NAME }}.

    Preview, check and dry runs only look (reserve=False): values come from a snapshot of counters.json and
    nothing is written. A print reserves (reserve=True, decided 07/11): each value is taken under the file lock
    and counters.json moves on at once, so two prints at the same time never get the same number. A job that is
    not printed gives its numbers back (release) when no other job took numbers after it; otherwise they stay
    skipped. Numbers never repeat; a cancelled job may leave a gap."""

    def __init__(self, decl: dict | None, nudges: Nudges, path=None, reserve: bool = False):
        from . import fileio

        self.path = path or paths.state_dir() / "counters.json"
        self.decl = {}
        self.settings: dict[str, dict] = {}  # each counter's settings as it counts with them (counter_settings)
        self.nudges = nudges
        self.declare(decl)
        self.reserve = reserve
        self.state = fileio.read_json(self.path, {})  # a damaged file is an error: never restart the numbering
        self.used: dict[str, list[int]] = {}
        self._before: dict[str, object] = {}  # reserve mode: the file's value before this job's first number
        self._wrote: dict[str, int] = {}  # the value this job left in the file
        self._contiguous: dict[str, bool] = {}  # no other job took numbers between this job's reservations
        self._row: object = None  # --per-row: the data row whose documents share their numbers (share_row)
        self._row_values: dict[str, list[int]] = {}
        self._row_read: dict[str, int] = {}
        self.done = False

    def share_row(self, row) -> None:
        """--per-row: the next document belongs to data row `row`, and the documents of one row read the same
        numbers, in the order they ask for them (pote #1, tampa #1), as copies of a row repeat its number. A new
        row takes new numbers; None stops sharing."""
        if row != self._row:
            self._row, self._row_values = row, {}
        self._row_read = {}

    def declare(self, decl: dict | None) -> None:
        """A later part of the job (--then) brings its own counters: add them. The same counter declared
        differently by two parts is an error: one strip cannot number the same counter two ways. What a counter
        cannot take is said to the part that declares it (counter_settings)."""
        if decl is not None and not isinstance(decl, dict):
            raise ValueError(f"counters: must be a mapping (name: {{start: 1}}), got {type(decl).__name__}")
        for name, c in (decl or {}).items():
            if name in self.decl and self.decl[name] != c:
                raise CounterConflict(
                    f"counter '{name}' is declared differently in two parts: {self.decl[name]} and {c}"
                )
            self.decl[name] = c
            self.settings[name] = counter_settings(name, c, self.nudges)

    def cfg(self, name: str) -> dict:
        return self.settings.get(name, {})

    def _series(self, name: str, cur: int, n: int) -> tuple[list[int], int]:
        """n values starting at `cur` (the counter's next value) and the next value after them."""
        c = self.cfg(name)
        start, step = c.get("start", 1), c.get("step", 1)
        stop, wrap = c.get("stop"), bool(c.get("wrap", False))

        def past(v):
            return stop is not None and ((step > 0 and v > int(stop)) or (step < 0 and v < int(stop)))

        out, v = [], cur
        for _ in range(n):
            if past(v):
                if wrap:
                    v = start
                else:
                    self.nudges.add(
                        "M140",
                        f"counter '{name}' passed stop={stop} (value {v})",
                        suggestion="raise stop, set wrap: true, or bobina seq reset",
                    )
            out.append(v)
            v += step
        if wrap and past(v):
            v = start
        return out, v

    def _next_values(self, name: str, n: int) -> list[int]:
        if self._row is None:
            return self._take(name, n)
        shared = self._row_values.setdefault(name, [])  # what an earlier document of this row took
        at = self._row_read.get(name, 0)
        out = shared[at : at + n]
        if len(out) < n:  # this document asks more than the ones before it: new numbers, shared from now on
            new = self._take(name, n - len(out))
            shared += new
            out += new
        self._row_read[name] = at + n
        return out

    def _take(self, name: str, n: int) -> list[int]:
        start = int(self.cfg(name).get("start", 1))
        used = self.used.setdefault(name, [])
        if not self.reserve:
            if used:
                _, cur = self._series(name, used[-1], 1)
            else:
                cur = self.state.get(name, start)
            out, _ = self._series(name, cur, n)
            used += out
            return out
        from . import fileio

        def take(state):
            cur = state.get(name, start)
            if name not in self._before:
                self._before[name] = state.get(name, None)
                self._contiguous[name] = True
            elif cur != self._wrote.get(name):
                self._contiguous[name] = False  # another print took numbers in between
            out, nxt = self._series(name, cur, n)
            state[name] = nxt
            self._wrote[name] = nxt
            return out

        out = fileio.locked_update(self.path, take, durable=False)  # commit() makes it durable
        used += out
        return out

    def fmt(self, name: str, v: int) -> str:
        c = self.cfg(name)
        if c.get("style") == "letters":  # counter_settings left only a style it has
            return letters(v)
        if c.get("style") == "hex":
            return format(v, "X")
        f = c.get("format")
        if f:
            m = FMT_RE.match(str(f))
            if not m:
                raise SecurityError(
                    "M311",
                    f'counter format \'{f}\' must contain exactly one {{}} or {{:spec}}, e.g. "{{}}" or "A-{{:03}}"',
                )
            sizes = [n.lstrip("0") or "0" for n in re.findall(r"\d+", m[1] or "")]  # 0005 is 5, however many zeros
            if any(len(n) > len(str(MAX_OUTPUT)) or int(n) > MAX_OUTPUT for n in sizes):
                raise SecurityError(  # measured before it is built, as a printf format is (check_format)
                    "M313",
                    f"counter format '{f}' asks for a field wider than {MAX_OUTPUT // 1_000_000} MB",
                )
            return str(f).format(v)
        return str(v)

    def reserved(self) -> dict[str, list[str]]:
        return {k: [self.fmt(k, v) for v in vs] for k, vs in self.used.items() if vs}

    def commit(self):
        """The job was printed: its numbers are spent. In reserve mode they already are; the file is synced."""
        from . import fileio

        if self.done or not any(self.used.values()):
            self.done = True
            return
        if self.reserve:
            fileio.fsync_file(self.path)
        else:  # a print path that did not reserve: move the counters on now, relative to the file as it is

            def advance(state):
                for name, vs in self.used.items():
                    if vs:
                        start = int(self.cfg(name).get("start", 1))
                        _, state[name] = self._series(name, state.get(name, start), len(vs))

            fileio.locked_update(self.path, advance)
        self.done = True

    def marks(self) -> dict[str, int]:
        """How many values of each counter this job has taken so far (a label's mark: what it and the labels
        before it used)."""
        return {k: len(vs) for k, vs in self.used.items()}

    def keep(self, counts: dict[str, int]):
        """Part of the job printed (bobina stopped between labels): the first counts[name] values of each counter
        are spent, the others go back when no other print took numbers after them (as release does)."""
        from . import fileio

        if self.done:
            return
        if not self.reserve:  # nothing was taken yet: move the counters on by what printed only

            def advance(state):
                for name, vs in self.used.items():
                    n = min(len(vs), counts.get(name, 0))
                    if n:
                        start = int(self.cfg(name).get("start", 1))
                        _, state[name] = self._series(name, state.get(name, start), n)

            if any(counts.get(k, 0) for k in self.used):
                fileio.locked_update(self.path, advance)
            self.done = True
            return
        back = {k: counts.get(k, 0) for k, vs in self.used.items() if vs and counts.get(k, 0) < len(vs)}
        if not back:
            self.commit()
            return

        def give_back(state):
            for name, n in back.items():
                if not (self._contiguous.get(name) and state.get(name) == self._wrote.get(name)):
                    continue  # another print took numbers after these: they stay skipped
                if n:
                    _, state[name] = self._series(name, self.used[name][n - 1], 1)
                elif self._before.get(name) is None:
                    state.pop(name, None)
                else:
                    state[name] = self._before[name]

        fileio.locked_update(self.path, give_back)
        self.done = True

    def release(self):
        """The job was not printed: give the numbers back if no other print took numbers after them."""
        self.keep({})


class Budget:
    """n steps (loop iterations) and, with seconds, a deadline for the whole render: a loop of
    filters over long values spends few steps but can still take minutes."""

    def __init__(self, n=MAX_ITER, what="loop iterations", seconds: float | None = None):
        self.n, self.limit, self.what = n, n, what
        self.seconds = seconds
        self.deadline = time.monotonic() + seconds if seconds else None

    def spend(self, k=1):
        self.n -= k
        if self.n < 0:
            raise SecurityError("M313", f"more than {self.limit} {self.what}")
        self.tick()

    def tick(self):
        if self.deadline is not None and time.monotonic() > self.deadline:
            raise SecurityError("M313", f"the template took more than {self.seconds:g} s to render")

    @contextlib.contextmanager
    def paused(self):
        """Time spent waiting for something else (the counters file of another print) is not the template's."""
        start = time.monotonic()
        try:
            yield
        finally:
            if self.deadline is not None:
                self.deadline += time.monotonic() - start


def too_big(v) -> bool:
    """A value no template needs: longer than the whole output may be (strings, lists, dicts)."""
    return isinstance(v, (str, list, tuple, dict)) and len(v) > MAX_OUTPUT


def _refuse_size():
    raise SecurityError("M313", f"a value grew beyond {MAX_OUTPUT // 1_000_000} MB while rendering")


def check_size(v):
    if too_big(v):
        _refuse_size()
    return v


def check_estimate(n: int) -> None:
    """Refuses an operation whose result would be longer than MAX_OUTPUT, before it is built."""
    if n > MAX_OUTPUT:
        _refuse_size()


MAX_BITS = 100_000  # integers: about 30 000 digits, far beyond any amount, and quick to compute


def check_bits(n: int) -> None:
    if n > MAX_BITS:
        raise SecurityError("M313", "a number too large to compute")


class SafeRange:
    """range() for templates: lazy, and each step taken (a loop, | list, | sum …) spends the loop budget, so
    range(10**9) | length is free and range(10**9) | list stops at the limit."""

    def __init__(self, r: range, budget: Budget):
        self._r, self._budget = r, budget

    def __iter__(self):
        for x in self._r:
            self._budget.spend()
            yield x

    def __reversed__(self):
        return iter(SafeRange(self._r[::-1], self._budget))

    def __len__(self):
        return len(self._r)

    def __contains__(self, x):
        return x in self._r

    def __getitem__(self, k):
        return SafeRange(self._r[k], self._budget) if isinstance(k, slice) else self._r[k]

    def __repr__(self):
        return repr(self._r)


class Taken(list):
    """seq.NAME.take(n): the numbers were paid for when taken, so the first loop over them is free."""

    fresh = True


def _ints(values) -> list[int]:
    return [v for v in values if isinstance(v, int) and not isinstance(v, bool)]


def _strlen(v) -> int:
    return len(v) if isinstance(v, str) else 0


_WIDTH_METHODS = {"center", "ljust", "rjust", "zfill"}
_PRINTF_SIZES = re.compile(r"%(?:\([^)]*\))?[-+ #0]*(\d+|\*)?(?:\.(\d+|\*))?")


def check_format(fmt: str, args=(), kwargs=None) -> None:
    """A printf format (% and |format) cannot ask for a field wider than the output may be: '%100000000d',
    '%*d' % (10**9, 1)."""
    sizes = [n for w, p in _PRINTF_SIZES.findall(fmt) for n in (w, p) if n]
    nums = [int(n) for n in sizes if n != "*"]
    if "*" in sizes:  # the width comes from the arguments
        nums += _ints((*args, *(kwargs or {}).values()))
    if any(n > MAX_OUTPUT for n in nums):
        raise SecurityError("M313", f"a format asks for a field wider than {MAX_OUTPUT // 1_000_000} MB")


def check_widths(args) -> None:
    if any(a > MAX_OUTPUT for a in _ints(args)):
        raise SecurityError("M313", f"a width beyond {MAX_OUTPUT // 1_000_000} MB")


def _textlen(x) -> int:
    """The length str(x) will have, for the items a join puts together (numbers too: range(10**6) | join)."""
    if isinstance(x, str):
        return len(x)
    return len(str(x)) if isinstance(x, (int, float)) else 0


def join_size(sep, items) -> int:
    """The length of sep.join(items). items must be sized: lazy inputs are drawn first (Sandbox.materialized)."""
    sep = sep if isinstance(sep, str) else str(sep or "")
    if isinstance(items, str):
        return len(items) * (len(sep) + 1)
    if isinstance(items, SafeRange):  # its items are numbers: sep between them and their digits
        return len(sep) * max(0, len(items) - 1) + len(items) * len(str(max(abs(items._r.start), abs(items._r.stop))))
    if not hasattr(items, "__len__"):
        return 0
    return len(sep) * max(0, len(items) - 1) + sum(_textlen(x) for x in items)


def replace_size(s, old, new, count=-1) -> int:
    """The length of str(s).replace(old, new, count): the filter turns any value into text first."""
    if not (isinstance(old, str) and isinstance(new, str)):
        return 0
    s = s if isinstance(s, str) else str(s)
    n = s.count(old) if old else len(s) + 1
    if isinstance(count, int) and count >= 0:
        n = min(n, count)
    return len(s) + n * max(0, len(new) - len(old))


def translate_size(s: str, table) -> int:
    """str.translate: each character may become the longest string the table maps to."""
    if not isinstance(table, dict):
        return len(s)
    longest = max([1, *(len(v) for v in table.values() if isinstance(v, str))])
    return len(s) * longest


def expandtabs_size(s: str, tabsize=8) -> int:
    tab = tabsize if isinstance(tabsize, int) and tabsize > 0 else 8
    return len(s) + s.count("\t") * tab


def _lines(s) -> int:
    return str(s).count("\n") + 1


ALLOWED_NODES = frozenset({  # what a template may be made of: anything else is refused before it runs
    "Template", "Output", "TemplateData", "If", "For", "Assign", "With", "Name", "NSRef", "Const", "Tuple", "List",
    "Dict", "Pair", "Keyword", "CondExpr", "Filter", "Test", "Call", "Getitem", "Getattr", "Slice", "Concat",
    "Compare", "Operand", "Add", "Sub", "Mul", "Div", "FloorDiv", "Mod", "Pow", "And", "Or", "Not", "Neg", "Pos",
})  # fmt: skip
REFUSED_HELP = {  # node -> (what it is written as, what to write instead)
    "Macro": ("{% macro %}", "write the text where it goes, or loop over a list with {% for %}"),
    "CallBlock": ("{% call %}", "write the text where it goes, or loop over a list with {% for %}"),
    "FilterBlock": ("{% filter %}", "use the filter inside {{ }}: {{ text | upper }}"),
    "AssignBlock": ("{% set x %}…{% endset %}", "{% set x = … %} with an expression"),
    "Block": ("{% block %}", "template: in the front matter fills a template (FORMAT §8)"),
    "Extends": ("{% extends %}", "template: in the front matter fills a template (FORMAT §8)"),
    "Scope": ("{% autoescape %}", "nothing: values are always printed as text"),
    "EvalContextModifier": ("{% autoescape %}", "nothing: values are always printed as text"),
    "ScopedEvalContextModifier": ("{% autoescape %}", "nothing: values are always printed as text"),
    "ExprStmt": ("{% do %}", "{% set x = … %}"),
    "Break": ("{% break %}", "an {% if %} inside the loop"),
    "Continue": ("{% continue %}", "an {% if %} inside the loop"),
}
FILE_NODES = frozenset({"Include", "Import", "FromImport"})
FORMAT_METHODS = frozenset({"format", "format_map"})  # str.format walks attributes ('{0.__class__}'): refused
FORMAT_REFUSED = "str.format is not allowed in templates: use the |format filter (printf style) or ~"


def allowed(node) -> None:
    """Every construct of a parsed template (the document's, its template's, a field's default) is in
    ALLOWED_NODES, or it is refused before anything runs: M310 for reading files, M311 for the rest. Fails closed:
    a construct a future Jinja adds is refused until it is allowed here."""
    for n in (node, *node.find_all(nodes.Node)):
        kind = type(n).__name__
        line = getattr(n, "lineno", None)
        if kind == "Call" and isinstance(n.node, nodes.Getattr) and n.node.attr in FORMAT_METHODS:
            raise SecurityError("M311", FORMAT_REFUSED, line)
        if kind == "For" and n.recursive:
            raise SecurityError("M311", "recursive loops are not supported yet: loop over each level with {% for %}",
                                line)  # fmt: skip
        if kind in ALLOWED_NODES:
            continue
        if kind in FILE_NODES:
            raise SecurityError("M310", "templates cannot read files (include/import are disabled)", line)
        what, instead = REFUSED_HELP.get(kind, (kind, "if, for, set x = …, with and {{ }} expressions"))
        raise SecurityError("M311", f"{what} is not allowed in templates: {instead}", line)


def running_line(tb) -> int | None:
    """The template's line that was running when a refusal was raised (Jinja gives its frames the template's
    lines); None when it was raised outside the template."""
    line = None
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == "<template>":
            line = tb.tb_lineno
        tb = tb.tb_next
    return line


class _CountingCodeGenerator(CodeGenerator):
    """Compiles templates so that no work escapes bobina's limits: every {% for x in it %} becomes
    {% for x in environment.bobina_loop(it) %}, every `a ~ b` environment.bobina_join((a, b)), and every
    {% set x = v %} checks the size of v. A template cannot reach these names."""

    def visit_Template(self, node, frame=None):
        allowed(node)

        def call(name, arg, lineno):
            return nodes.Call(nodes.EnvironmentAttribute(name), [arg], [], None, None, lineno=lineno)

        for f in node.find_all(nodes.For):
            f.iter = call("bobina_loop", f.iter, f.lineno)
        for a in node.find_all(nodes.Assign):
            a.node = call("bobina_value", a.node, a.lineno)
        super().visit_Template(node, frame)

    def visit_Const(self, node, frame):  # a string written in the template is the author's own (Trusted)
        val = node.as_const(frame.eval_ctx)
        if isinstance(val, str) and not isinstance(val, Markup):
            self.write(f"environment.bobina_literal({val!r})")
        else:
            super().visit_Const(node, frame)

    def _output_child_to_const(self, node, frame, finalize):
        """An expression is never folded at compile time: {{ 'qr' }} is a Trusted literal at run time, like
        {% set k = 'qr' %}. The document's own text (TemplateData) still is: it is the source, not a value."""
        if isinstance(node, nodes.TemplateData):
            return super()._output_child_to_const(node, frame, finalize)
        raise nodes.Impossible()

    def visit_Concat(self, node, frame):  # no constant folding: the result size is checked at render time
        self.write("environment.bobina_join((")
        for arg in node.nodes:
            self.visit(arg, frame)
            self.write(", ")
        self.write("))")


class Sandbox(ImmutableSandboxedEnvironment):
    """Jinja's sandbox plus bobina's limits (FORMAT.md §7, SECURITY.md): every {% for %} step spends a budget,
    every operation ticks the render's deadline, and no operation may build a value longer than the whole output
    may be. Without this a short template could loop forever over a string or allocate
    gigabytes ('a' * 10**10) before any output is counted."""

    intercepted_binops = frozenset({"+", "-", "*", "/", "//", "%", "**"})

    def __init__(self, loops: Budget, **kw):
        super().__init__(**kw)
        self.loops = loops
        self.code_generator_class = _CountingCodeGenerator
        self.concat = self.bobina_concat  # Template.render of a field's default

    def bobina_literal(self, text: str) -> str:
        """A string literal of the template: the author's own text (| markdown gives it all of Markdown)."""
        return Trusted(text)

    def is_safe_attribute(self, obj, attr, value):
        """As Jinja's; no bytes (d.encode().decode() would give back data without its mark) and no str.format or
        format_map, however they are reached (x.format, x | attr('format'), map(attribute='format')): M311."""
        if attr in FORMAT_METHODS and isinstance(obj, str):
            raise SecurityError("M311", FORMAT_REFUSED)
        if attr in ("encode", "decode") and isinstance(obj, (str, bytes, bytearray)):
            return False
        return super().is_safe_attribute(obj, attr, value)

    def wrap_str_format(self, value):
        """Jinja's getattr and getitem hand every attribute here before is_safe_attribute, and would return its own
        formatter for a str.format or format_map: refused instead (M311), whatever kind of str it is bound to."""
        if getattr(value, "__name__", None) in FORMAT_METHODS and isinstance(getattr(value, "__self__", None), str):
            raise SecurityError("M311", FORMAT_REFUSED)
        return None

    def bobina_loop(self, iterable):
        """Wraps the iterable of every {% for %} (see _CountingCodeGenerator)."""
        if isinstance(iterable, SafeRange):
            return iterable  # each step already spends
        if isinstance(iterable, Taken) and iterable.fresh:
            iterable.fresh = False
            return iterable
        return self._spending(iterable)

    def _spending(self, iterable):
        for x in iterable:
            self.loops.spend()
            yield x

    def bobina_value(self, value):
        """{% set x = value %}: reached through call(), which ticks the deadline and checks the size."""
        return value

    def bobina_join(self, parts):
        """a ~ b ~ c: as Jinja's str_join, with its size known before it is joined (call() ticks)."""
        texts = [str(p) for p in parts]
        check_estimate(sum(len(t) for t in texts))
        return carry("".join(texts), parts)  # d ~ "" is still data

    def bobina_concat(self, buffer):
        """The output of a block kept as a value: it stops growing at MAX_OUTPUT, as the document does."""
        out, size = [], 0
        for chunk in buffer:
            size += len(chunk)
            check_estimate(size)
            out.append(chunk)
        return "".join(out)

    def call_binop(self, context, operator, left, right):
        self.loops.tick()
        seq = (str, list, tuple)
        ints = isinstance(left, int) and isinstance(right, int)
        if operator == "*":
            if ints:
                check_bits(left.bit_length() + right.bit_length())
            else:
                n, s = (right, left) if isinstance(left, seq) else (left, right)
                if isinstance(s, seq) and isinstance(n, int):
                    check_estimate(len(s) * n)
        elif operator in ("+", "-"):
            if isinstance(left, seq) and isinstance(right, seq):
                check_estimate(len(left) + len(right))
            elif ints:
                check_bits(max(left.bit_length(), right.bit_length()) + 1)
        elif operator == "**" and isinstance(left, (int, float)) and isinstance(right, (int, float)):
            if abs(left) > 1 and right > 0 and right * math.log2(abs(left)) > MAX_BITS:
                check_bits(MAX_BITS + 1)
        elif operator == "%" and isinstance(left, str):
            check_format(left, right if isinstance(right, tuple) else (right,))
        result = check_size(super().call_binop(context, operator, left, right))
        return carry(result, (left, right))  # '%s' % d, d * 2

    def call(__self, __context, __obj, *args, **kwargs):  # noqa: N805 - Jinja's signature
        __self.loops.tick()
        for a in (*args, *kwargs.values()):
            check_size(a)
        owner, name = getattr(__obj, "__self__", None), getattr(__obj, "__name__", "")
        if isinstance(owner, str):
            if name in _WIDTH_METHODS:
                check_widths((*args, *kwargs.values()))
            elif name == "join" and args:
                args = (__self.materialized(args[0], owner), *args[1:])
                check_estimate(join_size(owner, args[0]))
            elif name == "replace" and len(args) >= 2:
                check_estimate(replace_size(owner, *args[:3]))
            elif name == "translate" and args:
                check_estimate(translate_size(owner, args[0]))
            elif name == "expandtabs":
                check_estimate(expandtabs_size(owner, (*args, *kwargs.values(), 8)[0]))
        result = check_size(__self._bounded(super().call(__context, __obj, *args, **kwargs)))
        if getattr(__obj, "__func__", None) is Sandbox.bobina_value:  # {% set k = v %}: k is v, as it was
            return result
        return carry(result, (owner, *args, *kwargs.values()))  # a method called with data: what it makes is data

    def materialized(self, items, sep=None):
        """A lazy input (a generator, map/select output) drawn into a list, with the deadline ticking and at most
        MAX_OUTPUT items, so its size can be estimated before anything is built from it. sep (a join): the joined
        length is counted while drawing, so a join that would grow too long stops at once, not after drawing a
        million items."""
        if isinstance(items, (str, list, tuple, dict, SafeRange)) or not hasattr(items, "__iter__"):
            return items
        if sep is None:
            return list(self._bounded(iter(items)))
        gap = len(sep if isinstance(sep, str) else str(sep or ""))
        out, total = [], 0
        for x in self._bounded(iter(items)):
            total += _textlen(x) + (gap if out else 0)
            check_estimate(total)
            out.append(x)
        return out

    def _bounded(self, result):
        """A lazy result (a generator from map, batch, slice …) is drawn with the deadline ticking and stops at
        MAX_OUTPUT items, whatever consumes it (| list, | join, a loop)."""
        if isinstance(result, (str, bytes, list, tuple, dict)) or not hasattr(result, "__next__"):
            return result

        def items():
            for i, x in enumerate(result):
                if i % 256 == 0:
                    self.loops.tick()
                check_estimate(i)
                yield x

        return items()


def _size_guard(name: str, f, env: Sandbox):
    """Filters, like calls: no width or result beyond MAX_OUTPUT ('a' | center(10**9), '%9999999999d' | format),
    estimated before the work when the filter expands its input (join, replace, indent, wordwrap, batch, slice)."""

    @functools.wraps(f)  # keeps jinja_pass_arg
    def guarded(*a, **k):
        values = [*a[1 if getattr(f, "jinja_pass_arg", None) else 0 :]]  # not the env/context argument
        v, rest = (values[0] if values else None), values[1:]
        env.loops.tick()  # map/select call a filter per item: the deadline sees each one
        if name == "center":
            check_widths((*rest, *k.values()))
        elif name == "indent":
            width = rest[0] if rest else k.get("width", 4)
            check_widths([width])
            pad = len(width) if isinstance(width, str) else width if isinstance(width, int) else 0
            check_estimate(_strlen(v) + _lines(v) * pad)
        elif name == "format" and isinstance(v, str):
            check_format(v, rest, k)
        elif name == "join":
            if v is not None and not isinstance(v, (str, list, tuple, dict, SafeRange)):
                v = env.materialized(v, rest[0] if rest else k.get("d", ""))  # drawn while its size is counted
                a = (*a[: len(a) - len(values)], v, *rest)
            check_estimate(join_size(rest[0] if rest else k.get("d", ""), v))
        elif name == "replace" and len(rest) >= 2:
            check_estimate(replace_size(v, *rest[:3], **({"count": k["count"]} if "count" in k else {})))
        elif name == "wordwrap":
            width = rest[0] if rest else k.get("width", 79)
            wrap = rest[2] if len(rest) > 2 else k.get("wrapstring") or "\n"
            if isinstance(width, int) and isinstance(wrap, str):
                check_estimate(_strlen(v) + (_strlen(v) // max(1, width) + 1) * len(wrap))
        elif name == "batch":
            count = rest[0] if rest else k.get("linecount", 0)
            fill = rest[1] if len(rest) > 1 else k.get("fill_with")
            if fill is not None:
                check_widths([count])  # the last batch is padded to `count` items
        elif name == "slice":
            count = rest[0] if rest else k.get("slices", 0)
            if isinstance(count, int) and count > MAX_ITER:
                raise SecurityError("M313", f"| slice into more than {MAX_ITER} parts")
        return check_size(env._bounded(f(*a, **k)))

    return guarded


class _BudgetNamespace(Namespace):
    """namespace(): {% set ns.s = ns.s ~ ns.s %} in a loop doubles a string; it stops at MAX_OUTPUT."""

    def __setitem__(self, name, value):
        super().__setitem__(name, check_size(value))


class Counter:
    def __init__(self, store: CounterStore, name: str, budget: Budget):
        self._store, self._name, self._budget, self._first = store, name, budget, None

    def __str__(self):
        if self._first is None:
            with self._budget.paused():
                self._first = self._store._next_values(self._name, 1)[0]
        return self._store.fmt(self._name, self._first)

    def take(self, n):
        n = int(n)
        if n < 1:  # take(0) or take(-5) would give loop steps back
            raise ValueError(f"template error: seq.{self._name}.take({n}): take at least 1 number")
        self._budget.spend(n)
        with self._budget.paused():
            values = self._store._next_values(self._name, n)
        return Taken(self._store.fmt(self._name, v) for v in values)


class Seq:
    def __init__(self, store, budget):
        self._store, self._budget, self._c = store, budget, {}

    def __getitem__(self, name):  # seq[p]: the sandbox would hand __getattr__ a plain copy of p's text
        if isinstance(name, Tainted):
            raise SecurityError("M311", "a counter's name cannot come from data: write it, seq.ticket")
        if not isinstance(name, str):
            raise KeyError(name)
        return getattr(self, name)

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        if isinstance(name, Tainted):  # seq|attr(p): a counter's values are the author's, so its name is too
            raise SecurityError("M311", "a counter's name cannot come from data: write it, seq.ticket")
        if name not in self._c:
            self._c[name] = Counter(self._store, name, self._budget)
        return self._c[name]


# ---------------------------------------------------------------- filters

STYLES = {"short", "medium", "long", "full"}


# words kept lowercase inside a title, by language ("Arroz da Fazenda", "Bread of the Day")
TITLE_SMALL = {
    "pt": {"a", "as", "o", "os", "e", "de", "da", "das", "do", "dos", "em", "na", "nas", "no", "nos", "com", "por",
           "para"},
    "es": {"a", "y", "e", "o", "de", "del", "la", "las", "el", "los", "en", "con", "por", "para"},
    "en": {"a", "an", "and", "as", "at", "but", "by", "for", "in", "of", "on", "or", "the", "to", "with"},
    "fr": {"a", "à", "au", "aux", "de", "des", "du", "en", "et", "la", "le", "les", "ou", "sur"},
}  # fmt: skip
SMALL_CAPS = dict(zip("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ", strict=True))


def _words(v) -> list[str]:
    import unicodedata

    s = unicodedata.normalize("NFKD", str(v))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s)  # split camelCase
    return [w for w in re.split(r"[^A-Za-z0-9]+", s) if w]


def text_filters(loc: Locale) -> dict:
    """Case and shape of text, whatever the source wrote: upper/lower/capitalize/title come from Jinja."""
    import unicodedata

    small = TITLE_SMALL.get(loc.language, set())

    def titlecase(v):
        words = str(v).lower().split(" ")
        return " ".join(w if (i and w in small) else w[:1].upper() + w[1:] for i, w in enumerate(words))

    def deaccent(v):
        s = unicodedata.normalize("NFKD", str(v))
        return unicodedata.normalize("NFC", "".join(c for c in s if not unicodedata.combining(c)))

    def camel(v):
        w = [x.lower() for x in _words(v)]
        return (w[0] + "".join(x.capitalize() for x in w[1:])) if w else ""

    return {
        "titlecase": titlecase,
        "deaccent": deaccent,
        "camel": camel,
        "pascal": lambda v: "".join(x.capitalize() for x in _words(v)),
        "snake": lambda v: "_".join(x.lower() for x in _words(v)),
        "kebab": lambda v: "-".join(x.lower() for x in _words(v)),
        "slug": lambda v: "-".join(x.lower() for x in _words(v)),
        "smallcaps": lambda v: "".join(SMALL_CAPS.get(c, c) if c.islower() else c for c in str(v)),
    }


NUMBER = re.compile(r"^(\D*?)([+-]?[\d.,\s]*\d)(\D*)$")
GROUPS = re.compile(r"\d{1,3}(?:([., ])\d{3})?(?:\1\d{3})*")  # 1 · 1.890 · 1 890 · 1,890,000: one mark only


def parse_number(v, decimal: str = ".") -> int | float | None:
    """A number from a value a person typed: 24.90, 149,90, R$ 1.890,00, 1 890, 3 dias. None when it is not one or
    is ambiguous, so the caller can warn instead of printing a wrong value. The last separator is the decimal one
    when the other kind comes before it (1.890,00), when it is the locale's (24,90 in Portuguese), when it is not
    followed by exactly 3 digits (24.90 anywhere) or when only zeros come before it (0.500); otherwise it groups
    thousands (1.890 in Portuguese), and groups must have 3 digits. Integers stay exact."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    core = number_core(v)
    if core is None:
        return None
    sign = "-" if core.startswith("-") or is_negative(v) else ""
    core = core.lstrip("+-")
    seps = [c for c in core if not c.isdigit()]
    dec = None
    if seps and seps[-1] != " " and seps.count(seps[-1]) == 1:
        whole, frac = core.rsplit(seps[-1], 1)
        if len(set(seps)) > 1 or seps[-1] == decimal or len(frac) != 3 or not whole.strip("0"):
            dec = seps[-1]
    whole, frac = core.rsplit(dec, 1) if dec else (core, "")
    if whole and not GROUPS.fullmatch(whole) and not whole.isdigit():
        return None
    digits = re.sub(r"\D", "", whole) or "0"
    if len(digits) > 30:
        return None
    return float(f"{sign}{digits}.{frac}") if dec else int(sign + digits)


def is_negative(v) -> bool:
    """A minus before the digits, also before a prefix (-R$ 10,00) or as the Unicode minus (−10)."""
    return bool(re.match(r"^[^\d]*[-\u2212]", str(v).strip()))


def number_core(v) -> str | None:
    """The digits and separators of a typed value, without its prefix or suffix (R$, BRL, kg)."""
    m = NUMBER.match(str(v).strip())
    return m.group(2).replace("\u00a0", " ").strip() if m else None


def two_readings(v, decimals: int = 2) -> tuple[str, str] | None:
    """(whole, frac) when a typed amount reads two ways: 1.890 is 1890 to a Brazilian and 1.89 to an American;
    R$ or BRL around it and a sign change nothing. parse_number settles it by the locale; money that is paid
    must not be settled by a guess, in any currency (1.500 BTC, 1.890 JPY, 1.500 KWD read two ways as well).
    Not for computed numbers (2.125 is a float) nor 0.500. decimals is kept for callers; it no longer
    exempts a currency."""
    if isinstance(v, (bool, int, float)):
        return None
    core = (number_core(v) or "").lstrip("+-")
    m = re.fullmatch(r"(\d{1,3})[.,](\d{3})", core)
    return (m.group(1), m.group(2)) if m and m.group(1).strip("0") else None


def ambiguity_message(raw, whole: str, frac: str) -> tuple[str, str]:
    """(message, suggestion) for an amount that reads two ways: both values, never a guess at one."""
    return (f"amount {raw} could mean {whole}{frac} or {float(f'{whole}.{frac}'):g}",
            f"write {whole}{frac} or {whole}.{frac},00 for thousands, or the amount with 2 decimals")  # fmt: skip


def make_filters(loc: Locale, tz: ZoneInfo, nudges: Nudges, explicit_locale: bool = True):
    decimal = bnumbers.get_decimal_symbol(loc)

    def num(v, where: str, then: str = "printed as it is"):
        """v as a number, or None (with M202) when it is not one. Empty and undefined are None, silently: M130
        and M131 already say a field is missing."""
        if isinstance(v, Undefined) or v is None or str(v).strip() == "":
            return None
        n = parse_number(v, decimal)  # read in the locale it is written in
        if n is None:
            nudges.add("M202", f"'{v}' is not a number ({where}): {then}",
                       suggestion="write digits, like 24.90 or 24,90")  # fmt: skip
        return n

    def typed(v) -> str:
        """The value as the person typed it: what a number filter prints when it is not a number."""
        return "" if v is None or isinstance(v, Undefined) else str(v)

    def as_dt(v):
        if isinstance(v, datetime):
            return v
        if isinstance(v, date):
            return datetime(v.year, v.month, v.day, tzinfo=tz)
        return datetime.fromisoformat(str(v)).replace(tzinfo=tz)

    def strftime_l(dt, fmt):
        rep = {
            "%B": bdates.get_month_names("wide", locale=loc)[dt.month],
            "%b": bdates.get_month_names("abbreviated", locale=loc)[dt.month],
            "%A": bdates.get_day_names("wide", locale=loc)[dt.weekday()],
            "%a": bdates.get_day_names("abbreviated", locale=loc)[dt.weekday()],
        }
        for k, v in rep.items():
            fmt = fmt.replace(k, v.replace("%", "%%"))
        return dt.strftime(fmt)

    def f_date(v, fmt="medium"):
        dt = as_dt(v)
        if fmt in STYLES:
            return bdates.format_date(dt, format=fmt, locale=loc)
        if "%" in fmt:
            return strftime_l(dt, fmt)
        if "YYYY" in fmt or "DD" in fmt:
            nudges.add(
                "M201",
                f"pattern '{fmt}': YYYY is week-year and DD day-of-year in CLDR",
                suggestion="use yyyy and dd (e.g. dd/MM/yyyy)",
            )
        return bdates.format_datetime(dt, fmt, tzinfo=tz, locale=loc)

    def f_time(v, fmt="short"):
        dt = as_dt(v)
        if fmt in STYLES:
            return bdates.format_time(dt, format=fmt, tzinfo=tz, locale=loc)
        return f_date(dt, fmt)

    def f_datetime(v, fmt="short"):
        dt = as_dt(v)
        if fmt in STYLES:
            return bdates.format_datetime(dt, format=fmt, tzinfo=tz, locale=loc)
        return f_date(dt, fmt)

    def f_add(v, days=0, hours=0, minutes=0, weeks=0, months=0, years=0):
        start = as_dt(v)
        amounts = {"days": days, "hours": hours, "minutes": minutes, "weeks": weeks, "months": months, "years": years}
        n = {k: num(a, f"add {k}", "counted as 0") or 0 for k, a in amounts.items()}
        try:
            dt = start + timedelta(days=n["days"], hours=n["hours"], minutes=n["minutes"], weeks=n["weeks"])
            if n["months"] or n["years"]:
                m = dt.month - 1 + int(n["months"]) + 12 * int(n["years"])
                y, m = dt.year + m // 12, m % 12 + 1
                dt = dt.replace(year=y, month=m, day=min(dt.day, calendar.monthrange(y, m)[1]))
        except (OverflowError, ValueError):
            nudges.add("M202", f"add({', '.join(f'{k}={a}' for k, a in amounts.items() if a)}) leaves the calendar: "
                       "the date is printed unchanged", suggestion="use a smaller amount")  # fmt: skip
            return start
        return dt

    def two_ways(v, where: str, payment: bool) -> bool:
        """An amount like 1.890 reads two ways. A payment never takes it; a price takes it only when the document says
        its locale (the author's intent: 1.890 is what that language means), never by the machine's locale."""
        both = two_readings(v) if (payment or not explicit_locale) else None
        if both:
            msg, hint = ambiguity_message(v, *both)
            hint += "" if payment else ", or write locale: in the document (then 1.890 means what it means there)"
            nudges.add("M202", f"{msg} ({where}): printed as it is", suggestion=hint)
        return bool(both)

    def f_currency(v, code="BRL"):
        from .pay import money

        if two_ways(v, "currency", payment=False):
            return typed(v)
        n = num(v, "currency")
        if n is None:
            return typed(v)
        return money(None, n, {"currency": code}, loc)  # as a payment caption: BTC, jpy, R$

    def f_number(v, decimals=None):
        n = num(v, "number")
        if n is None:
            return typed(v)
        if decimals is None:
            return bnumbers.format_decimal(n, locale=loc)
        return bnumbers.format_decimal(
            n, format="#,##0." + "0" * int(decimals) if int(decimals) else "#,##0", locale=loc
        )

    def f_percent(v):
        n = num(v, "percent")
        if n is not None and typed(v).strip().endswith("%"):
            n = n / 100  # "10%" is 0.10, not 10
        return typed(v) if n is None else bnumbers.format_percent(n, locale=loc)

    def f_payname(v):
        from .pay import SCHEMES

        s = SCHEMES.get(str(v).strip().lower())
        return s.title if s and s.title else typed(v)

    def f_paymoney(v, scheme=""):
        from .pay import SCHEMES, money

        s = SCHEMES.get(str(scheme).strip().lower())
        if two_ways(v, "paymoney", payment=True):  # the same refusal as the pay block next to it
            return typed(v)
        n = num(v, "paymoney")
        if n is None:
            return typed(v)
        return money(s, n, {}, loc)

    def f_float(v, default=0.0):
        n = num(v, "float", f"counted as {default}")
        return default if n is None else float(n)

    def f_int(v, default=0, base=10):
        if base != 10:
            from jinja2.filters import do_int

            return do_int(v, default, base)
        n = num(v, "int", f"counted as {default}")
        return default if n is None else int(n)

    @pass_context  # never folded at compile time: a literal reaches it as the Trusted string it is (visit_Const)
    def f_markdown(_context, v):
        # the line breaks markdown-it reads (\r, \r\n), as \n first: what is removed or escaped below by line is
        # every line it will see
        author = isinstance(v, (Trusted, MdSafe))
        text = LINE_BREAK.sub("\n", str(v) if author else _scrubbed(str(v)))
        if author:  # proven to be the author's own: all of Markdown but raw blocks (finalize marks it, M121)
            return MdSafe(text)
        from . import icons

        if _has_taint(v):
            nudges.add("M120", "a value from --data/--set is rendered as Markdown (| markdown)")
        # anything else (data, a computed string, a literal, a number…): a placeholder, spliced in after parsing
        return (TaintedMd if _has_taint(v) else MdData)(icons.strip(text))

    return {
        **text_filters(loc),
        "date": f_date,
        "time": f_time,
        "datetime": f_datetime,
        "add": f_add,
        "currency": f_currency,
        "number": f_number,
        "percent": f_percent,
        "float": f_float,
        "payname": f_payname,
        "paymoney": f_paymoney,
        "int": f_int,
        "markdown": f_markdown,
        "letters": letters,
    }


LINE_BREAK = re.compile(r"\r\n?")


# ---------------------------------------------------------------- render


def pick_labels(template_labels: dict | None, user_labels: dict | None, loc: Locale) -> dict:
    """Template labels per language ({en: {...}, pt: {...}}), overridable by the document."""
    out: dict = {}
    for src in (template_labels or {}, user_labels or {}):
        if not isinstance(src, dict):
            continue
        flat = {k: v for k, v in src.items() if not isinstance(v, dict)}
        out.update(src.get("en", {}) if isinstance(src.get("en"), dict) else {})
        lang = src.get(loc.language)
        if isinstance(lang, dict):
            out.update(lang)
        full = src.get(str(loc).replace("_", "-"))
        if isinstance(full, dict):
            out.update(full)
        out.update(flat)
    return out


def resolve_tz(meta: dict) -> ZoneInfo:
    from .locales import system_zone

    for name in (meta.get("timezone"), system_zone()):
        if name:
            try:
                return ZoneInfo(str(name).lstrip(":"))
            except Exception:  # noqa: BLE001
                pass
    return datetime.now().astimezone().tzinfo  # type: ignore[return-value]


def current_time(tz) -> datetime:
    import os

    if v := os.environ.get("BOBINA_NOW"):  # tests and reproducible previews
        return datetime.fromisoformat(v).replace(tzinfo=tz)
    return datetime.now(tz)


BLOCK_TAGS = {"if", "for", "macro", "call", "filter", "with", "block", "autoescape", "set"}
UNCLOSED = re.compile(r"innermost block that needs to be closed is '(\w+)'")


def unclosed_block(env, body: str, tag: str) -> int | None:
    """The line where the innermost `{% tag %}` left open starts (Jinja names only the end of the template), or
    None when the template cannot be read that far. A {% set x = … %} is not a block; {% set x %} is."""
    stack: list[tuple[str, int]] = []
    try:
        toks = [t for t in env.lex(body) if t[1] != "whitespace"]
    except TemplateSyntaxError:
        return None
    for i, (line, kind, value) in enumerate(toks):
        if kind != "name" or i == 0 or toks[i - 1][1] != "block_begin":
            continue
        if value in BLOCK_TAGS:
            if value == "set":  # a block only without "=" before the end of the tag
                parts = next((toks[i:j] for j in range(i, len(toks)) if toks[j][1] == "block_end"), toks[i:])
                if any(k == "operator" and v == "=" for _, k, v in parts):
                    continue
            stack.append((value, line))
        elif value.startswith("end") and stack and stack[-1][0] == value[3:]:
            stack.pop()
    return next((line for name, line in reversed(stack) if name == tag), None)


def syntax_error(env, body: str, e: TemplateSyntaxError, offset: int) -> str:
    """The E501 message: where it is and what Jinja said; a block left open is placed where it opens."""
    m = UNCLOSED.search(e.message or "")
    if m and "Unexpected end of template" in (e.message or ""):
        tag = m.group(1)
        opened = unclosed_block(env, body, tag)
        if opened is not None:
            return f"line {opened + offset}: {{% {tag} %}} is not closed: add {{% end{tag} %}} where the block ends"
        return (
            f"line {e.lineno + offset}: an {{% {tag} %}} opened earlier is not closed (look for the {{% {tag} %}}"
            f" without {{% end{tag} %}})"
        )
    return f"line {e.lineno + offset}: template syntax error: {e.message}"


def given_names(fields: dict | None) -> list[str]:
    """The names a {{ … }} could have used: data columns and --set keys (a joined source as a.column)."""
    out = []
    for k, v in (fields or {}).items():
        from .datasource import internal

        if internal(k) or (k == "row" and isinstance(v, dict)):  # bobina's own keys; row['Exact Name']
            continue
        if isinstance(v, dict):
            out += [f"{k}.{c}" for c in v]
        else:
            out.append(str(k))
    return out


def render(
    body: str,
    meta: dict,
    nudges: Nudges,
    fields: dict | None = None,
    counters: CounterStore | None = None,
    line_offset: int = 0,
    defaults: dict | None = None,
    labels: dict | None = None,
    quiet_names: frozenset = frozenset(),
    locale=None,
) -> Rendered:
    """locale: the document's locales.Choice (engine.build makes it); None: the document's locale: or English."""
    from .locales import choose

    choice = locale or choose(meta)
    loc, tz = choice.locale, resolve_tz(meta)
    values: list[Value] = []
    made = [0]  # characters of every value so far
    undefined_names: list[str] = []
    budget = Budget(seconds=MAX_SECONDS)
    store = counters or CounterStore(meta.get("counters"), nudges)

    class RecUndefined(ChainableUndefined):  # {{ c.id }} / {{ row["x"] }} on something undefined: M130, not a crash
        def __str__(self):
            if self._undefined_exception is JinjaSecurityError:
                self._fail_with_undefined_error()
            name = self._undefined_name or "?"
            group = next((k for k, v in (fields or {}).items() if v is self._undefined_obj and isinstance(v, dict)), "")
            undefined_names.append(f"{group}.{name}" if group else name)  # {{ a.nope }}: 'a.nope', not 'nope'
            return ""

    def resolved_len(text: str) -> int:
        """What text becomes in the document: a placeholder counts as its value, not as its few characters."""
        n = len(text)
        if PH_OPEN in text:
            for m in PH_RE.finditer(text):
                i = int(m.group(1))
                n += (len(values[i].text) if i < len(values) else 0) - len(m.group(0))
        return n

    said: list[str] = []  # what M121 says for each mark of the author's Markdown (author_lines)

    def authors(text: str, why: str) -> str:
        """The author's Markdown, marked: once parsed, a raw block it opens is dropped (M121, why). Inside, no
        other mark: a default's own {{ x | markdown }} is part of it, and none can be typed in to end it early."""
        if why not in said:
            said.append(why)
        return f"{AUTHOR_OPEN}{said.index(why)}{AUTHOR_OPEN}{AUTHOR_MARK.sub('', text)}{AUTHOR_CLOSE}"

    def finalize(v):  # every {{ }}: a placeholder (the only place one is made), or the author's Markdown
        if isinstance(v, (Default, TaintedDefault)) and v._source is not None:  # the author's text, values as
            return authors(v._source, f"a raw block in the default of field '{v._field}' was removed")  # placeholders
        if isinstance(v, MdSafe):  # the author's Markdown: never a reserved character
            return authors(_scrubbed(str(v)), "a raw block inside a variable was removed")
        if isinstance(v, Undefined):
            str(v)
            return ""
        if v is None:
            return ""
        raw = v if isinstance(v, str) else str(v)
        made[0] += len(raw)  # every value, printed or not (a default's, a loop's): within the output's limit,
        if made[0] > MAX_OUTPUT:  # measured before any copy of it is made
            raise SecurityError("M313", "the values grew beyond 2 MB while rendering")
        text = str.__str__(_scrubbed(raw))
        tainted = _has_taint(v)
        values.append(Value(text, tainted, isinstance(v, (MdData, TaintedMd)), isinstance(v, Trusted)))
        ph = f"{PH_OPEN}{len(values) - 1}{PH_CLOSE}"
        return Tainted(ph) if tainted else ph

    env = Sandbox(
        budget,
        finalize=finalize,
        undefined=RecUndefined,
        autoescape=False,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
        comment_start_string="<#",
        comment_end_string="#>",  # `{#id}` stays a Pandoc attribute
    )
    env.filters.update(make_filters(loc, tz, nudges, choice.explicit))
    scrubbed: list = []
    _SCRUBBED.set(scrubbed)
    for name, f in list(env.filters.items()):  # built-in and ours: a filter never turns data into document
        if name != "markdown":  # markdown marks data itself (TaintedMd, checked by the parser)
            f = keep_taint(f)
        env.filters[name] = _size_guard(name, f, env)

    def safe_range(*args):
        return SafeRange(range(*args), budget)

    now = current_time(tz)
    ctx = {k: trust(v) for k, v in meta.items() if k not in RESERVED}  # the author's: all of Markdown
    ctx.update(fields or {})
    ctx.update(
        {
            "now": now,
            "today": now.date(),
            "seq": Seq(store, budget),
            "range": safe_range,
            "namespace": _BudgetNamespace,
            "label": trust(pick_labels(labels, meta.get("labels"), loc)),
        }
    )
    env.globals.clear()

    def default_value(name: str, made: str):
        """A field's default with {{ }}: expressions see its text (its values resolved: TaintedDefault when one
        was data); the document gets the author's text with every value a placeholder (_source), whatever they
        hold, so `**{{ name }}**` stays bold and name stays data, and no raw block, as for any variable (M121).
        Measured before it is built (M313)."""
        found = [int(i) for i in PH_RE.findall(made)]
        check_estimate(len(made) + sum(len(values[i].text) for i in found if i < len(values)))
        tainted = False

        def text_of(m):
            nonlocal tainted
            i = int(m.group(1))
            if i >= len(values):
                return ""
            tainted = tainted or values[i].tainted
            return values[i].text

        text = AUTHOR_MARK.sub("", PH_RE.sub(text_of, made))  # one pass: the text, and whether a value in it was
        # data; without the marks of the author's Markdown in it ({{ t | markdown }}): those are for the document
        out = (TaintedDefault if tainted else Default)(text)
        out._source, out._field = made, name
        return out

    for k, d in (defaults or {}).items():
        if k not in ctx or ctx[k] in (None, ""):
            try:
                if "{{" in str(d):
                    own = str(d)
                    if AUTHOR_MARK.search(own):  # typed in: never a mark of the author's Markdown (M124)
                        scrubbed.append(True)
                        own = AUTHOR_MARK.sub("", own)
                    ctx[k] = default_value(k, env.from_string(own).render(ctx))
                else:
                    ctx[k] = trust(d)
            except SecurityError as e:
                e.nudge.message = f"default of field '{k}': {e.nudge.message}"
                e.nudge.line = None
                raise
            except Exception as e:  # noqa: BLE001
                raise ValueError(f"default of field '{k}': {e}") from e

    if AUTHOR_MARK.search(body):  # the document's own text never marks the author's Markdown (author_lines)
        scrubbed.append(True)
        body = AUTHOR_MARK.sub("", body)
    try:
        try:
            tpl = env.from_string(body)
        except SecurityError as e:
            e.compiled = True  # refused by the allowlist in this body (engine: the template file's name)
            raise
        out, size = [], 0
        for chunk in tpl.generate(ctx):
            size += resolved_len(chunk)  # {{ b }} 1000 times is 1000 times b, whatever the placeholders weigh
            if size > MAX_OUTPUT:
                raise SecurityError("M313", "document grew beyond 2 MB while rendering")
            out.append(chunk)
    except TemplateSyntaxError as e:
        raise ValueError(syntax_error(env, body, e, line_offset)) from e
    except JinjaSecurityError as e:
        line = running_line(e.__traceback__)
        raise SecurityError("M311", f"unsafe template operation: {e}", line and line + line_offset) from e
    except SecurityError as e:  # refused by the allowlist, or while running (attr, map, seq[p]…): its line
        if e.nudge.line is None and e.nudge.code in ("M310", "M311"):
            e.nudge.line = running_line(e.__traceback__)
        if e.nudge.line and e.nudge.code in ("M310", "M311"):
            e.nudge.line += line_offset
        raise
    except RecursionError:
        raise SecurityError("M313", "the template nests too deeply") from None
    except MemoryError:
        raise SecurityError("M313", "the template needs more memory than any document") from None
    except UndefinedError as e:  # {{ lipsum() }}: calling something that is not defined
        raise ValueError(f"template error: {e.message}") from None
    except ArithmeticError as e:  # {{ 1 / 0 }}, {{ 10.0 ** 400 }}
        raise ValueError(f"template error: {e}") from None
    except TypeError as e:
        if "no loader" in str(e):
            raise SecurityError("M310", "templates cannot read files (include/import are disabled)") from e
        raise ValueError(f"template error: {e}") from e

    given = given_names(fields)
    for name in dict.fromkeys(undefined_names):
        if name in quiet_names:  # already reported as an empty required field (M131): one cause, one warning
            continue
        hint = "set it in front matter, --set or --data"
        under = [g for g in given if "." in g and g.split(".", 1)[1] == name.rpartition(".")[2] and g != name]
        if under:  # the column is there, under a source's name
            hint = f"write {{{{ {under[0]} }}}}" + (f" (or {', '.join(under[1:3])})" if len(under) > 1 else "")
        if given:
            hint += "; the data and --set give: " + ", ".join(given[:12]) + (" …" if len(given) > 12 else "")
        nudges.add("M130", f"variable '{name}' is not defined", suggestion=hint)
    text = PH_SPLIT.sub(lambda m: m.group(0) if m.group(1) and int(m.group(1)) < len(values) else "", "".join(out))
    text, authored = author_lines(text, said)
    if RESERVED_CHARS.search(PH_RE.sub("", text)):  # one typed in the template, or no value: never printed
        scrubbed.append(True)
        text = "".join(x if k % 2 else RESERVED_CHARS.sub("", x) for k, x in enumerate(PH_KEEP.split(text)))
    if scrubbed:
        nudges.add(
            "M124",
            "characters bobina reserves for its own marks were removed",
            suggestion="nothing to fix: they are private-use characters (U+E000 to U+E004) no text needs",
        )
    return Rendered(LINE_BREAK.sub("\n", text), values, store, _data_texts(fields), authored)
