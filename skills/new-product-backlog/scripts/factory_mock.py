# skills/new-product-backlog/scripts/factory_mock.py
"""The mock page of a drawing: one HTML page a run made to show how the
screens could look, when the operator asked to see one. Pure stdlib.

checked reads a page by an allow-list and writes it again from what it
allowed, so what is kept and served is this module's own text and never the
run's. keep puts it into the run's folder; read gives it back, checked again,
because a file on disk is not trusted. No part of a page is ever on the row,
in an event or in an error. Imports core and factory_store only.
"""
from __future__ import annotations

import html
import os
import re
import stat
from html.parser import HTMLParser

import core
import factory_store as store

PAGE_FILE = "mock.html"             # in the folder of the run that made it
PAGE_MAX = 64 * 1024
"""Bytes of a page as UTF-8. About 20,000 tokens: a run can write it in one
answer, one Read of the build shows it whole (25,000 tokens), and it stays
under the 256 KiB the engine takes of a result, whatever JSON escapes."""
PROBLEMS_MAX = 8

ELEMENTS = frozenset(
    "html head title style body header footer main nav section article aside div span p "
    "h1 h2 h3 h4 h5 h6 hr br pre blockquote address figure figcaption a b strong i em u s "
    "small sub sup code kbd samp var mark abbr q time del ins bdi bdo wbr dfn cite ul ol li "
    "dl dt dd menu table caption colgroup col thead tbody tfoot tr th td label input "
    "textarea select option optgroup button fieldset legend output progress meter details "
    "summary img svg".split())
SHAPES = frozenset("g path rect circle ellipse line polyline polygon text tspan".split())
"""What may stand in an svg, and only there."""
VOID = frozenset(("hr", "br", "wbr", "col", "input", "img"))
TEXT_ONLY = ("title", "style", "textarea")      # elements that hold text and no element
NAMED = frozenset("script form iframe frame frameset object embed applet meta base link noscript "
                  "template dialog video audio source picture canvas map area slot portal math "
                  "use image foreignobject defs symbol lineargradient radialgradient pattern "
                  "filter mask clippath marker animate set center font marquee".split())
"""Elements that are refused by name. Any other is "an element that is not on
the list": a problem is stored and logged, so it never repeats the page."""

ATTRIBUTES = frozenset(
    "class id title lang dir role hidden tabindex for name value placeholder checked disabled "
    "readonly required selected multiple open rows cols size min max step low high optimum "
    "maxlength colspan rowspan scope span start reversed alt width height datetime type".split())
SHAPE_ATTRIBUTES = frozenset(
    "viewbox preserveaspectratio x y x1 y1 x2 y2 dx dy cx cy r rx ry d points transform fill "
    "fill-opacity fill-rule stroke stroke-width stroke-linecap stroke-linejoin stroke-dasharray "
    "stroke-opacity opacity text-anchor dominant-baseline font-size font-weight font-family "
    "letter-spacing width height class id role".split())
OPEN_NAME = re.compile(r"(?:aria|data)-[a-z0-9-]{1,40}")
LEADS_OUT = ("href", "src", "srcset", "srcdoc", "action", "formaction", "background", "ping",
             "xlink:href")
"""Attributes that can name an address. Refused, but for the two shapes
below. Every other attribute that is not on a list is left out."""
INSIDE = re.compile(r"#[A-Za-z0-9_-]*")
PICTURE = re.compile(r"data:image/(?:png|jpeg|gif|webp);base64,[A-Za-z0-9+/=\s]+", re.I)
INPUT_TYPES = frozenset("text search email password number tel url date time month week "
                        "datetime-local checkbox radio range color button submit reset".split())

FUNCTIONS = frozenset(
    "rgb rgba hsl hsla hwb lab lch oklab oklch color color-mix light-dark linear-gradient "
    "radial-gradient conic-gradient repeating-linear-gradient repeating-radial-gradient "
    "repeating-conic-gradient calc min max clamp var env minmax repeat fit-content translate "
    "translatex translatey translatez translate3d scale scalex scaley rotate skew skewx skewy "
    "matrix perspective blur brightness contrast drop-shadow grayscale hue-rotate invert "
    "saturate sepia opacity cubic-bezier steps linear circle ellipse inset polygon counter "
    "counters attr not is where has nth-child nth-last-child nth-of-type nth-last-of-type lang dir "
    "url media supports".split())
AT_RULES = ("media", "supports", "keyframes")
_FUNCTION = re.compile(r"([\w-]*)\(")
_AT_RULE = re.compile(r"@([\w-]*)")
_URL = re.compile(r"url\(\s*([\"']?)data:image/(?:png|jpeg|gif|webp);base64,[A-Za-z0-9+/=\s]+"
                  r"\1\s*\)", re.I)
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


def _style(text: str) -> tuple:
    """(the style without its comments, a problem or None)."""
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    if "/*" in text:
        return "", "a style holds a comment that does not end"
    if "\\" in text or "<" in text:
        return "", "a style holds a backslash or a <"
    for found in _AT_RULE.finditer(text):
        if found.group(1).lower() not in AT_RULES:
            return "", "a style holds an @ rule that is not on the list"
    for found in _FUNCTION.finditer(text):
        name = found.group(1).lower()
        if name and name not in FUNCTIONS:
            return "", "a style uses a function that is not on the list"
        if name == "url" and not _URL.match(text, found.start(1)):
            return "", "a style names an address: only a picture written as data: is allowed"
    return text, None


class _Page(HTMLParser):
    """Reads a page and writes it again from what the lists allow."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.problems, self.open = [], [], []
        self.sheet = []                 # the text of the style that is open

    def refuse(self, why: str) -> None:
        if why not in self.problems:
            self.problems.append(why)

    # ---- elements

    def handle_starttag(self, tag, attrs):
        drawn = "svg" in self.open
        if self.open and self.open[-1] in TEXT_ONLY:
            return self.refuse(f"<{self.open[-1]}> may hold text only")
        if tag not in (SHAPES if drawn else ELEMENTS):
            if tag in NAMED or tag in ELEMENTS or tag in SHAPES:
                return self.refuse(f"<{tag}> is not allowed" + (" in an svg" if drawn else ""))
            return self.refuse("it holds an element that is not on the list")
        kept = self.attributes(tag, attrs, drawn or tag == "svg")
        self.out.append("<" + tag + "".join(
            f" {name}" if value is None else f' {name}="{html.escape(value, quote=True)}"'
            for name, value in kept) + ">")
        if tag not in VOID:
            self.open.append(tag)

    def handle_startendtag(self, tag, attrs):
        before = len(self.open)
        self.handle_starttag(tag, attrs)
        if len(self.open) > before:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag in VOID or tag not in self.open:
            if "svg" in self.open:          # a browser may leave the svg here: we would not know
                self.refuse("a tag in an svg closes something that is not open")
            return                          # it closes nothing
        while self.open:
            last = self.open.pop()
            if last == "style":             # whole: the parser gives it in pieces
                clean, problem = _style("".join(self.sheet))
                self.sheet = []
                if problem:
                    self.refuse(problem)
                self.out.append(clean)
            if last == tag:
                break
            if last == "svg":
                self.refuse("an svg does not end where it should")
        self.out.append(f"</{tag}>")

    def attributes(self, tag, attrs, drawn) -> list:
        kept, seen = [], set()
        for name, value in attrs:
            if name in seen:
                continue                    # a browser keeps the first
            seen.add(name)
            text = value or ""
            if name.startswith("on"):
                self.refuse("an on... attribute is not allowed")
            elif name in LEADS_OUT:
                if tag == "a" and name == "href" and INSIDE.fullmatch(text):
                    kept.append((name, text))
                elif tag == "img" and name == "src" and PICTURE.fullmatch(text):
                    kept.append((name, text))
                else:
                    self.refuse("an address leads out of the page: a link may only be #..., a "
                                "picture only data:image/")
            elif name == "style" or (drawn and name in SHAPE_ATTRIBUTES):
                clean, problem = _style(text)
                if problem:
                    self.refuse(problem)
                kept.append((name, clean))
            elif tag == "button" and name == "type":
                continue
            elif tag == "input" and name == "type" and text.lower() not in INPUT_TYPES:
                self.refuse("an input has a type that is not on the list")
            elif not drawn and (name in ATTRIBUTES or OPEN_NAME.fullmatch(name)):
                kept.append((name, value))
        if tag == "button":
            kept.append(("type", "button"))
        return kept

    # ---- everything else

    def handle_data(self, data):
        if self.open and self.open[-1] == "style":
            self.sheet.append(data)
        else:
            self.out.append(html.escape(data, quote=False))

    def handle_decl(self, decl):
        if " ".join(decl.lower().split()) != "doctype html":
            self.refuse("a declaration other than <!doctype html> is not allowed")

    def handle_pi(self, data):
        self.refuse("a processing instruction is not allowed")

    def unknown_decl(self, data):
        self.refuse("a declaration other than <!doctype html> is not allowed")


def _too_large(text: str):
    size = len(text.encode("utf-8"))
    return f"it is {size:,} bytes, at most {PAGE_MAX:,} allowed" if size > PAGE_MAX else None


def checked(text) -> tuple:
    """(the page written again, []) for a page that holds only what is on the
    lists, else (None, problems). The problems are this module's own words
    and never repeat the page. A page that passes gives itself again. Never
    raises."""
    if not isinstance(text, str) or not text.strip():
        return None, ["it is empty"]
    if store.SURROGATES.search(text) or _CONTROL.search(text):
        return None, ["it holds a control character"]
    problem = _too_large(text)
    if problem:
        return None, [problem]
    page = _Page()
    try:
        page.feed(text)
        page.close()
    except Exception:       # html.parser raises several kinds, and they differ by version
        return None, ["it is not HTML that can be read"]
    if "style" in page.open or "svg" in page.open:
        page.refuse("a style or an svg does not end")
    if page.problems:
        return None, page.problems[:PROBLEMS_MAX]
    out = "<!doctype html>\n" + "".join(page.out).strip() + "\n"
    problem = _too_large(out)
    return (None, [problem]) if problem else (out, [])


# ---- the file

def keep(backlog_path, run: str, page: str) -> None:
    """Write a page that checked gave into the folder of its own run, which
    the engine made. Raises OSError."""
    folder = store.runs_dir(backlog_path) / run
    part = folder / (PAGE_FILE + ".tmp")
    part.write_text(page, encoding="utf-8")
    os.replace(part, folder / PAGE_FILE)


def made_run(item):
    """The run that made the mock page of the item's drawing, or None. The
    row can arrive with a pull, and the name becomes a path: only the name
    the engine gives a drawing run of this very item is taken."""
    item = item if isinstance(item, dict) else {}
    found = item.get("factory")
    for key in ("wireframe", "mock"):
        found = found.get(key) if isinstance(found, dict) else None
    run = found.get("run") if isinstance(found, dict) and found.get("state") == "made" else None
    item_id = item.get("id")
    if not (isinstance(run, str) and isinstance(item_id, str) and core.ID_RE.fullmatch(item_id)):
        return None
    return run if re.fullmatch(rf"[0-9]{{8}}T[0-9]{{6}}Z-wireframe-{item_id}", run) else None


def _opened(backlog_path, item):
    """A descriptor of the page's file, or None. No link is followed; only a
    regular file within the bound is taken."""
    run = made_run(item)
    if run is None:
        return None
    flags, held = os.O_RDONLY | os.O_NOFOLLOW, []
    try:
        held.append(os.open(store.runs_dir(backlog_path), flags | os.O_DIRECTORY))
        held.append(os.open(run, flags | os.O_DIRECTORY, dir_fd=held[-1]))
        fd = os.open(PAGE_FILE, flags | os.O_NONBLOCK, dir_fd=held[-1])
        seen = os.fstat(fd)
        if stat.S_ISREG(seen.st_mode) and 0 < seen.st_size <= PAGE_MAX:
            return fd
        os.close(fd)
        return None
    except (OSError, ValueError):
        return None
    finally:
        for fd_ in held:
            os.close(fd_)


def kept(backlog_path, item) -> bool:
    """Whether the page of the item's drawing is on this computer. Reads
    nothing of it: read decides whether it can be shown. Never raises."""
    fd = _opened(backlog_path, item)
    if fd is None:
        return False
    os.close(fd)
    return True


def read(backlog_path, item):
    """The mock page of the item's drawing, checked again, or None: there is
    none, it is gone or on another computer, or the file is not what this
    module wrote. Never raises."""
    fd = _opened(backlog_path, item)
    if fd is None:
        return None
    try:
        with os.fdopen(fd, "rb") as f:
            text = f.read(PAGE_MAX + 1).decode("utf-8")
    except (OSError, ValueError):
        return None
    return checked(text)[0]
