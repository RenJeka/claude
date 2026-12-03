import sys, re, difflib, pathlib
sys.stdout.reconfigure(encoding="utf-8")
a, b = map(pathlib.Path, sys.argv[1:3])
def words(p):
    t = p.read_text(encoding="utf-8")
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)
    return re.findall(r"\w+", t.lower())
worst = []
for f in sorted(a.glob("*.md")):
    if f.name == "README.md": continue
    wa, wb = words(f), words(b / f.name)
    sm = difflib.SequenceMatcher(None, wa, wb, autojunk=False)
    worst.append((round(sm.ratio(), 3), f.name, len(wa), len(wb)))
for r in sorted(worst)[:8]: print(r)
print("min", min(worst)[0], "avg", round(sum(r[0] for r in worst)/len(worst), 3))
