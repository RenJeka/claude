import sys, re, collections, random, pymupdf
sys.stdout.reconfigure(encoding="utf-8")
d = pymupdf.open(sys.argv[1]); rng = range(int(sys.argv[2]), int(sys.argv[3])); want = sys.argv[4:]
ex = collections.defaultdict(list)
for pno in rng:
    p = d[pno]
    for b in p.get_text("dict")["blocks"]:
        if b["type"]: continue
        for ln in b["lines"]:
            sp = [s for s in ln["spans"] if s["text"].strip()]
            if not sp: continue
            s0 = max(sp, key=lambda s: len(s["text"]))
            f = re.sub(r"^[A-Z]{6}\+", "", s0["font"]); key = f"{re.split(r'[-,]', f)[0]} {round(s0['size']*2)/2}"
            if any(key.startswith(w) for w in want):
                ex[key].append(f"p{pno+1} x{ln['bbox'][0]:.0f} y{ln['bbox'][1]:.0f} w{ln['bbox'][2]-ln['bbox'][0]:.0f} | {''.join(s['text'] for s in ln['spans'])[:90]}")
random.seed(1)
for k, v in ex.items():
    print("==", k, len(v))
    for s in (v if len(v) <= 8 else random.sample(v, 8)): print("   ", s)
