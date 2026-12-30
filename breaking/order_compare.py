"""Preview only (nothing posted): re-run just the FRONT photo choice of saved posts under the old and the new search order.
usage: order_compare.py <request.json> <outdir>   request: {"posts": ["<posts dir name>", ...]}
Uses each saved draft.json's queries; photo-reuse check is switched off so both orders see the same candidates. Credits = distinct Serper queries."""
import sys, os, json, shutil, pathlib, tempfile
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import assemble as a, imgsearch
from PIL import Image
a.recently_used = lambda im: False
ROOT = pathlib.Path(__file__).resolve().parent.parent
req = json.load(open(sys.argv[1])); out = pathlib.Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
rows = []
for d in req["posts"]:
    src = ROOT / "posts" / d
    s = json.load(open(src / "draft.json"))["slides"][0]
    arts = json.load(open(src / "sources.json")); src_txt = " ".join(x["title"] + " " + x["text"] for x in arts)
    row = {"post": d[:40], "front_query": s.get("front_query"), "bg_query": s.get("bg_query"), "face": s.get("face")}
    for mode in ("old", "new"):
        os.environ["SEARCH_ORDER"] = mode
        imgsearch._SERPER_CACHE.clear(); imgsearch._SERP_CACHE.clear(); imgsearch.TRACE.clear()
        tmp = pathlib.Path(tempfile.mkdtemp())
        try: front, back, cut = a.poster_images(dict(s), [], tmp, src_txt)
        except Exception as e: front = back = cut = None; row[mode + "_error"] = str(e)[:100]
        row[mode] = {"front": front and front.get("credit"), "front_src": front and str(front.get("_src"))[:110], "cutout": bool(cut), "back": back and back.get("credit"), "serper_credits": len(imgsearch._SERPER_CACHE)}
        if front:
            try:
                im = Image.open(front["path"]).convert("RGB"); im.thumbnail((500, 500)); im.save(out / f"{len(rows)+1:02d}-{mode}.jpg", quality=80)
            except Exception: pass
    rows.append(row); print(json.dumps(row, ensure_ascii=False))
(out / "summary.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
