import sys, importlib.util, pathlib
sys.stdout.reconfigure(encoding="utf-8")
spec = importlib.util.spec_from_file_location("bs", sys.argv[1]); bs = importlib.util.module_from_spec(spec); sys.modules["bs"] = bs; spec.loader.exec_module(bs)
src = bs.PdfSource(pathlib.Path(sys.argv[2]))
print("body", src.body, "cols", src._cols)
for k, v in sorted(src.style_kinds.items(), key=lambda kv: kv[1]): print("  ", v, k)
for p in map(int, sys.argv[3:]):
    print("== page", p)
    for ln in src._lines[p - 1]: print(f"   {ln.kind:7} {ln.style} b{ln.block} x{ln.x0:.0f}-{ln.x1:.0f} y{ln.y0:.0f} | {ln.text[:60]}")
