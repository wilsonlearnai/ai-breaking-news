"""Copy a dry-run folder into docs/previews/<run>/ keeping only what is worth viewing (slides, drafts, reviews, sheet, summary)."""
import sys, shutil, pathlib, json
src, dst = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
KEEP = ("slide*.jpg", "sheet.jpg", "draft.json", "review.json", "post.json", "caption.txt")
shutil.rmtree(dst, ignore_errors=True); dst.mkdir(parents=True)
for n in ("summary.json", "telegram.log"):
    if (src / n).exists(): shutil.copy(src / n, dst / n)
for d in sorted(p for p in src.iterdir() if p.is_dir()):
    (dst / d.name).mkdir()
    for pat in KEEP:
        for f in d.glob(pat): shutil.copy(f, dst / d.name / f.name)
idx = {"run": dst.name, "stories": [{"dir": d.name, "files": sorted(f.name for f in d.iterdir())} for d in sorted(dst.iterdir()) if d.is_dir()]}
(dst / "index.json").write_text(json.dumps(idx, ensure_ascii=False, indent=1), "utf-8")
print(len(idx["stories"]), "stories packed")
