import sys, re, collections, pymupdf
sys.stdout.reconfigure(encoding="utf-8")
d = pymupdf.open(sys.argv[1]); rng = range(int(sys.argv[2]), int(sys.argv[3]))
st = collections.defaultdict(lambda: {"chars": 0, "lines": 0, "w": 0.0, "nearimg": 0, "x0": []})
for pno in rng:
    p = d[pno]; W = p.rect.width
    imgs = [pymupdf.Rect(i["bbox"]) for i in p.get_image_info()]
    for b in p.get_text("dict")["blocks"]:
        if b["type"]: continue
        for ln in b["lines"]:
            sp = [s for s in ln["spans"] if s["text"].strip()]
            if not sp: continue
            s0 = max(sp, key=lambda s: len(s["text"]))
            key = (re.split(r"[-,+]", s0["font"])[-1 if "+" in s0["font"] else 0][:22], round(s0["size"] * 2) / 2)
            r = pymupdf.Rect(ln["bbox"])
            x = st[key]; x["chars"] += sum(len(s["text"]) for s in sp); x["lines"] += 1; x["w"] += r.width / W
            x["nearimg"] += any((r + (-10, -10, 10, 10)).intersects(i) for i in imgs); x["x0"].append(round(r.x0))
tot = sum(v["chars"] for v in st.values())
for k, v in sorted(st.items(), key=lambda kv: -kv[1]["chars"])[:22]:
    x0 = collections.Counter(v["x0"]).most_common(1)[0]
    print(f"{k[0]:<22} {k[1]:>5} share {v['chars']/tot:6.1%} lines {v['lines']:>5} avgW {v['w']/v['lines']:.2f} chars/line {v['chars']/v['lines']:5.1f} nearimg {v['nearimg']/v['lines']:.2f} x0mode {x0}")
