import sys, importlib.util, pathlib
sys.stdout.reconfigure(encoding="utf-8")
spec = importlib.util.spec_from_file_location("bs", sys.argv[1]); bs = importlib.util.module_from_spec(spec); sys.modules["bs"] = bs; spec.loader.exec_module(bs)
src = bs.PdfSource(pathlib.Path(sys.argv[2]))
for p in map(int, sys.argv[3:]):
    pno = p - 1; lines = src._lines[pno]
    imgs = src._images[pno]
    for bbox, ms in src._clusters(pno, lines, imgs, [], -1, 1e9):
        print(f"p{p} cluster {tuple(round(v) for v in bbox)}: " + ", ".join(f"{k}{tuple(round(v) for v in r)}" for r, k in ms if k != 'note')[:600])
    page = src.doc[pno]
    for d in src._page_drawings(pno):
        r = d["rect"]; print("   drawing", tuple(round(v) for v in r), [i[0] for i in d["items"]][:6])
