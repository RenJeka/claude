"""Ділить книгу EPUB або PDF на файли глав Markdown і теки рисунків, пакує в zip.

EPUB — лише стандартна бібліотека Python; PyMuPDF, якщо є, перетворює SVG і GIF на PNG.
PDF — потрібен PyMuPDF (`pip install pymupdf`): глави — за закладками PDF,
рисунки — вирізаються зі сторінки за підписом «Figure N» / «Рис. N» або за картинкою.

  python -P book_split.py list  BOOK.epub|BOOK.pdf [--json]
  python -P book_split.py split BOOK.epub|BOOK.pdf --out DIR [--kinds chapter,part,appendix] [--only 6,21]
  python -P book_split.py check DIR

`list` друкує структуру книги з номерами (#); `split --only` приймає ці номери.
"""

from __future__ import annotations

import argparse
import json
import posixpath
import re
import struct
import sys
import zipfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET

# Формати, які приймає застосунок «Картинки до аудіо».
APP_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
# Менше за це з обох боків — значок (порада, увага), не рисунок.
MIN_FIGURE_SIDE = 120
# Картинка, що трапляється в стількох місцях книги, — оформлення, не рисунок.
DECOR_MIN_USES = 3
TTS_WORDS_PER_MIN = 120
DETAILED_RATIO = 0.3

KINDS = ("chapter", "part", "appendix", "preface", "other", "skip")
DEFAULT_KINDS = ("chapter", "part", "appendix")

_ROMAN = r"[ivxlcdm]+"
TITLE_RULES = [
    ("part", re.compile(rf"^(part|частина)\s+({_ROMAN}|\d+)\b", re.I)),
    ("chapter", re.compile(r"^(chapter|глава|розділ)\s+\d+", re.I)),
    ("appendix", re.compile(r"^(appendix|додаток)\b", re.I)),
    ("preface", re.compile(r"^(preface|foreword|introduction|prologue|передмова|вступ|пролог)\b", re.I)),
    ("chapter", re.compile(r"^\d+\s*[.:]\s*\S")),
    ("skip", re.compile(
        r"^(cover|title page|copyright|(table of )?contents|dedication|index|colophon|"
        r"about the authors?|acknowledg|praise|also by|обкладинка|зміст|покажчик|"
        r"про автор|подяк)", re.I)),
]
FILE_RULES = [
    ("chapter", re.compile(r"^(ch|chap|chapter)[-_]?\d+", re.I)),
    ("appendix", re.compile(r"^(app|appendix)[-_]?\w*\d", re.I)),
    ("part", re.compile(r"^part[-_]?\d+", re.I)),
    ("preface", re.compile(r"^(preface|foreword|intro)", re.I)),
]
# Файли хребта без запису в змісті з такими назвами не дописуються до попередньої глави.
FRONT_BACK_FILE = re.compile(
    r"^(cover|title|copyright|toc|nav|index|ix\d*|colophon|dedication|acknowledg|about|praise)",
    re.I,
)


# ---------- EPUB: пакет, хребет, зміст ----------

@dataclass
class TocNode:
    title: str
    path: str  # шлях у zip
    frag: str
    children: list["TocNode"] = field(default_factory=list)


@dataclass
class Entry:
    seq: int
    kind: str
    title: str
    path: str
    frag: str
    spine_idx: int = -1
    offset: int = 0
    number: str | None = None  # номер глави чи частини, літера додатка


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _resolve(base_file: str, href: str) -> tuple[str, str]:
    href = unquote(href.strip())
    path, _, frag = href.partition("#")
    full = posixpath.normpath(posixpath.join(posixpath.dirname(base_file), path)) if path else base_file
    return full, frag


class Book:
    def __init__(self, epub: Path):
        self.zip = zipfile.ZipFile(epub)
        self.names = set(self.zip.namelist())
        container = ET.fromstring(self.zip.read("META-INF/container.xml"))
        rootfile = next(e for e in container.iter() if _local(e.tag) == "rootfile")
        self.opf_path = rootfile.get("full-path")
        opf = ET.fromstring(self.zip.read(self.opf_path))
        title = next((e.text or "" for e in opf.iter() if _local(e.tag) == "title"), "")
        # магазини дописують покупця: «Title (for Name)» — це не назва книги
        self.title = re.sub(r"\s*\((for|для)\s+[^)]*\)\s*$", "", title.strip(), flags=re.I)
        self.manifest: dict[str, dict] = {}
        for e in opf.iter():
            if _local(e.tag) == "item":
                path, _ = _resolve(self.opf_path, e.get("href", ""))
                self.manifest[e.get("id")] = {
                    "path": path,
                    "type": e.get("media-type", ""),
                    "props": e.get("properties", ""),
                }
        spine = next(e for e in opf.iter() if _local(e.tag) == "spine")
        self.spine: list[str] = []
        for e in spine:
            if _local(e.tag) == "itemref" and e.get("linear", "yes") != "no":
                item = self.manifest.get(e.get("idref"))
                if item:
                    self.spine.append(item["path"])
        self.toc = self._read_toc(spine.get("toc"))
        self._html: dict[str, str] = {}

    def html(self, path: str) -> str:
        if path not in self._html:
            self._html[path] = self.zip.read(path).decode("utf-8", errors="replace")
        return self._html[path]

    def _read_toc(self, ncx_id: str | None) -> list[TocNode]:
        nav = next((i for i in self.manifest.values() if "nav" in i["props"].split()), None)
        if nav:
            nodes = _NavParser.parse(self.zip.read(nav["path"]).decode("utf-8", "replace"), nav["path"])
            if nodes:
                return nodes
        ncx = self.manifest.get(ncx_id) if ncx_id else None
        if ncx is None:
            ncx = next((i for i in self.manifest.values() if i["type"] == "application/x-dtbncx+xml"), None)
        if ncx is None:
            return []
        root = ET.fromstring(self.zip.read(ncx["path"]))

        def walk(el) -> list[TocNode]:
            out = []
            for np in el:
                if _local(np.tag) != "navPoint":
                    continue
                label = "".join(t for t in next(x for x in np if _local(x.tag) == "navLabel").itertext())
                src = next(x for x in np if _local(x.tag) == "content").get("src", "")
                path, frag = _resolve(ncx["path"], src)
                out.append(TocNode(_clean_ws(label), path, frag, walk(np)))
            return out

        nav_map = next(e for e in root.iter() if _local(e.tag) == "navMap")
        return walk(nav_map)


class _NavParser(HTMLParser):
    """Зміст EPUB 3: <nav epub:type="toc"> з вкладеними <ol><li><a>."""

    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.in_toc = 0
        self.stack: list[list[TocNode]] = []
        self.root: list[TocNode] = []
        self.cur_a: dict | None = None
        self.last: TocNode | None = None

    @classmethod
    def parse(cls, text: str, base: str) -> list[TocNode]:
        p = cls(base)
        p.feed(text)
        return p.root

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "nav":
            types = (a.get("epub:type") or a.get("role") or "")
            if self.in_toc or "toc" in types:
                self.in_toc += 1
            return
        if not self.in_toc:
            return
        if tag == "ol":
            if not self.stack:
                self.stack.append(self.root)
            elif self.last is not None:
                self.stack.append(self.last.children)
            else:
                self.stack.append(self.stack[-1])
        elif tag == "a" and self.stack:
            self.cur_a = {"href": a.get("href", ""), "text": []}

    def handle_endtag(self, tag):
        if tag == "nav" and self.in_toc:
            self.in_toc -= 1
        if not self.in_toc:
            return
        if tag == "ol" and self.stack:
            self.stack.pop()
        elif tag == "a" and self.cur_a is not None:
            path, frag = _resolve(self.base, self.cur_a["href"])
            node = TocNode(_clean_ws("".join(self.cur_a["text"])), path, frag)
            self.stack[-1].append(node)
            self.last = node
            self.cur_a = None

    def handle_data(self, data):
        if self.cur_a is not None:
            self.cur_a["text"].append(data)


# ---------- Класифікація й межі ----------

def _clean_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def classify(title: str, path: str) -> str:
    for kind, rx in TITLE_RULES:
        if rx.search(title):
            return kind
    stem = posixpath.basename(path)
    for kind, rx in FILE_RULES:
        if rx.search(stem):
            return kind
    if FRONT_BACK_FILE.search(stem):
        return "skip"
    return "other"


def _number(kind: str, title: str, path: str) -> str | None:
    if kind in ("chapter", "part"):
        m = re.match(rf"^(?:chapter|глава|розділ|part|частина)\s+(\d+|{_ROMAN})\b", title, re.I) \
            or re.match(r"^(\d+)\s*[.:]", title)
        if m:
            n = m.group(1)
            return str(int(n)) if n.isdigit() else str(_roman(n.lower()) or n)
        if path.isdigit():
            return None  # PDF: «шлях» — номер сторінки, не номер глави
        m = re.search(r"(\d+)", posixpath.basename(path))
        return str(int(m.group(1))) if m else None
    if kind == "appendix":
        m = re.match(r"^(?:appendix|додаток)\s+([A-ZА-Я0-9]+)\b", title, re.I)
        return m.group(1).upper() if m else None
    return None


def _roman(s: str) -> int | None:
    v = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}
    if not s or any(c not in v for c in s):
        return None
    total = 0
    for i, c in enumerate(s):
        nxt = v[s[i + 1]] if i + 1 < len(s) else 0
        total += -v[c] if v[c] < nxt else v[c]
    return total or None


def flatten(nodes: list[TocNode], seen: set[str] | None = None) -> list[tuple[str, TocNode]]:
    """Записи змісту в порядку читання. У частину заходимо; у главу — ні (там розділи глави).

    Розділ наприкінці книги, чиї підрозділи повторюють номери вже бачених глав
    («Discussion Questions» → «Chapter 1: …»), — додаток, а не нові глави.
    """
    seen = set() if seen is None else seen
    out = []
    for n in nodes:
        kind = classify(n.title, n.path)
        kids = [(classify(c.title, c.path), c) for c in n.children]
        kid_numbers = {_number(k, c.title, c.path) for k, c in kids if k == "chapter"}
        if kind == "other" and kid_numbers and kid_numbers <= seen:
            kind = "appendix"
        out.append((kind, n))
        if kind == "chapter":
            seen.add(_number(kind, n.title, n.path))
        if kind in ("part", "other", "skip") and {k for k, _ in kids} & {"chapter", "part", "appendix"}:
            out.extend(flatten(n.children, seen))
    return out


def _frag_offset(html: str, frag: str) -> int:
    if not frag:
        return 0
    m = re.search(rf"""\bid\s*=\s*["']{re.escape(frag)}["']""", html)
    if not m:
        return 0
    return html.rfind("<", 0, m.start())


def build_entries(book: Book) -> list[Entry]:
    spine_pos = {p: i for i, p in enumerate(book.spine)}
    entries: list[Entry] = []
    seen = set()
    for kind, node in flatten(book.toc):
        if node.path not in spine_pos or (node.path, node.frag) in seen:
            continue
        seen.add((node.path, node.frag))
        e = Entry(0, kind, node.title, node.path, node.frag)
        e.spine_idx = spine_pos[node.path]
        e.offset = _frag_offset(book.html(node.path), node.frag)
        e.number = _number(kind, node.title, node.path)
        entries.append(e)
    entries.sort(key=lambda e: (e.spine_idx, e.offset))
    letters = iter("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    used = {e.number for e in entries if e.kind == "appendix" and e.number}
    for i, e in enumerate(entries, 1):
        e.seq = i
        if e.kind == "appendix" and not e.number:
            e.number = next(x for x in letters if x not in used)
            used.add(e.number)
    return entries


def entry_slices(book: Book, entries: list[Entry], i: int) -> list[tuple[str, str]]:
    """Шматки HTML від початку запису i до початку наступного."""
    e = entries[i]
    nxt = entries[i + 1] if i + 1 < len(entries) else None
    toc_files = {x.path for x in entries}
    out = []
    idx = e.spine_idx
    while idx < len(book.spine):
        path = book.spine[idx]
        html = book.html(path)
        start = e.offset if idx == e.spine_idx else 0
        if nxt is not None and idx == nxt.spine_idx:
            out.append((path, html[start:nxt.offset]))
            break
        if idx != e.spine_idx and (path in toc_files or FRONT_BACK_FILE.search(posixpath.basename(path))):
            break
        out.append((path, html[start:]))
        idx += 1
    return out


# ---------- HTML → Markdown ----------

_BLOCK = {"p", "div", "section", "article", "li", "pre", "blockquote", "figcaption", "figure",
          "tr", "dt", "dd", "table", "aside", "header", "footer", "ul", "ol", "dl", "caption", "body"}
_SKIP_TAGS = {"script", "style", "sup", "head", "title", "svg:title"}
# Цілі слова атрибутів, не частини: клас «pagebreak-before» — звичайний розділ.
_SKIP_TYPES = {"footnotes", "footnote", "noteref", "indexterm", "index", "pagebreak", "page-break"}


class _Md(HTMLParser):
    def __init__(self, doc_path: str):
        super().__init__(convert_charrefs=True)
        self.doc_path = doc_path
        self.blocks: list[str] = []
        self.buf: list[str] = []
        self.skip_depth = 0
        self.skip_stack: list[bool] = []
        self.pre = 0
        self.prefix = ""
        self.row: list[str] | None = None
        self.cell: list[str] | None = None
        self.table_rows = 0
        self.ol_counters: list[int] = []
        self.images: list[str] = []
        self.figure = 0

    # стек для коректного виходу з пропущених елементів
    _VOID = {"img", "br", "hr", "meta", "link", "input", "image", "col", "wbr", "source"}

    def _flush(self):
        text = "".join(self.buf)
        self.buf = []
        if not self.pre:
            text = _clean_ws(text)
        if text.strip():
            self.blocks.append(self.prefix + text)
        self.prefix = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in self._VOID:
            if self.skip_depth:
                return
            if tag in ("img", "image"):
                src = a.get("src") or a.get("xlink:href") or a.get("href")
                if src:
                    path, _ = _resolve(self.doc_path, src)
                    self.images.append(path)
                    self._flush()
                    self.blocks.append(f"\x00IMG{len(self.images) - 1}\x00")
            elif tag == "br":
                self.buf.append("\n" if self.pre else " ")
            return
        types = " ".join(filter(None, [a.get("data-type"), a.get("epub:type"), a.get("role"), a.get("class")]))
        skip = tag in _SKIP_TAGS or bool(_SKIP_TYPES & set(types.lower().split()))
        self.skip_stack.append(skip)
        if skip:
            self.skip_depth += 1
        if self.skip_depth:
            return
        if tag in _BLOCK or re.fullmatch(r"h[1-6]", tag):
            self._flush()
        if tag == "figure":
            self.figure += 1
        if re.fullmatch(r"h[1-6]", tag):
            if self.figure:
                self.prefix = "*"  # O'Reilly: підпис рисунка — <h6> у <figure>
            else:
                # «#» і «##» лишаються для назви глави (застосунок ділить файл за ними)
                self.prefix = "#" * min(6, max(3, int(tag[1]) + 1)) + " "
        elif tag == "pre":
            self.pre += 1
        elif tag == "ol":
            self.ol_counters.append(0)
        elif tag == "ul":
            self.ol_counters.append(-1)
        elif tag == "li":
            if self.ol_counters and self.ol_counters[-1] >= 0:
                self.ol_counters[-1] += 1
                self.prefix = f"{self.ol_counters[-1]}. "
            else:
                self.prefix = "- "
        elif tag == "table":
            self.table_rows = 0
        elif tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag == "figcaption" or (tag in ("div", "p") and "caption" in types.lower()):
            self.prefix = "*"

    def handle_endtag(self, tag):
        if tag in self._VOID:
            return
        if not self.skip_stack:
            return
        skip = self.skip_stack.pop()
        if skip:
            self.skip_depth -= 1
            return
        if self.skip_depth:
            return
        if tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append(_clean_ws("".join(self.cell)).replace("|", "/"))
            self.cell = None
            return
        if tag == "tr" and self.row is not None:
            if self.row:
                self.blocks.append("| " + " | ".join(self.row) + " |")
                if self.table_rows == 0:
                    self.blocks.append("|" + "---|" * len(self.row))
                self.table_rows += 1
            self.row = None
            return
        if tag == "pre":
            text = "".join(self.buf).strip("\n")
            self.buf = []
            self.pre -= 1
            if text.strip():
                self.blocks.append("```\n" + text + "\n```")
            return
        if tag in ("ol", "ul") and self.ol_counters:
            self.ol_counters.pop()
        if tag == "figure" and self.figure:
            self.figure -= 1
        if tag in _BLOCK or re.fullmatch(r"h[1-6]", tag):
            if self.prefix == "*":
                text = _clean_ws("".join(self.buf))
                self.buf = []
                self.prefix = ""
                if text:
                    self.blocks.append(f"*{text}*")
            else:
                self._flush()

    def handle_data(self, data):
        if self.skip_depth:
            return
        if self.cell is not None:
            self.cell.append(data)
        else:
            self.buf.append(data)

    def close(self):
        super().close()
        self._flush()


def _join_blocks(blocks: list[str]) -> str:
    out = []
    for b in blocks:
        if out and b.startswith("|") and out[-1].startswith("|"):
            out[-1] += "\n" + b  # рядки таблиці — без порожніх рядків між ними
        else:
            out.append(b)
    return "\n\n".join(out)


def _norm_title(s: str) -> str:
    s = re.sub(r"^(chapter|глава|розділ|part|частина|appendix|додаток)\s+\S+", "", s.strip(), flags=re.I)
    return re.sub(r"[\W\d_]+", "", s.lower())


# ---------- Рисунки ----------

def image_size(data: bytes) -> tuple[int, int] | None:
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", data[16:24])
        if data[:6] in (b"GIF87a", b"GIF89a"):
            return struct.unpack("<HH", data[6:10])
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            chunk = data[12:16]
            if chunk == b"VP8X":
                return 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
            if chunk == b"VP8 ":
                w, h = struct.unpack("<HH", data[26:30])
                return w & 0x3FFF, h & 0x3FFF
            if chunk == b"VP8L":
                b = data[21:25]
                w = 1 + (((b[1] & 0x3F) << 8) | b[0])
                h = 1 + (((b[3] & 0xF) << 10) | (b[2] << 2) | ((b[1] & 0xC0) >> 6))
                return w, h
        if data[:2] == b"\xff\xd8":
            i = 2
            while i < len(data):
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return w, h
                seg = struct.unpack(">H", data[i + 2:i + 4])[0]
                i += 2 + seg
    except (struct.error, IndexError):
        return None
    return None


def to_app_format(data: bytes, ext: str) -> tuple[bytes, str, str | None]:
    """Повертає (байти, розширення, попередження). Непідтримуване — у PNG через PyMuPDF."""
    if ext in APP_IMAGE_EXT:
        return data, ext, None
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return data, ext, f"{ext} не перетворено (немає PyMuPDF) — застосунок його не прийме"
    try:
        doc = fitz.open(stream=data, filetype=ext.lstrip("."))
        pix = doc[0].get_pixmap(dpi=150, alpha=False)
        return pix.tobytes("png"), ".png", None
    except Exception as exc:  # noqa: BLE001 — будь-який збій конвертера → лишаємо оригінал
        return data, ext, f"{ext} не перетворено ({exc})"


# ---------- Імена файлів ----------

def _safe(s: str, limit: int = 80) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", s)
    s = _clean_ws(s).rstrip(". ")
    return s[:limit].rstrip(". ") or "Без назви"


def _strip_label(title: str) -> str:
    t = re.sub(rf"^(chapter|глава|розділ|part|частина|appendix|додаток)\s+(\d+|{_ROMAN}|[A-ZА-Я])\b\s*[.:–—-]?\s*",
               "", title, flags=re.I)
    t = re.sub(r"^(\d+|[IVXLCDM]+)\s*[.:]\s+", "", t)
    t = re.sub(r"^(appendix|додаток)\s*[.:–—-]\s*", "", t, flags=re.I)  # «Appendix: Leftovers»
    return t.strip() or title


def _label_word(kind: str, title: str) -> str:
    cyr = bool(re.search(r"[а-яіїєґ]", title, re.I))
    m = re.match(r"^(chapter|глава|розділ|part|частина|appendix|додаток)\b", title, re.I)
    if m:
        return m.group(1).capitalize()
    return {"chapter": "Розділ" if cyr else "Chapter", "part": "Частина" if cyr else "Part",
            "appendix": "Додаток" if cyr else "Appendix"}.get(kind, "")


def names_for(e: Entry) -> tuple[str, str, str]:
    """(назва файлу без розширення, заголовок «#», тека рисунків)."""
    name = _strip_label(e.title)
    word = _label_word(e.kind, e.title)
    if e.kind == "chapter" and e.number:
        n = int(e.number)
        return _safe(f"{word} {n:02d} - {name}"), f"{word} {n}. {name}", f"ch{n:02d}"
    if e.kind == "part" and e.number:
        n = int(e.number)
        return _safe(f"{word} {n} - {name}"), f"{word} {n}. {name}", f"part{n}"
    if e.kind == "appendix" and e.number:
        return _safe(f"{word} {e.number} - {name}"), f"{word} {e.number}. {name}", f"app{e.number.lower()}"
    return _safe(f"{e.seq:02d} {e.title}"), e.title, f"x{e.seq:02d}"


# ---------- Команди ----------

def count_words(md: str) -> int:
    md = re.sub(r"```.*?```", " ", md, flags=re.S)
    md = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", md)
    return len(re.findall(r"\w+(?:[-'’]\w+)*", md))


@dataclass
class ImgRef:
    """Рисунок глави: [key] — для підрахунку повторів у книзі, [load] → (байти, розширення) або None."""
    key: str
    name: str
    load: Callable[[], tuple[bytes, str] | None]


class EpubSource:
    def __init__(self, path: Path):
        self.book = Book(path)
        self.title = self.book.title
        self.entries = build_entries(self.book)
        self.notes: list[str] = []

    def render(self, i: int) -> tuple[list[str], list[ImgRef]]:
        book = self.book
        blocks, paths = [], []
        for path, html in entry_slices(book, self.entries, i):
            p = _Md(path)
            p.feed(html)
            p.close()
            base = len(paths)
            paths.extend(p.images)
            blocks.extend(re.sub(r"\x00IMG(\d+)\x00", lambda m: f"\x00IMG{int(m.group(1)) + base}\x00", b)
                          for b in p.blocks)

        def loader(src):
            return lambda: (book.zip.read(src), posixpath.splitext(src)[1].lower()) if src in book.names else None

        refs = [ImgRef(p, posixpath.splitext(posixpath.basename(p))[0], loader(p)) for p in paths]
        return blocks, refs


# ---------- PDF ----------

MONO_FONT = re.compile(r"mono|courier|consol|menlo|inconsolata|sourcecode|source code|code", re.I)
CAPTION = re.compile(r"^(figure|fig\.|рис\.|рисунок|малюнок|ілюстрація)\s*\d+([.\-–‐]\d+)*", re.I)
BULLET = re.compile(r"^\s*[•●▪■◦‣·]\s*")
SOFT_HYPHENS = ("‐", "­")
SENTENCE_END = re.compile(r"[.!?:;\"”’)…]$")
# Поля сторінки, де живуть колонтитули: верх і низ, частка висоти.
BAND_TOP, BAND_BOTTOM = 0.08, 0.91
FIGURE_DPI = 150
# Сторінки відповідей до вправ і кросворди (Head First): назва великим шрифтом чи колонтитул.
ANSWER_TITLE = re.compile(r"\b(solutions?|crossword)\b", re.I)
ANSWER_BAND = re.compile(r"^\W*(\w+\s+){0,2}solutions?\W*$", re.I)
CLUSTER_GAP = 8            # pt: частини рисунка, ближчі за це, — один рисунок
MIN_CLUSTER_SHARE = 0.04   # частка площі сторінки: менше — значок, а не рисунок


@dataclass
class PLine:
    y0: float
    y1: float
    x0: float
    x1: float
    text: str
    size: float
    mono: bool
    italic: bool
    block: int
    style: tuple = ("", 0.0)
    # text — основний текст; heading — заголовок; small — дрібний підпис (таблиця, мітка схеми);
    # note — рукописна примітка чи декоративний напис; mono — код; band — колонтитул
    kind: str = "text"


@dataclass
class PImage:
    rect: tuple[float, float, float, float]
    xref: int


def _family(font: str) -> str:
    return re.split(r"[-,]", re.sub(r"^[A-Z]{6}\+", "", font))[0]


class PdfSource:
    """Книга PDF: глави — за закладками; текст — за стилями шрифтів книги; рисунки — вирізками сторінки."""

    def __init__(self, path: Path):
        try:
            import pymupdf
        except ImportError:
            try:
                import fitz as pymupdf
            except ImportError:
                sys.exit("Для PDF потрібен PyMuPDF: pip install pymupdf (запуск — python -P, не -I).")
        self.fz = pymupdf
        self.doc = pymupdf.open(path)
        title = (self.doc.metadata or {}).get("title") or path.stem
        self.title = re.sub(r"\s*\((for|для)\s+[^)]*\)\s*$", "", title.strip(), flags=re.I)
        self._lines: dict[int, list[PLine]] = {}
        self._images: dict[int, list[PImage]] = {}
        self._spans: dict[int, list[tuple[float, str]]] = {}
        self._band_text: dict[int, list[str]] = {}
        self._drawings: dict[int, list] = {}
        self.notes: list[str] = []
        self._read_all()
        self.entries = self._entries()

    # --- читання сторінок і статистика книги ---

    def _read_all(self):
        sizes: Counter = Counter()
        band: Counter = Counter()
        xrefs: Counter = Counter()
        self.vocab: set[str] = set()
        raw: dict[int, list[PLine]] = {}
        for pno, page in enumerate(self.doc):
            h = page.rect.height
            lines = []
            page_spans: list[tuple[float, str]] = []
            for b in page.get_text("dict")["blocks"]:
                if b.get("type") != 0:
                    continue
                for ln in b["lines"]:
                    spans = [s for s in ln["spans"] if s["text"].strip()]
                    if not spans:
                        continue
                    size = max(s["size"] for s in spans)
                    # верхні індекси (виноски) — дрібні цифри всередині рядка; пробіли-спани лишаються
                    text = "".join(s["text"] for s in ln["spans"]
                                   if not (s["size"] < size * 0.75 and s["text"].strip().isdigit()))
                    spans = [s for s in spans if not (s["size"] < size * 0.75 and s["text"].strip().isdigit())]
                    if not text.strip() or not spans:
                        continue
                    x0, y0, x1, y1 = ln["bbox"]
                    mono = all(MONO_FONT.search(s["font"]) for s in spans)
                    italic = all(("It" in s["font"] or "Italic" in s["font"] or s["flags"] & 2) for s in spans)
                    dom = max(spans, key=lambda s: len(s["text"].strip()))
                    style = (_family(dom["font"]), round(dom["size"] * 2) / 2)
                    lines.append(PLine(y0, y1, x0, x1, text, round(size, 1), mono, italic, b["number"], style))
                    for s in spans:
                        sizes[round(s["size"], 1)] += len(s["text"])
                        page_spans.append((s["size"], s["text"].strip()))
                    self.vocab.update(w.lower() for w in re.findall(r"[^\W\d_]+", text))
            self._spans[pno] = page_spans
            # деякі PDF малюють номер пункту списку двічі: окремим рядком на тому самому місці
            starts = {(round(ln.x0), round(ln.y0)): ln.text for ln in lines if len(ln.text.strip()) > 4}
            lines = [ln for ln in lines
                     if not (len(ln.text.strip()) <= 4
                             and starts.get((round(ln.x0), round(ln.y0)), "").startswith(ln.text.strip()))]
            raw[pno] = lines
            seen = set()
            self._band_text[pno] = []
            for ln in lines:
                if ln.y1 < h * BAND_TOP or ln.y0 > h * BAND_BOTTOM:
                    self._band_text[pno].append(_clean_ws(ln.text))
                    key = _band_key(ln.text)
                    if key not in seen:
                        band[key] += 1
                        seen.add(key)
            imgs = []
            for info in page.get_image_info(xrefs=True):
                imgs.append(PImage(tuple(info["bbox"]), info.get("xref", 0)))
            for x in {i.xref for i in imgs}:
                xrefs[x] += 1
            self._images[pno] = imgs
        if sum(sizes.values()) < 200 * max(1, self.doc.page_count) * 0.3:
            sys.exit("У PDF майже немає тексту — схоже на скан. Потрібне розпізнавання (OCR), "
                     "наприклад `ocrmypdf книга.pdf книга-ocr.pdf`, потім — цей скрипт на новому файлі.")
        self.body = sizes.most_common(1)[0][0] if sizes else 10.0
        self.xref_uses = xrefs
        self._classify_styles(raw)
        for pno, lines in raw.items():
            h = self.doc[pno].rect.height
            keep = []
            for ln in lines:
                if ln.kind == "band":
                    continue
                in_band = ln.y1 < h * BAND_TOP or ln.y0 > h * BAND_BOTTOM
                if in_band and ln.size <= self.body * 1.05:
                    key = _band_key(ln.text)
                    if not key or band[key] >= 3 or "|" in ln.text or re.search(r"^\d+\s|\s\d+$", ln.text.strip()):
                        continue  # колонтитул чи номер сторінки
                keep.append(ln)
            self._lines[pno] = keep

    def _classify_styles(self, raw: dict[int, list[PLine]]):
        """Роль кожного стилю (шрифт + розмір) — за тим, як він поводиться в усій книзі.

        Основний текст — довгі рядки розміром близько основного. Заголовок — більший шрифт,
        що стоїть на лівому полі тексту чи по центру. Більший шрифт деінде — рукописні примітки,
        написи на схемах, декор: у текст не йдуть. Дрібніший без довгих рядків — таблиці й мітки:
        у текст, якщо не лежать на рисунку.
        """
        st: dict[tuple, dict] = {}

        def in_band(pno, ln):
            h = self.doc[pno].rect.height
            return ln.y1 < h * BAND_TOP or ln.y0 > h * BAND_BOTTOM

        for pno, lines in raw.items():
            w = self.doc[pno].rect.width
            for ln in lines:
                s = st.setdefault(ln.style, {"chars": 0, "lines": 0, "w": 0.0, "band": 0, "aligned": 0, "mono": 0})
                s["chars"] += len(ln.text.strip())
                s["lines"] += 1
                s["w"] += (ln.x1 - ln.x0) / w
                s["band"] += in_band(pno, ln)
                s["mono"] += ln.mono
        main = max(st, key=lambda k: st[k]["chars"])
        # поля тексту окремо для парних і непарних сторінок (дзеркальна верстка)
        cols = {}
        for parity in (0, 1):
            x0s = [round(ln.x0) for p, ls in raw.items() if p % 2 == parity for ln in ls
                   if ln.style == main and not in_band(p, ln)]
            x1s = sorted(ln.x1 for p, ls in raw.items() if p % 2 == parity for ln in ls
                         if ln.style == main and not in_band(p, ln))
            if x0s:
                cols[parity] = (Counter(x0s).most_common(1)[0][0], x1s[int(len(x1s) * 0.95)])
        for parity in (0, 1):
            cols.setdefault(parity, cols.get(1 - parity, (72.0, 432.0)))
        self._cols = cols
        for pno, lines in raw.items():
            for ln in lines:
                if not in_band(pno, ln) and self._aligned(pno, ln):
                    st[ln.style]["aligned"] += 1
        kinds = {}
        for key, s in st.items():
            ratio = key[1] / self.body
            cpl = s["chars"] / s["lines"]
            avg_w = s["w"] / s["lines"]
            if s["lines"] >= 5 and s["band"] >= 0.7 * s["lines"]:
                kinds[key] = "band"
            elif s["mono"] >= 0.5 * s["lines"]:
                kinds[key] = "mono" if 0.7 <= ratio <= 1.25 else "small"
            elif key == main or (0.8 <= ratio <= 1.2 and (cpl >= 35 or avg_w >= 0.4)) or (ratio <= 1.35 and cpl >= 50):
                kinds[key] = "text"
            elif ratio >= 1.08:
                kinds[key] = "heading" if s["aligned"] >= 0.6 * s["lines"] else "note"
            else:
                kinds[key] = "small"
        self.style_kinds = kinds
        for lines in raw.values():
            for ln in lines:
                ln.kind = kinds[ln.style]
                if ln.kind == "band":
                    continue
                if ln.mono:  # моноширинний: код, якщо розміром як текст; дрібний — мітка
                    ln.kind = "mono" if 0.7 <= ln.style[1] / self.body <= 1.25 else "small"
                elif ln.kind == "mono":
                    ln.kind = "small"

    def _aligned(self, pno, ln) -> bool:
        """Рядок на лівому полі тексту чи по центру колонки."""
        left, right = self._cols[pno % 2]
        if abs(ln.x0 - left) <= 6:
            return True
        return abs((ln.x0 + ln.x1) / 2 - (left + right) / 2) <= 12 and ln.x1 - ln.x0 < 0.9 * (right - left)

    def _entries(self) -> list[Entry]:
        root: list[TocNode] = []
        stack: list[tuple[int, list[TocNode]]] = [(0, root)]
        for item in self.doc.get_toc(simple=False):
            level, title, page = item[0], item[1], item[2]
            dest = item[3] if len(item) > 3 else {}
            if page < 1:
                continue
            to = dest.get("to") if isinstance(dest, dict) else None
            y = max(0.0, float(to.y)) if to is not None else 0.0
            node = TocNode(_clean_ws(title), str(page), str(int(y)))
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack[-1][1].append(node)
            stack.append((level, node.children))
        entries = []
        for kind, node in flatten(root):
            e = Entry(0, kind, node.title, node.path, node.frag)
            e.spine_idx = int(node.path) - 1
            e.offset = int(node.frag)
            e.number = _number(kind, node.title, "")
            entries.append(e)
        entries.sort(key=lambda e: (e.spine_idx, e.offset))
        self._relocate(entries)
        entries.sort(key=lambda e: (e.spine_idx, e.offset))
        letters = iter("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        used = {e.number for e in entries if e.kind == "appendix" and e.number}
        for i, e in enumerate(entries, 1):
            e.seq = i
            if e.kind == "appendix" and not e.number:
                e.number = next(x for x in letters if x not in used)
                used.add(e.number)
        return entries

    def _relocate(self, entries: list[Entry]):
        """Закладки бувають хибні (кілька глав на одній сторінці, зсув на 10+ сторінок).

        Сторінка закладки має містити назву великим шрифтом. Ні — шукаємо найближчу сторінку
        після попередньої глави, де назва набрана великим шрифтом (і, якщо є, велика цифра номера).
        Титульні сторінки до першої глави не чіпаємо.
        """
        first = next((k for k, e in enumerate(entries) if e.kind == "chapter"), None)
        if first is None:
            return
        n = self.doc.page_count
        big = [re.sub(r"[\W\d_]+", "", "".join(t for s, t in self._spans.get(p, []) if s >= self.body * 1.6).lower())
               for p in range(n)]
        nums = [{t for s, t in self._spans.get(p, []) if s >= self.body * 3} for p in range(n)]
        prev = entries[first].spine_idx - 1
        for e in entries[first:]:
            t = _norm_title(e.title)
            if len(t) < 4:
                prev = max(prev, e.spine_idx)
                continue
            if e.spine_idx > prev and any(0 <= p < n and t in big[p] for p in (e.spine_idx, e.spine_idx + 1)):
                prev = e.spine_idx
                continue
            cands = [p for p in range(prev + 1, n) if t in big[p]]
            strong = [p for p in cands if e.number and e.number in nums[p]]
            pool = strong or cands
            if pool:
                p = min(pool, key=lambda p: abs(p - e.spine_idx))
                self.notes.append(f"закладка «{e.title}» вела на с. {e.spine_idx + 1}, глава починається на с. {p + 1}")
                e.spine_idx, e.offset = p, 0
            prev = max(prev, e.spine_idx)

    # --- глава → блоки Markdown ---

    def _answer_page(self, pno) -> bool:
        """Сторінка відповідей до вправ чи кросворд: дублює вправу, для слухання — шум."""
        if any(ANSWER_BAND.match(t) for t in self._band_text.get(pno, [])):
            return True
        return any(ln.size >= self.body * 1.6 and len(ln.text.split()) <= 5 and ANSWER_TITLE.search(ln.text)
                   for ln in self._lines[pno])

    def render(self, i: int) -> tuple[list[str], list[ImgRef]]:
        e = self.entries[i]
        nxt = self.entries[i + 1] if i + 1 < len(self.entries) else None
        last_page = nxt.spine_idx if nxt else self.doc.page_count - 1
        blocks: list[str] = []
        refs: list[ImgRef] = []
        state = {"before_body": True, "code": None}
        skipped = 0
        for pno in range(e.spine_idx, last_page + 1):
            top = e.offset - 3 if pno == e.spine_idx else -1
            bottom = nxt.offset - 3 if (nxt and pno == nxt.spine_idx) else 1e9
            if bottom <= 0:
                break
            if pno != e.spine_idx and self._answer_page(pno):
                skipped += 1
                continue
            lines = [ln for ln in self._lines[pno] if top <= ln.y0 < bottom]
            figures, taken = self._figures(pno, lines, top, bottom)
            items = [(self._order_key(pno, ln, lines), 0, ln) for ln in lines if id(ln) not in taken]
            items += [((0, f[1]), 1, f) for f in figures]
            items.sort(key=lambda t: (t[0], t[1]))
            self._emit(pno, items, blocks, refs, state)
        self._close_code(blocks, state)
        if skipped:
            self.notes.append(f"«{e.title}»: пропущено сторінок відповідей і кросвордів — {skipped}")
        blocks = [b for k, b in enumerate(blocks) if not (k and b.startswith("#") and b == blocks[k - 1])]
        return blocks, refs

    def _order_key(self, pno, ln, lines):
        """Бічна колонка (врізка праворуч від основного тексту) — після основного тексту сторінки."""
        mid = self.doc[pno].rect.width / 2
        if ln.kind not in ("text", "heading") or ln.x0 < mid - 10:
            return (0, ln.y0)
        same = [x for x in lines if x.block == ln.block]
        b0, b1, bx = min(x.y0 for x in same), max(x.y1 for x in same), min(x.x0 for x in same)
        beside = any(x.kind in ("text", "mono") and x.x0 < mid - 10 and x.x1 <= bx + 2 and x.y0 < b1 and x.y1 > b0
                     for x in lines)
        return (1, ln.y0) if beside else (0, ln.y0)

    def _page_drawings(self, pno):
        if pno not in self._drawings:
            self._drawings[pno] = self.doc[pno].get_drawings()
        return self._drawings[pno]

    def _figures(self, pno, lines, top, bottom):
        """Рисунки сторінки й рядки, що належать їм (у текст не йдуть).

        1) Підпис «Figure N»: рисунок — графіка над підписом (чи під ним).
        2) Без підпису: картинки, векторна графіка й примітки, що лежать поруч, — один рисунок;
           дрібні значки й оформлення (повторюється в книзі) — ні.
        """
        page = self.doc[pno]
        h, w = page.rect.height, page.rect.width
        imgs = [im for im in self._images[pno] if top <= im.rect[1] < bottom]
        drawings = None
        found = []
        captions = [ln for ln in lines if _is_caption(ln) and self._block_first(pno, ln)]
        for cap in captions:
            text_above = [ln.y1 for ln in lines if ln.y1 <= cap.y0 - 2 and not _is_caption(ln)]
            y0 = max(text_above) + 2 if text_above else max(top, h * BAND_TOP)
            region = (0, y0, w, cap.y0 - 1)
            rect = self._graphics_in(pno, region, imgs, drawings)
            if rect is None:  # підпис над рисунком
                text_below = [ln.y0 for ln in lines if ln.y0 >= cap.y1 + 2 and ln.block != cap.block]
                y1 = min(text_below) - 2 if text_below else min(bottom, h * BAND_BOTTOM)
                rect = self._graphics_in(pno, (0, cap.y1 + 1, w, y1), imgs, drawings)
            if rect is not None and rect[3] - rect[1] > 20:
                found.append((rect, [], "png"))
        captioned = [f[0] for f in found]
        taken: set[int] = set()
        for bbox, members in self._clusters(pno, lines, imgs, captioned, top, bottom):
            inside = [ln for ln in lines if _center_in(ln, bbox)]
            img_rects = [r for r, k in members if k == "img"]
            blanks = []
            for ln in inside:
                lr = (ln.x0, ln.y0, ln.x1, ln.y1)
                if ln.kind in ("small", "mono", "note") or (ln.kind == "heading" and not self._aligned(pno, ln)):
                    taken.add(id(ln))
                elif ln.kind == "text" and len(ln.text.strip()) < 40 and any(_contains(r, lr) for r in img_rects):
                    taken.add(id(ln))  # короткий напис поверх картинки
                elif not _is_caption(ln):
                    blanks.append(lr)  # текст уже в абзацах: на рисунку — прибрати
            found.append((bbox, blanks, "jpg" if img_rects else "png"))
        out = []
        for k, (rect, blanks, fmt) in enumerate(found):
            out.append((pno, rect[1], rect, f"p{pno + 1:03d}_{k + 1}", blanks, fmt))
        return out, taken

    def _clusters(self, pno, lines, imgs, captioned, top, bottom):
        """Рисунки без підпису: групи близьких картинок, векторної графіки й приміток."""
        page = self.doc[pno]
        h, w = page.rect.height, page.rect.width
        area = w * h
        members = []
        for im in imgs:
            if any(_overlap(im.rect, r) for r in captioned):
                continue
            # значок, що повторюється в книзі, сам рисунком не є, але рамку рисунка поруч розширює
            members.append((im.rect, "thin" if self.xref_uses.get(im.xref, 0) >= DECOR_MIN_USES else "img"))
        boxed = [(x.x0, x.y0, x.x1, x.y1) for x in lines if x.kind != "note"]
        for d in self._page_drawings(pno):
            r = d.get("rect")
            if r is None:
                continue  # пряма лінія має нульову ширину чи висоту — це теж графіка
            rr = (r.x0, r.y0, r.x1, r.y1)
            if not (top <= r.y0 < bottom) or r.y1 < h * BAND_TOP or r.y0 > h * BAND_BOTTOM:
                continue
            if r.width * r.height > 0.6 * area or any(_overlap(rr, c) for c in captioned):
                continue
            items = d.get("items") or []
            simple = len(items) == 1 and items[0][0] in ("re", "qu")
            # рамка врізки, клітинка чи смуга заголовка таблиці — оформлення, не рисунок
            if simple and (r.width >= 0.45 * w or any(_contains(rr, b) for b in boxed)):
                continue
            members.append((rr, "thin" if min(r.width, r.height) < 2 else "draw"))
        for ln in lines:  # примітки й мітки схем тягнуться до графіки поруч; код — ні
            if ln.kind in ("note", "small"):
                members.append(((ln.x0, ln.y0, ln.x1, ln.y1), ln.kind))
        groups = [(b, ms) for b, ms in _merge_rects(members, CLUSTER_GAP) if {k for _, k in ms} & {"img", "draw"}]
        # части однієї схеми (дерево й дужка з приміткою поруч) — один рисунок
        merged = _merge_rects([(b, ms) for b, ms in groups], CLUSTER_GAP * 4)
        for bbox, parts in merged:
            ms = [m for _, part in parts for m in part]
            big_img = any(k == "img" and min(r[2] - r[0], r[3] - r[1]) * FIGURE_DPI / 72 >= MIN_FIGURE_SIDE
                          for r, k in ms)
            if (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]) < MIN_CLUSTER_SHARE * area and not big_img:
                continue
            x0, y0, x1, y1 = bbox
            yield (max(0, x0 - 4), max(0, y0 - 4, top), min(w, x1 + 4), min(h, y1 + 4, bottom)), ms

    def _graphics_in(self, pno, region, imgs, drawings):
        rx0, ry0, rx1, ry1 = region
        if ry1 - ry0 < 15:
            return None
        rects = [im.rect for im in imgs if im.rect[1] >= ry0 - 4 and im.rect[3] <= ry1 + 4]
        if not rects:
            for d in self._page_drawings(pno):
                r = d.get("rect")
                if r is not None and r.y0 >= ry0 - 4 and r.y1 <= ry1 + 4 and (r.width > 2 or r.height > 2):
                    rects.append((r.x0, r.y0, r.x1, r.y1))
            # текст усередині рисунка (підписи блоків схеми) теж належить рисунку
            if rects:
                rects += [(ln.x0, ln.y0, ln.x1, ln.y1) for ln in self._lines[pno] if ln.y0 >= ry0 and ln.y1 <= ry1]
        if not rects:
            return None
        x0 = max(rx0, min(r[0] for r in rects) - 4)
        y0 = max(ry0, min(r[1] for r in rects) - 4)
        x1 = min(rx1, max(r[2] for r in rects) + 4)
        y1 = min(ry1, max(r[3] for r in rects) + 4)
        return (x0, y0, x1, y1)

    def _block_first(self, pno, ln) -> bool:
        same = [x for x in self._lines[pno] if x.block == ln.block]
        return bool(same) and same[0] is ln

    def _figure_ref(self, pno, rect, name, blanks=(), fmt="png") -> ImgRef:
        def load():
            pix = self.doc[pno].get_pixmap(dpi=FIGURE_DPI, clip=self.fz.Rect(*rect), alpha=False)
            k = FIGURE_DPI / 72
            for b in blanks:
                ir = self.fz.IRect(int(b[0] * k) - 1, int(b[1] * k) - 1, int(b[2] * k) + 2, int(b[3] * k) + 2) & pix.irect
                if not ir.is_empty:
                    pix.set_rect(ir, (255, 255, 255))
            if fmt == "jpg":
                return pix.tobytes("jpg", jpg_quality=85), ".jpg"
            return pix.tobytes("png"), ".png"
        return ImgRef(f"fig:{name}", name, load)

    def _emit(self, pno, items, blocks, refs, state):
        para: list[PLine] = []
        cur_block = None

        def flush():
            nonlocal para
            if para:
                self._paragraph(para, blocks, state)
            para = []

        for _, kind, item in items:
            if kind == 1:
                flush()
                self._close_code(blocks, state)
                _, _, rect, name, blanks, fmt = item
                refs.append(self._figure_ref(pno, rect, name, blanks, fmt))
                blocks.append(f"\x00IMG{len(refs) - 1}\x00")
                continue
            ln: PLine = item
            if ln.kind in ("note", "band"):
                continue  # примітка без рисунка поруч — у текст не йде
            if ln.kind == "mono":
                flush()
                state["code"] = state["code"] or []
                state["code"].append(ln)
                continue
            self._close_code(blocks, state)
            if (ln.block != cur_block or BULLET.match(ln.text)
                    or (para and (para[-1].kind == "heading") != (ln.kind == "heading"))):
                flush()
                cur_block = ln.block
            para.append(ln)
        flush()

    def _close_code(self, blocks, state):
        code = state.get("code")
        if not code:
            return
        left = min(c.x0 for c in code)
        rows = []
        for c in code:
            indent = int(round((c.x0 - left) / max(c.size * 0.6, 1)))
            rows.append(" " * indent + c.text.rstrip())
        blocks.append("```\n" + "\n".join(rows) + "\n```")
        state["code"] = None
        state["before_body"] = False

    def _paragraph(self, lines: list[PLine], blocks: list[str], state):
        text = self._join(lines)
        if not text:
            return
        ratio = max(ln.style[1] for ln in lines) / self.body
        if lines[0].kind == "heading" and len(text) < 200:
            if state["before_body"]:
                return  # мітка й назва глави на першій сторінці — вони вже в «#»
            level = 3 if ratio >= 1.6 else 4 if ratio >= 1.3 else 5
            blocks.append("#" * level + " " + text)
            return
        size = max(ln.size for ln in lines)
        if size < self.body * 0.88 and re.match(r"^(\d+|\*)\s", text) and lines[0].y0 > 0:
            return  # виноска внизу сторінки
        state["before_body"] = False
        if _is_caption(lines[0]):
            blocks.append(f"*{text}*")
            return
        bullet = BULLET.match(text)
        if bullet:
            blocks.append("- " + text[bullet.end():])
            return
        # абзац, розірваний сторінкою чи блоком верстки: попередній не закінчив речення
        # і цей іде з малої літери, або попередній — довгий рядок (не мітка й не термін)
        # рисунок посеред речення (зверху наступної сторінки) — абзац склеюється, рисунок іде після нього
        k = len(blocks) - 1
        while k >= 0 and blocks[k].startswith("\x00IMG") and text[:1].islower():
            k -= 1
        prev = blocks[k] if k >= 0 else ""
        if (prev[:1].isalpha() and not SENTENCE_END.search(prev)
                and (text[:1].islower() or (len(prev) >= 60 and k == len(blocks) - 1))):
            blocks[k] = prev + " " + text
            return
        blocks.append(text)

    def _join(self, lines: list[PLine]) -> str:
        out = ""
        for ln in lines:
            t = _clean_ws(ln.text)
            if not out:
                out = t
                continue
            if out.endswith(SOFT_HYPHENS):
                out = out[:-1] + t
            elif out.endswith("-") and t[:1].islower():
                head = re.search(r"([^\W\d_]+)-$", out)
                tail = re.match(r"[^\W\d_]+", t)
                if head and tail and (head.group(1) + tail.group(0)).lower() in self.vocab:
                    out = out[:-1] + t  # перенос слова
                else:
                    out = out + t  # справжній дефіс: «self-denigrating»
            else:
                out = out + " " + t
        return out.strip()


def _is_caption(ln: PLine) -> bool:
    """«Figure 4-1. Назва» чи курсивом; але не абзац «Figure 10-2 illustrates…»."""
    m = CAPTION.match(ln.text.strip())
    if not m:
        return False
    return ln.italic or bool(re.match(r"\s*[.:–—-]", ln.text.strip()[m.end():]))


def _band_key(text: str) -> str:
    return re.sub(r"[\d\s|]+", " ", text).strip().lower()


def _overlap(a, b) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def _contains(outer, inner, pad: float = 2) -> bool:
    return (inner[0] >= outer[0] - pad and inner[1] >= outer[1] - pad
            and inner[2] <= outer[2] + pad and inner[3] <= outer[3] + pad)


def _center_in(ln: PLine, r) -> bool:
    cx, cy = (ln.x0 + ln.x1) / 2, (ln.y0 + ln.y1) / 2
    return r[0] <= cx <= r[2] and r[1] <= cy <= r[3]


def _merge_rects(members, gap: float):
    """Групи прямокутників, що лежать ближче за gap один до одного: [(рамка, члени)]."""
    groups = [[(r, k)] for r, k in members]
    boxes = [tuple(r) for r, _ in members]
    changed = True
    while changed:
        changed = False
        i = 0
        while i < len(boxes):
            j = i + 1
            while j < len(boxes):
                a, b = boxes[i], boxes[j]
                if not (a[2] + gap < b[0] or b[2] + gap < a[0] or a[3] + gap < b[1] or b[3] + gap < a[1]):
                    boxes[i] = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
                    groups[i] += groups.pop(j)
                    boxes.pop(j)
                    changed = True
                else:
                    j += 1
            i += 1
    return list(zip(boxes, groups))


def cmd_list(src, as_json: bool):
    book, entries = src, src.entries
    rows = []
    for i, e in enumerate(entries):
        blocks, images = src.render(i)
        words = count_words(_join_blocks([b for b in blocks if not b.startswith("\x00IMG")]))
        rows.append({"seq": e.seq, "kind": e.kind, "number": e.number, "title": e.title,
                     "words": words, "images": len(images), "file": e.path})
    if as_json:
        print(json.dumps({"book": book.title, "entries": rows, "notes": src.notes}, ensure_ascii=False, indent=1))
        return
    print(f"Книга: {book.title}\n")
    print(f"{'#':>3}  {'тип':<9} {'слів':>6} {'рис':>4}  назва")
    for r in rows:
        print(f"{r['seq']:>3}  {r['kind']:<9} {r['words']:>6} {r['images']:>4}  {r['title']}")
    for note in src.notes:
        print(f"! {note}")


def cmd_split(src, out: Path, kinds: set[str], only: set[int] | None):
    book, entries = src, src.entries
    out.mkdir(parents=True, exist_ok=True)
    uses: dict[str, int] = {}
    rendered = {}
    for i in range(len(entries)):
        blocks, images = src.render(i)
        rendered[i] = (blocks, images)
        for key in {r.key for r in images}:
            uses[key] = uses.get(key, 0) + 1

    report, warnings = [], list(src.notes)
    for i, e in enumerate(entries):
        chosen = (e.seq in only) if only is not None else (e.kind in kinds)
        if not chosen:
            continue
        blocks, images = rendered[i]
        stem, heading, img_dir = names_for(e)
        # перший заголовок усередині — це назва глави; вона вже в «#»
        for k, b in enumerate(blocks):
            if b.startswith("#"):
                if _norm_title(b.lstrip("# ")) == _norm_title(heading) or _norm_title(e.title) in _norm_title(b):
                    blocks.pop(k)
                break
            if not b.startswith("\x00IMG"):
                break
        links: dict[int, str] = {}
        n_img = 0
        for k, ref in enumerate(images):
            if uses.get(ref.key, 0) >= DECOR_MIN_USES:
                continue
            loaded = ref.load()
            if loaded is None:
                continue
            data, ext = loaded
            size = image_size(data)
            if size and max(size) < MIN_FIGURE_SIDE:
                continue
            data, ext, warn = to_app_format(data, ext)
            if warn:
                warnings.append(f"{stem}: {ref.name} — {warn}")
            n_img += 1
            name = f"{n_img:02d}_{_safe(ref.name, 60).replace(' ', '_')}{ext}"
            target = out / "images" / img_dir / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            links[k] = f"images/{img_dir}/{name}"

        def img(m):
            k = int(m.group(1))
            return f"![]({links[k]})" if k in links else ""

        body = [re.sub(r"\x00IMG(\d+)\x00", img, b) for b in blocks]
        md = f"# {heading}\n\n" + _join_blocks([b for b in body if b.strip()]) + "\n"
        (out / f"{stem}.md").write_text(md, encoding="utf-8")
        words = count_words(md)
        report.append({"seq": e.seq, "kind": e.kind, "file": f"{stem}.md", "words": words,
                       "images": n_img, "image_dir": f"images/{img_dir}" if n_img else "",
                       "detailed_min": round(words * DETAILED_RATIO / TTS_WORDS_PER_MIN)})

    lines = [f"# {book.title}", "", "Розбито скілом book-chapters-import. «≈ хв» — переказ «Детальний» (30 % слів, 120 слів/хв).", "",
             "| # | Тип | Файл | Слів | Рисунків | ≈ хв |", "|---|---|---|---|---|---|"]
    for r in report:
        lines.append(f"| {r['seq']} | {r['kind']} | {r['file']} | {r['words']} | {r['images']} | {r['detailed_min']} |")
    total = sum(r["words"] for r in report)
    lines += ["", f"Разом: {len(report)} файлів, {total} слів, "
              f"≈ {round(total * DETAILED_RATIO / TTS_WORDS_PER_MIN)} хв у «Детальному»."]
    if warnings:
        lines += ["", "## Попередження", ""] + [f"- {w}" for w in warnings]
    (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    archive = pack_zip(out)
    print(json.dumps({"out": str(out), "zip": str(archive), "files": report, "warnings": warnings},
                     ensure_ascii=False, indent=1))


def pack_zip(out: Path) -> Path:
    """`<тека>.zip` поруч з текою, з текою-обгорткою всередині: його імпортує застосунок («Книги»)."""
    archive = out.parent / f"{out.name}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(out.rglob("*")):
            if f.is_file():
                # PNG і JPEG уже стиснені — зберігаємо як є, текст — стискаємо
                method = zipfile.ZIP_STORED if f.suffix.lower() in APP_IMAGE_EXT else zipfile.ZIP_DEFLATED
                z.write(f, f"{out.name}/{f.relative_to(out).as_posix()}", compress_type=method)
    return archive


def cmd_check(out: Path) -> int:
    """Файли глав готові для застосунку: один «#», без «##» поза кодом, рисунки на місці."""
    problems = []
    files = sorted(f for f in out.glob("*.md") if f.name != "README.md")
    for f in files:
        text = f.read_text(encoding="utf-8")
        fence, h1, h2 = False, 0, 0
        for line in text.split("\n"):
            if line.strip().startswith("```"):
                fence = not fence
                continue
            if fence:
                continue
            h1 += bool(re.match(r"#\s", line))
            h2 += bool(re.match(r"##\s", line))
        if h1 != 1:
            problems.append(f"{f.name}: заголовків «#» — {h1}, має бути 1")
        if h2:
            problems.append(f"{f.name}: є «##» ({h2}) — застосунок поділить файл на кілька глав")
        if fence:
            problems.append(f"{f.name}: незакритий блок коду")
        if "\x00" in text:
            problems.append(f"{f.name}: лишилась службова позначка рисунка")
        for link in re.findall(r"!\[[^\]]*\]\(([^)]*)\)", text):
            if not (out / link).is_file():
                problems.append(f"{f.name}: немає рисунка {link}")
        if count_words(text) < 20:
            problems.append(f"{f.name}: майже порожній ({count_words(text)} слів)")
    archive = out.parent / f"{out.name}.zip"
    if not archive.is_file():
        problems.append(f"немає архіву {archive.name} поруч з текою")
    else:
        with zipfile.ZipFile(archive) as z:
            bad = z.testzip()
            in_zip = {n.split("/", 1)[1] for n in z.namelist() if "/" in n}
        on_disk = {f.relative_to(out).as_posix() for f in out.rglob("*") if f.is_file()}
        if bad:
            problems.append(f"{archive.name}: пошкоджено {bad}")
        if in_zip != on_disk:
            problems.append(f"{archive.name}: не збігається з текою "
                            f"(лише в теці: {len(on_disk - in_zip)}, лише в архіві: {len(in_zip - on_disk)}) "
                            "— запусти split ще раз")
    print(json.dumps({"files": len(files), "problems": problems}, ensure_ascii=False, indent=1))
    return 1 if problems else 0


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("list")
    pl.add_argument("book", type=Path)
    pl.add_argument("--json", action="store_true")
    ps = sub.add_parser("split")
    ps.add_argument("book", type=Path)
    ps.add_argument("--out", type=Path, required=True)
    ps.add_argument("--kinds", default=",".join(DEFAULT_KINDS),
                    help=f"типи записів через кому з {', '.join(KINDS)}")
    ps.add_argument("--only", help="номери # з `list` через кому (замість --kinds)")
    pc = sub.add_parser("check")
    pc.add_argument("out", type=Path)
    args = ap.parse_args(argv)

    if args.cmd == "check":
        sys.exit(cmd_check(args.out))

    suffix = args.book.suffix.lower()
    if suffix == ".epub":
        src = EpubSource(args.book)
    elif suffix == ".pdf":
        src = PdfSource(args.book)
    else:
        sys.exit("Підтримуються EPUB і PDF.")
    if not src.entries:
        sys.exit("Зміст книги (закладки PDF чи зміст EPUB) порожній — глави не визначити.")
    if args.cmd == "list":
        cmd_list(src, args.json)
    else:
        kinds = {k.strip() for k in args.kinds.split(",") if k.strip()}
        bad = kinds - set(KINDS)
        if bad:
            sys.exit(f"Невідомі типи: {', '.join(sorted(bad))}")
        only = {int(x) for x in args.only.split(",")} if args.only else None
        cmd_split(src, args.out, kinds, only)


if __name__ == "__main__":
    main()
