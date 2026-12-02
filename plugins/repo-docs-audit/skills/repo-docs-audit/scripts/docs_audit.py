"""Допоміжні перевірки скіла repo-docs-audit. Лише читання.

  python docs_audit.py links <git-pathspec>...  биті відносні посилання й абсолютні локальні шляхи
  python docs_audit.py skills <тека>...          description власних скілів: довжина, накази, переліки фраз

Запускати з кореня репозиторію. Документи беруться з `git ls-files`.
"""
import os
import re
import subprocess
import sys
from urllib.parse import unquote

sys.stdout.reconfigure(encoding="utf-8")

FENCE = re.compile(r"^(```|~~~).*?^\1", re.S | re.M)
INLINE = re.compile(r"`[^`\n]*`")
LINK = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
ABS = re.compile(r"(?<![\w/])(?:[A-Za-z]:\\\\?[\w$.\- ]+|file://)")


def git_files(specs):
    out = subprocess.run(["git", "ls-files", "-z", "--", *specs],
                         capture_output=True, check=True).stdout
    return [f for f in out.decode("utf-8").split("\0") if f.endswith(".md")]


def links(specs):
    broken, absolute = [], []
    for doc in git_files(specs):
        text = open(doc, encoding="utf-8", errors="replace").read()
        body = FENCE.sub("", text)
        for n, line in enumerate(body.splitlines(), 1):
            plain = INLINE.sub("", line)
            for m in LINK.finditer(plain):
                url = m.group(1)
                if re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I) or url.startswith("#"):
                    if url.lower().startswith("file:"):
                        absolute.append(f"{doc}:{n}  {url}")
                    continue
                target = unquote(url.split("#", 1)[0])
                path = os.path.normpath(os.path.join(os.path.dirname(doc), target))
                if not os.path.exists(path):
                    broken.append(f"{doc}:{n}  → {target}")
            for m in ABS.finditer(plain):
                absolute.append(f"{doc}:{n}  {m.group(0).strip()}")
    print(f"Биті посилання: {len(broken)}  (рядки — без блоків коду; якорі # не перевіряються)")
    print("\n".join(broken))
    print(f"Абсолютні локальні шляхи поза кодом: {len(absolute)}")
    print("\n".join(absolute))
    return 1 if broken else 0


ORDER = re.compile(r"вмика\S*|обов.язково|викликай|use when|trigger|фраз\S*", re.I)


def skills(dirs):
    for d in dirs:
        path = os.path.join(d, "SKILL.md")
        if not os.path.exists(path):
            print(f"немає SKILL.md: {d}")
            continue
        text = open(path, encoding="utf-8").read().replace("\r", "")
        parts = re.split(r"^---$", text, maxsplit=2, flags=re.M)
        fm = parts[1] if len(parts) > 2 else ""
        m = re.search(r"^description:(.*?)(?=^[a-z_-]+:|\Z)", fm, re.S | re.M)
        desc = re.sub(r"\s+", " ", re.sub(r"^\s*[>|]-?", "", m.group(1) if m else "")).strip().strip('"')
        flags = ", ".join(sorted({x.lower() for x in ORDER.findall(desc)}))
        print(f"{len(desc):5}  {os.path.basename(os.path.normpath(d))}  {flags}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("links", "skills"):
        print(__doc__)
        sys.exit(2)
    sys.exit({"links": links, "skills": skills}[sys.argv[1]](sys.argv[2:]))
