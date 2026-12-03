"""Ділить книгу EPUB на файли глав Markdown і теки рисунків.

Лише стандартна бібліотека Python; PyMuPDF (fitz), якщо є, перетворює
SVG і GIF на PNG.

  python book_split.py list  BOOK.epub [--json]
  python book_split.py split BOOK.epub --out DIR [--kinds chapter,part,appendix] [--only 6,21]
  python book_split.py check DIR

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


def flatten(nodes: list[TocNode]) -> list[tuple[str, TocNode]]:
    """Записи змісту в порядку читання. У частину заходимо; у главу — ні (там розділи глави)."""
    out = []
    for n in nodes:
        kind = classify(n.title, n.path)
        out.append((kind, n))
        child_kinds = {classify(c.title, c.path) for c in n.children}
        if kind in ("part", "other", "skip") and child_kinds & {"chapter", "part", "appendix"}:
            out.extend(flatten(n.children))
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


def render(book: Book, entries: list[Entry], i: int):
    parts = entry_slices(book, entries, i)
    blocks, images = [], []
    for path, html in parts:
        p = _Md(path)
        p.feed(html)
        p.close()
        base = len(images)
        images.extend(p.images)
        blocks.extend(re.sub(r"\x00IMG(\d+)\x00", lambda m: f"\x00IMG{int(m.group(1)) + base}\x00", b)
                      for b in p.blocks)
    return blocks, images


def cmd_list(book: Book, entries: list[Entry], as_json: bool):
    rows = []
    for i, e in enumerate(entries):
        blocks, images = render(book, entries, i)
        words = count_words(_join_blocks([b for b in blocks if not b.startswith("\x00IMG")]))
        rows.append({"seq": e.seq, "kind": e.kind, "number": e.number, "title": e.title,
                     "words": words, "images": len(images), "file": e.path})
    if as_json:
        print(json.dumps({"book": book.title, "entries": rows}, ensure_ascii=False, indent=1))
        return
    print(f"Книга: {book.title}\n")
    print(f"{'#':>3}  {'тип':<9} {'слів':>6} {'рис':>4}  назва")
    for r in rows:
        print(f"{r['seq']:>3}  {r['kind']:<9} {r['words']:>6} {r['images']:>4}  {r['title']}")


def cmd_split(book: Book, entries: list[Entry], out: Path, kinds: set[str], only: set[int] | None):
    out.mkdir(parents=True, exist_ok=True)
    uses: dict[str, int] = {}
    rendered = {}
    for i in range(len(entries)):
        blocks, images = render(book, entries, i)
        rendered[i] = (blocks, images)
        for p in set(images):
            uses[p] = uses.get(p, 0) + 1

    report, warnings = [], []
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
        for k, src in enumerate(images):
            if src not in book.names or uses.get(src, 0) >= DECOR_MIN_USES:
                continue
            data = book.zip.read(src)
            size = image_size(data)
            if size and max(size) < MIN_FIGURE_SIDE:
                continue
            ext = posixpath.splitext(src)[1].lower()
            data, ext, warn = to_app_format(data, ext)
            if warn:
                warnings.append(f"{stem}: {posixpath.basename(src)} — {warn}")
            n_img += 1
            name = f"{n_img:02d}_{_safe(posixpath.splitext(posixpath.basename(src))[0], 60).replace(' ', '_')}{ext}"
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
    pl.add_argument("epub", type=Path)
    pl.add_argument("--json", action="store_true")
    ps = sub.add_parser("split")
    ps.add_argument("epub", type=Path)
    ps.add_argument("--out", type=Path, required=True)
    ps.add_argument("--kinds", default=",".join(DEFAULT_KINDS),
                    help=f"типи записів через кому з {', '.join(KINDS)}")
    ps.add_argument("--only", help="номери # з `list` через кому (замість --kinds)")
    pc = sub.add_parser("check")
    pc.add_argument("out", type=Path)
    args = ap.parse_args(argv)

    if args.cmd == "check":
        sys.exit(cmd_check(args.out))

    if args.epub.suffix.lower() != ".epub":
        sys.exit("Підтримується лише EPUB. PDF — пізніше.")
    book = Book(args.epub)
    entries = build_entries(book)
    if not entries:
        sys.exit("Зміст книги порожній або не знайдено — глави не визначити.")
    if args.cmd == "list":
        cmd_list(book, entries, args.json)
    else:
        kinds = {k.strip() for k in args.kinds.split(",") if k.strip()}
        bad = kinds - set(KINDS)
        if bad:
            sys.exit(f"Невідомі типи: {', '.join(sorted(bad))}")
        only = {int(x) for x in args.only.split(",")} if args.only else None
        cmd_split(book, entries, args.out, kinds, only)


if __name__ == "__main__":
    main()
