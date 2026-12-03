import sys, re, pathlib
sys.stdout.reconfigure(encoding="utf-8")
for f in sys.argv[1:]:
    t = pathlib.Path(f).read_text(encoding="utf-8")
    nocode = re.sub(r"```.*?```", "", t, flags=re.S)
    heads = re.findall(r"^#{3,6} .*", nocode, re.M)
    words = len(re.findall(r"\w+", re.sub(r"!\[[^\]]*\]\([^)]*\)", "", nocode)))
    print(pathlib.Path(f).name, "| headings", len(heads), "| code", t.count("```") // 2, "| images", t.count("!["), "| words", words,
          "| first sentence", "What if your problem is simple" in t)
