"""Photos + post.json + caption + JPG render for one checked draft. No AI.
usage: python breaking/assemble.py <outdir>      (CLI unchanged from v1)

v2 (design-v2, 11 Dec 2026):
- passes the writer's per-slide layout fields through to build.py
  (kicker, layout, rows, cols, events, attr, body, headline)
- faces: a slide may name a public figure in "face" (English Wikipedia title,
  e.g. "Jensen_Huang"). Code fetches that page's lead photo (Wikimedia Commons,
  credit 图片：Wikimedia Commons). Only used if the person's name appears in the
  source text (no invented people). The writer must never put a non-accused
  person's face next to allegations; verify.py checks that rule.
- article photos: logo/flat graphic cards are rejected by a colour test;
  near-duplicates (same photo, other outlet) are dropped by an average hash.
- a photo reused on a second slide gets a different crop instead of the old chip art.
"""
import json, io, os, re, sys, pathlib, subprocess, urllib.request, urllib.parse, datetime as dt
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent
UA = {"User-Agent": "ai-breaking-news/1.0 (news carousel renderer)"}
KICK = {"MY": "AI 快讯 · 马来西亚", "GL": "AI 快讯 · 全球"}
HANDLE = os.environ.get("IG_HANDLE", "@news_beyondai")
COVER = re.compile(r"\b(cover|magazine|front[ -]page)\b|封面|杂志", re.I)
REUSE_CROPS = [[150, 50, 35], [170, 30, 40], [170, 70, 40]]

def fetch(url):
    return Image.open(io.BytesIO(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25).read())).convert("RGB")

def flat_card(im):
    """Logo / text cards: a few colours cover most of the image. Real photos don't."""
    q = im.resize((64, 64)).quantize(16)
    counts = sorted(q.getcolors() or [], reverse=True)
    return sum(c for c, _ in counts[:2]) / 4096 > 0.55

def ahash(im):
    g = im.resize((8, 8)).convert("L"); px = list(g.getdata()); m = sum(px) / 64
    return sum(1 << i for i, p in enumerate(px) if p > m)

def article_photos(out):
    got, hashes = [], []
    for o in json.loads((out / "og_images.json").read_text()):
        if COVER.search(o["url"] + " " + o.get("alt", "") + " " + o.get("caption", "")):
            continue  # magazine covers / front pages: their mastheads clash with our text
        try:
            im = fetch(o["url"])
            if im.width < 800 or flat_card(im): continue
            if im.width / im.height < 0.9: continue  # portrait article images are mostly magazine covers / posters / infographics
            h = ahash(im)
            if any(bin(h ^ x).count("1") <= 6 for x in hashes): continue  # same photo, other outlet
            hashes.append(h)
            p = out / f"photo{len(got)+1}.jpg"; im.save(p, quality=90)
            got.append({"path": str(p), "credit": f"图片：{o['outlet']}", "_src": o["url"]})
        except Exception as e:
            print("photo failed", o["url"][:80], e, file=sys.stderr)
    return got

def face_photo(title, out, src_txt):
    """Lead image of an English Wikipedia page (Wikimedia Commons). Name must be in the sources."""
    name = title.replace("_", " ")
    if name.split()[-1].lower() not in src_txt.lower():
        print("face skipped (not in sources):", name, file=sys.stderr); return None
    try:
        q = urllib.parse.urlencode({"action": "query", "prop": "pageimages", "piprop": "original",
                                    "titles": title, "format": "json", "redirects": 1})
        pages = json.loads(urllib.request.urlopen(urllib.request.Request(
            f"https://en.wikipedia.org/w/api.php?{q}", headers=UA), timeout=20).read())["query"]["pages"]
        url = next(iter(pages.values())).get("original", {}).get("source")
        if not url or url.lower().endswith((".svg", ".png")): return None
        im = fetch(url)
        if im.width < 600: return None
        p = out / f"face_{re.sub(r'[^A-Za-z0-9]', '', title)}.jpg"; im.save(p, quality=90)
        return {"path": str(p), "credit": "图片：Wikimedia Commons", "_src": url, "face": True}
    except Exception as e:
        print("face failed", title, e, file=sys.stderr); return None

def main():
    out = pathlib.Path(sys.argv[1]).resolve()
    d = json.loads((out / "draft.json").read_text("utf-8"))
    arts = json.loads((out / "sources.json").read_text("utf-8"))
    src_txt = " ".join(a["title"] + " " + a["text"] for a in arts)
    pool = article_photos(out)
    read_outlets = [a["outlet"] for a in arts if not a["text"].startswith("(headline only)")]
    def credit_src(txt):  # slides credit only outlets whose full article was read
        keep = [o for o in read_outlets if o.lower() in (txt or "").lower()]
        return " / ".join(keep or read_outlets)
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    slides, used = [], {}
    nxt = 0  # next unused article photo
    for i, s in enumerate(d["slides"]):
        lay = s.get("layout") or "photo"
        sl = {k: s[k] for k in ("kicker", "headline", "attr", "teaser") if s.get(k)}
        # writer JSON uses objects (strict schema); build.py takes pairs
        if s.get("rows"): sl["rows"] = [[r["k"], r["v"]] for r in s["rows"]]
        if s.get("events"): sl["events"] = [[e["date"], e["event"]] for e in s["events"]]
        if len(s.get("cols") or []) == 2: sl["cols"] = [[c["title"], c["items"]] for c in s["cols"]]
        if lay in ("table", "timeline", "versus") and not sl.get({"table": "rows", "timeline": "events", "versus": "cols"}[lay]):
            lay = "text"  # missing data for that card: fall back to a text card
        sl.update(layout=lay, source=credit_src(s.get("source")))
        if s.get("body"): sl["body"] = s["body"][:3]
        ph = face_photo(s["face"], out, src_txt) if s.get("face") else None
        if not ph and lay != "quote":  # text slides get a photo too when one is left: an all-text slide looks empty
            if nxt < len(pool): ph = pool[nxt]; nxt += 1
            elif pool:  # reuse with a different crop rather than a generic graphic
                ph = pool[i % len(pool)]
        # quote/text cards stay text-only unless the writer named a relevant face; no face is ever forced in
        if ph and not ph.get("face") and used.get(ph["path"], 0) >= 2:
            ph = None  # long stories: a photo appears at most twice; extra slides become clean text/table cards
        if ph:
            n = used.get(ph["path"], 0); used[ph["path"]] = n + 1
            sl.update(photo=ph["path"], credit=ph["credit"], _src=ph["_src"])
            if n: sl["crop"] = REUSE_CROPS[(n - 1) % len(REUSE_CROPS)]
            elif ph.get("face"): sl["crop"] = [100, 50, 15]
            elif i == 0: sl["crop"] = [100, 50, 30]
        elif lay == "photo":
            sl["layout"] = "text"
        slides.append(sl)
    post = {"meta": {"date": now.strftime("%d %b %Y").upper(), "kicker": KICK[d["region"]], "handle": HANDLE},
            "slides": slides}
    (out / "post.json").write_text(json.dumps(post, ensure_ascii=False, indent=1), "utf-8")
    links = [a["url"] for a in arts if "news.google" not in a["url"] and not a["text"].startswith("(headline only)")][:3]
    tags = [t for t in d["hashtags"] if not (re.search(r"malaysia|马来西亚|大马", t, re.I) and not re.search(r"malaysia", src_txt, re.I))]
    cap = "\n".join(d["caption_lines"]) + "\n\n来源：\n" + "\n".join(links) + "\n\n" + " ".join(tags[:8])
    (out / "caption.txt").write_text(cap, "utf-8")
    env = dict(os.environ, OUT=str(out))
    subprocess.run([sys.executable, str(ROOT / "build.py"), str(out / "post.json")], check=True, env=env)
    pngs = sorted(out.glob("slide*.png"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0))  # slide10 after slide9
    n = len(pngs)
    for p in pngs:
        im = Image.open(p)
        assert im.size == (1080, 1350), f"{p.name} is {im.size}"
        im.convert("RGB").save(p.with_suffix(".jpg"), quality=92)  # Instagram takes JPEG only
        p.unlink()
    for h in out.glob("slide*.html"): h.unlink()
    print(f"rendered {n} slides, {len(pool)} article photos, {sum(1 for s in slides if 'face_' in s.get('photo', ''))} face slides")

if __name__ == "__main__": main()
