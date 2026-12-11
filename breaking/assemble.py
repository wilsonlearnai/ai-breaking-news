"""Photos + post.json + caption + PNG render for one checked draft. No AI.
usage: python breaking/assemble.py <outdir>
Photo rule for the instant pipeline: the articles' own og:image (Google Images
needs a browser and hits CAPTCHA on servers). Credit 图片：<outlet>.
"""
import json, io, os, re, sys, pathlib, subprocess, urllib.request, datetime as dt
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130 Safari/537.36"}
KICK = {"MY": "AI 快讯 · 马来西亚", "GL": "AI 快讯 · 全球"}

def to_portrait(im):
    """Make a 1080x1350 background. Portrait-ish photos are cover-cropped (top-weighted, faces sit high);
    wide photos are shown whole across the top over a blurred, darkened copy, instead of a tight zoom."""
    from PIL import ImageFilter, ImageEnhance
    W, H = 1080, 1350
    def cover(img, top=0.3):
        r = max(W / img.width, H / img.height)
        img = img.resize((round(img.width * r), round(img.height * r)))
        x = (img.width - W) // 2; y = round((img.height - H) * top)
        return img.crop((x, y, x + W, y + H))
    if im.width / im.height <= 1.3:  # up to ~4:3 a cover crop keeps the subject
        return cover(im)
    bg = ImageEnhance.Brightness(cover(im, 0.5).filter(ImageFilter.GaussianBlur(40))).enhance(0.55)
    fg = im.resize((W, round(im.height * W / im.width)))
    bg.paste(fg, (0, 150))
    return bg

def photos(out):
    got = []
    for o in json.loads((out / "og_images.json").read_text()):
        try:
            im = Image.open(io.BytesIO(urllib.request.urlopen(urllib.request.Request(o["url"], headers=UA), timeout=25).read())).convert("RGB")
            if im.width < 800: continue
            im = to_portrait(im)
            p = out / f"photo{len(got)+1}.jpg"; im.save(p, quality=90)
            got.append({"path": str(p.relative_to(ROOT)), "credit": f"图片：{o['outlet']}", "_src": o["url"]})
        except Exception as e:
            print("photo failed", o["url"][:80], e, file=sys.stderr)
    return got

def fit(headline, size):
    """Shrink the headline font so the widest line fits 920px. CJK ~1em, Latin ~0.58em, space ~0.3em."""
    def em(line):
        line = re.sub(r"\[\[|\]\]", "", line)
        return sum(1.0 if ord(c) > 0x2E80 else 0.3 if c == " " else 0.7 if c.isupper() or c.isdigit() else 0.6 for c in line), len(line)
    lines = [em(l) for l in headline.split("\n")]
    size = max(80, min(112, size))
    while size > 64 and max(w * size + n for w, n in lines) > 860: size -= 4  # bold weight + 1px letter-spacing, 920px box
    return size

def main():
    out = pathlib.Path(sys.argv[1]).resolve()
    d = json.loads((out / "draft.json").read_text("utf-8"))
    arts = json.loads((out / "sources.json").read_text("utf-8"))
    ph = photos(out)
    read_outlets = [a["outlet"] for a in arts if not a["text"].startswith("(headline only)")]
    def credit_src(txt):  # slides credit only outlets whose full article was read
        keep = [o for o in read_outlets if o.lower() in txt.lower()]
        return " / ".join(keep or read_outlets)
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    slides = []
    for i, s in enumerate(d["slides"]):
        sl = {"type": "news", "headline": s["headline"], "size": fit(s["headline"], s["size"]), "source": credit_src(s["source"]),
              "art": {"kind": "chip"}}
        if s["attr"]: sl["attr"] = s["attr"]
        if s["body"]: sl["body"] = s["body"][:3]
        if s["teaser"]: sl["teaser"] = s["teaser"]
        if i < len(ph):  # one distinct photo per slide; extra slides fall back to generated artwork
            sl.update(photo=ph[i]["path"], credit=ph[i]["credit"], _src=ph[i]["_src"])
        slides.append(sl)
    post = {"meta": {"date": now.strftime("%d %b %Y").upper(), "kicker": KICK[d["region"]]}, "slides": slides}
    (out / "post.json").write_text(json.dumps(post, ensure_ascii=False, indent=1), "utf-8")
    links = [a["url"] for a in arts if "news.google" not in a["url"] and not a["text"].startswith("(headline only)")][:3]
    src_txt = " ".join(a["text"] for a in arts)
    tags = [t for t in d["hashtags"] if not (re.search(r"malaysia|马来西亚|大马", t, re.I) and not re.search(r"malaysia", src_txt, re.I))]
    cap = "\n".join(d["caption_lines"]) + "\n\n来源：\n" + "\n".join(links) + "\n\n" + " ".join(tags[:8])
    (out / "caption.txt").write_text(cap, "utf-8")
    env = dict(os.environ, OUT=str(out))
    subprocess.run([sys.executable, str(ROOT / "build.py"), str(out / "post.json")], check=True, env=env)
    pngs = sorted(out.glob("slide*.png"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0)); n = len(pngs)
    for p in pngs:
        im = Image.open(p)
        assert im.size == (1080, 1350), f"{p.name} is {im.size}"
        im.convert("RGB").save(p.with_suffix(".jpg"), quality=92)  # Instagram takes JPEG only
        p.unlink()  # keep the repo light; the JPEG is the published file
    for h in out.glob("slide*.html"): h.unlink()
    print(f"rendered {n} slides, {len(ph)} photos")

if __name__ == "__main__": main()
