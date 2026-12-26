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

fix5 (11 Dec 2026, from the dry-run Reviewer notes):
- people photos: an article photo that shows a face (OpenCV; without OpenCV: whose alt names
  someone) is kept only if its alt/caption/url names a person of this story (face fields +
  names the articles mention 3+ times). Stops "Matthew Prince (Cloudflare CEO)" landing on a Huang slide.
- BBC og:image "branded_news" has a BBC NEWS bar burnt in: use the clean "standard" rendition.
- screenshots / product graphics (png, "screenshot", light UI background) are shown whole
  (fit=contain over a blurred fill) instead of being cropped through their text.
- an old upload (/YYYY/MM/ in the url, 75+ days) is usually a related-article image: kept only
  if it shows a person of this story.
- a photo of X never sits on a slide that names another story person Y but not X.
- a quote slide whose attribution names a person we already have a Wikipedia face for reuses it.
"""
import json, io, os, re, sys, pathlib, subprocess, urllib.request, urllib.parse, datetime as dt
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent
UA = {"User-Agent": "ai-breaking-news/1.0 (news carousel renderer)"}
KICK = {"MY": "AI 快讯 · 马来西亚", "GL": "AI 快讯 · 全球"}
HANDLE = os.environ.get("IG_HANDLE", "@news_beyondai")
COVER = re.compile(r"\b(cover|magazine|front[ -]page)\b|封面|杂志", re.I)
TITLES = {"Executive", "Officer", "Financial", "Counsel", "President", "General", "Minister", "Secretary",
          "Director", "Chairman", "Founder", "Court", "House", "Street", "Valley", "Kingdom", "States", "Times"}
REUSE_CROPS = [[150, 50, 35], [170, 30, 40], [170, 70, 40]]
try:
    import cv2, numpy as np
    _FACES = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
except Exception:  # optional: without OpenCV only the alt-text rule applies
    _FACES = None

import threading
_FACE_LOCK = threading.Lock()  # imgsearch checks candidates in 6 threads; the OpenCV cascade is shared and not thread-safe (segfault, exit -11)

def n_faces(im):
    if _FACES is None: return 0
    s = 800 / max(im.size); g = np.array(im.resize((int(im.width * s), int(im.height * s))).convert("L"))
    with _FACE_LOCK: return len(_FACES.detectMultiScale(g, 1.1, 6, minSize=(48, 48)))

def clean_url(u):
    return re.sub(r"(ichef\.bbci\.co\.uk/ace/)branded_news/", r"\1standard/", u)  # no burnt-in BBC NEWS bar

def is_graphic(im, url):
    """Screenshots / product graphics: show the whole image, never crop through their text."""
    if re.search(r"screenshot|screen-shot|\.png(\?|$)", url, re.I): return True
    g = im.convert("L").resize((100, 100)); px = g.load()
    edge = [px[x, y] for x in range(100) for y in range(100) if x < 6 or x > 93 or y < 6 or y > 93]
    return sum(edge) / len(edge) > 215  # light UI / white card background

def person_ok(text, names):
    t = re.sub(r"[-_]", " ", text)
    return any(re.search(rf"\b{re.escape(n)}", t, re.I) for n in names)

def fetch(url):
    return Image.open(io.BytesIO(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25).read())).convert("RGB")

def flat_card(im):
    """Logo / text cards: a few colours cover most of the image. Real photos don't."""
    q = im.resize((64, 64)).quantize(16)
    counts = sorted(q.getcolors() or [], reverse=True)
    return sum(c for c, _ in counts[:2]) / 4096 > 0.55

def ahash(im):
    g = im.convert("RGB").resize((8, 8)).convert("L"); px = list(g.tobytes()); m = sum(px) / 64
    return sum(1 << i for i, p in enumerate(px) if p > m)

_RECENT = None
CUR = ""  # this story's own post dir (its earlier render does not count as a reuse)

def recent_hashes(days=7):
    """Perceptual hashes of the non-face photos used by posts rendered in the last `days` days (posts/*/web_*.jpg, photo*.jpg)."""
    global _RECENT
    if _RECENT is None:
        _RECENT = []
        root = pathlib.Path(__file__).resolve().parent.parent / "posts"
        cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).strftime("%Y%m%d")
        for d in sorted(root.glob("2*")) if root.exists() else []:
            if d.name == CUR or d.name[:8] < cutoff or not (d / "post.json").exists(): continue
            for f in list(d.glob("web_*.jpg")) + list(d.glob("photo*.jpg")):
                try: _RECENT.append(ahash(Image.open(f)))
                except Exception: pass
    return _RECENT

def recent_srcs(days=7):
    """Source pages/URLs of photos used by recent posts and by this run's other stories (post.json _src / _bg_src)."""
    out = set()
    roots = [pathlib.Path(__file__).resolve().parent.parent / "posts"] + ([PARENT] if PARENT and PARENT.name != "posts" else [])
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).strftime("%Y%m%d")
    for r in roots:
        for d in r.glob("*"):
            if d.name == CUR or (r.name == "posts" and d.name[:8] < cutoff): continue
            try:
                for sl in json.loads((d / "post.json").read_text("utf-8"))["slides"]:
                    out |= {x for x in (sl.get("_src"), sl.get("_bg_src")) if x}
            except Exception: pass
    return out

PARENT = None  # folder holding this run's other stories (preview batches): their photos count as "recent" too

def sibling_hashes():
    out = []
    if PARENT and PARENT.name != "posts":
        for d in PARENT.glob("*"):
            if d.is_dir() and d.name != CUR:
                for f in list(d.glob("web_*.jpg")) + list(d.glob("photo*.jpg")):
                    try: out.append(ahash(Image.open(f)))
                    except Exception: pass
    return out

def recently_used(im):
    """True when this picture (or a near-identical crop/resize) already ran on a post in the last 7 days. Named-person portraits are exempt (callers skip them)."""
    try:
        h = ahash(im)
        return any(bin(h ^ r).count("1") <= 6 for r in recent_hashes() + sibling_hashes())
    except Exception:
        return False

def article_photos(out, names):
    cands = []
    bf = out / "bad_photos.json"  # photos the Reviewer rejected on an earlier render of this story
    banned = set(json.loads(bf.read_text())) if bf.exists() else set()
    ogs = json.loads((out / "og_images.json").read_text())
    from concurrent.futures import ThreadPoolExecutor  # download all article images side by side (was one after another)
    def _dl(o):
        u = clean_url(o["url"])
        if u in banned or COVER.search(u + " " + o.get("alt", "") + " " + o.get("caption", "")): return None
        try: return fetch(u)
        except Exception as e: return e
    with ThreadPoolExecutor(6) as ex: fetched = list(ex.map(_dl, ogs))
    for o, pre in zip(ogs, fetched):
        url = clean_url(o["url"]); text = url + " " + o.get("alt", "") + " " + o.get("caption", "")
        if url in banned:
            print("photo skipped (rejected by the Reviewer):", url[:80], file=sys.stderr); continue
        if COVER.search(text):
            continue  # magazine covers / front pages: their mastheads clash with our text
        try:
            if isinstance(pre, Exception): raise pre
            im = pre
            if im.width < 800 or flat_card(im): continue
            if recently_used(im) and not re.search(r"\b[A-Z][a-z]+ [A-Z][a-z]+\b", o.get('alt', '')):  # not captioned with a person's name (portraits may repeat)
                print('photo skipped (already used on a recent post):', url[:80], file=sys.stderr); continue
            if im.width / im.height < 0.9: continue  # portrait article images are mostly magazine covers / posters / infographics
            h = ahash(im)
            dup = next((c for c in cands if bin(h ^ c["h"]).count("1") <= 6), None)
            if dup: dup["text"] += " " + text; continue  # same photo, other outlet: keep its caption words
            cands.append({"im": im, "h": h, "text": text, "url": url, "outlet": o["outlet"],
                          "named": bool(re.search(r"\b[A-Z][a-z]+ [A-Z][a-z]+\b", o.get("alt", "")))})
        except Exception as e:
            print("photo failed", o["url"][:80], e, file=sys.stderr)
    got = []
    for c in cands:
        people = n_faces(c["im"]) > 0 if _FACES is not None else c["named"]  # no OpenCV: trust alt text only
        if people and not person_ok(c["text"], names):
            print("photo skipped (person not in this story):", c["url"][:80], file=sys.stderr); continue
        who = {n for n in names if person_ok(c["text"], {n})} if people else set()
        m = re.search(r"/(20\d\d)/(\d\d)/", c["url"])  # wp-content style upload date
        if m and not who and (dt.date.today() - dt.date(int(m[1]), int(m[2]), 1)).days > 75:
            print("photo skipped (old upload, not a person of this story):", c["url"][:80], file=sys.stderr); continue
        p = out / f"photo{len(got)+1}.jpg"; c["im"].save(p, quality=90)
        ph = {"path": str(p), "credit": f"图片：{c['outlet']}", "_src": c["url"],
              "who": who, "text": c["text"]}
        if is_graphic(c["im"], c["url"]): ph["fit"] = "contain"
        got.append(ph)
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
        im.thumbnail((2400, 2400))
        p = out / f"face_{re.sub(r'[^A-Za-z0-9]', '', title)}.jpg"; im.save(p, quality=90)
        return {"path": str(p), "credit": "图片：Wikimedia Commons", "_src": url, "face": True}
    except Exception as e:
        print("face failed", title, e, file=sys.stderr); return None

def wiki_bg(title, out, src_txt):
    """Poster background: lead photo of the English Wikipedia page of the organisation/place at the centre of the story
    (Wikimedia Commons). Its name must be in the sources, and the picture must show no person."""
    name = title.replace("_", " ")
    if name.split()[-1].lower() not in src_txt.lower():
        print("bg skipped (not in sources):", name, file=sys.stderr); return None
    ph = face_photo(title, out, src_txt)
    if not ph: return None
    try:
        im = Image.open(ph["path"])
        if _FACES is not None and n_faces(im) > 0:
            print("bg skipped (shows a person):", name, file=sys.stderr); return None
    except Exception: return None
    return {"path": ph["path"], "credit": "背景：Wikimedia Commons", "_src": ph["_src"]}

LEGAL = re.compile(r"court|trial|mugshot|mug shot|arrest|indict|defendant|handcuff|jail|verdict|sentenc|lawsuit|legal peril|hush", re.I)

def web_photo(query, out, who_ok=False, exclude=(), reject=None, skip_text=None):
    """Real online photo of the entity (SerpAPI Google Images if SERPAPI_KEY is set, else Wikimedia Commons / Openverse). Never raises."""
    if not query: return None
    try:
        import imgsearch
        if who_ok: rj = reject  # named-person portraits may repeat
        else: rj = (lambda im: recently_used(im) or (reject(im) if reject else False))
        return imgsearch.find(query, out, who_ok, (fetch, flat_card, n_faces), set(exclude), rj, skip_text)
    except Exception as e:
        print("web photo failed", e, file=sys.stderr); return None

def cut_geometry(cut_path, H=930, face_h=330):
    """Scale + position (px, in the 1080 x H photo area) for a person's cut-out so the face is BIG and high: [height, left, top], or None.
    The face is found with the OpenCV cascade on the cut-out over mid-grey; its height becomes ~face_h px, the image keeps its bottom at the band,
    and the face top must land between 90 and 330 px from the top."""
    try:
        im = Image.open(cut_path).convert("RGBA"); w, h = im.size
        bg = Image.new("RGB", im.size, (128, 128, 128)); bg.paste(im, mask=im.split()[3])
        sc = 800 / max(w, h); g = np.array(bg.resize((int(w * sc), int(h * sc))).convert("L"))
        with _FACE_LOCK: fs = _FACES.detectMultiScale(g, 1.1, 5, minSize=(40, 40)) if _FACES is not None else []
        if not len(fs): return None
        x, y, fw, fh = max(fs, key=lambda b: b[2] * b[3]); x, y, fw, fh = (v / sc for v in (x, y, fw, fh))
        S = h * face_h / fh                              # image height that makes the face ~face_h tall
        S = max(S, (H - 320) / max(1 - y / h, 0.05))     # ...and tall enough that the face top is <= ~330 px from the top
        S = min(S, 2.4 * H, (H - 60) / max(1 - y / h, 0.05))  # never push the head off the top: face top stays >= 70 px
        top = H + 10 - S                                  # bottom of the image sits just under the band edge
        left = 540 - (x + fw / 2) * S / h
        return [round(S), round(left), round(top)]
    except Exception:
        return None

def entity_of(s):
    """Search query for a slide: the Writer's bg_wiki entity, else the first Latin name in the headline."""
    if s.get("bg_wiki"): return s["bg_wiki"].replace("_", " ")
    m = re.search(r"[A-Z][A-Za-z0-9&.-]+(?: [A-Z][A-Za-z0-9&.-]+)*", re.sub(r"\[\[|\]\]", "", s.get("headline", "")))
    return m.group(0) if m else ""

def imgsearch_errors():
    try:
        import imgsearch; return list(dict.fromkeys(imgsearch.ERRORS))
    except Exception: return []

def poster_images(s, pool, out, src_txt):
    """Front = the prominent person's real photo (when the Writer named one), else the specific subject found by search (never a generic symbol).
    Back = a different real image of the place/product/brand at the centre of the issue, under the cut-out subject.
    The front must cut out cleanly (subject whole at the top and sides): otherwise another photo is searched; none -> plain photo, no overlay.
    Returns (front, back, cut_path); front None -> hold."""
    import cutout, imgsearch
    front = cut = None
    q = (s.get("front_query") or entity_of(s) or "").strip()
    if s.get("face"):
        who = s["face"].split("_")[-1]
        ph = None
        mood = (s.get("mood") or "neutral").strip()
        bf = out / "bad_photos.json"  # photos the Reviewer rejected on an earlier render (cropped logo, wrong expression...)
        banned = set(json.loads(bf.read_text())) if bf.exists() else set()
        if os.environ.get("SERPER_API_KEY", "").strip() and not os.environ.get("MOOD_OFF") and face_photo(s["face"], out, src_txt):
            # a fresh photo of ONLY this person whose expression fits the news (single face, cuts out cleanly, not used on a recent post, not from a court/arrest story); else the Wikipedia portrait below
            word = {"happy": "smiling", "angry": "angry", "shocked": "shocked surprised", "worried": "worried concerned", "serious": "serious determined", "neutral": "speaking press photo"}.get(mood, "speaking press photo")
            nm = s["face"].replace("_", " ")
            alt = {"serious": "testifies hearing", "angry": "criticizes speech", "worried": "warns press conference", "shocked": "reacts press conference", "happy": "celebrates"}.get(mood, "press conference")
            rj = lambda im: n_faces(im) != 1 or recently_used(im) or not cutout.usable(im)
            mp = None
            for w_, ex in ((word, recent_srcs() | banned), (alt, recent_srcs() | banned), (word, banned), (alt, banned)):  # fresh page first, then a used page but a new image
                mp = web_photo(f"{nm} {w_} -court -trial -mugshot -arrest -indicted", out, who_ok=True, skip_text=LEGAL, exclude=ex, reject=rj)
                if mp: break
            if mp:
                ph = dict(mp, face=True); print("mood photo:", mood, mp.get("_src"), file=sys.stderr)
        if not ph:
            ph = face_photo(s["face"], out, src_txt)
            if ph and ph.get("_src") in banned: ph = None  # the Reviewer already rejected this portrait for this story
        if ph:
            ph = dict(ph, who={who}); front = ph
            cut = cutout.cut(Image.open(ph["path"]), out / "cut_main.png")
        if not cut:  # Wikipedia photo clipped: another real portrait of the same person that cuts out cleanly
            alt = web_photo(s["face"].replace("_", " ") + " portrait", out, who_ok=True, reject=lambda im: not cutout.usable(im))
            if alt:
                cut = cutout.cut(Image.open(alt["path"]), out / "cut_main.png")
                if cut: front = dict(alt, face=True, who={who})
    kind = s.get("front_kind") or "object"
    if not front and q:
        big = None if kind == "place" else (kind != "person")  # object: one big blob; place: any; person: usual rules
        front = web_photo(q, out, reject=lambda im: not cutout.usable(im, big))  # one big whole subject, so it can be cut out
        if front: cut = cutout.cut(Image.open(front["path"]), out / "cut_main.png", big)
        if not front:  # nothing cuts out cleanly: a plain full-bleed photo of the subject (no overlay)
            front = web_photo(q, out)
        if not front:  # backup: the article's own photo (no face unless it is the named person; cropped logos are caught by the Reviewer)
            toks = imgsearch.tokens(q)
            front = next((p for p in pool if not p.get("who") and p.get("fit") != "contain" and any(t in (p.get("text", "") + p["_src"]).lower() for t in toks)), None)
            if front: print("front: using the article's own photo", file=sys.stderr)
    back = None
    bq = (s.get("bg_query") or "").strip()
    if front and cut and bq:
        back = web_photo(bq, out, exclude={front.get("_src"), front.get("path")})
        if not back:
            toks = imgsearch.tokens(bq)
            back = next((p for p in pool if p is not front and not p.get("who") and p.get("fit") != "contain" and any(t in (p.get("text", "") + p["_src"]).lower() for t in toks)), None)
    return front, back, cut

def cn_nums(t):
    """1.7M / 1.7 million -> 170万 ; 1.7B / 1.7 billion -> 17亿 (Chinese number units, deterministic)."""
    def f(m):
        n = float(m.group(1).replace(",", "")); u = m.group(2).lower()
        v = n * 100 if u in ("m", "million") else n * 10
        return f"{v:.10g}" + ("万" if u in ("m", "million") else "亿")
    return re.sub(r"(?<![\w.])(\d+(?:[.,]\d+)?)\s?(million|billion|M|B)\b", f, t or "")

def slide_txt(s):
    return " ".join([s.get("headline", ""), s.get("attr", ""), *s.get("body", []),
                     *(f'{r["k"]} {r["v"]}' for r in s.get("rows") or [])])

def main():
    out = pathlib.Path(sys.argv[1]).resolve()
    global CUR, PARENT; CUR = out.name; PARENT = out.parent
    d = json.loads((out / "draft.json").read_text("utf-8"))
    arts = json.loads((out / "sources.json").read_text("utf-8"))
    src_txt = " ".join(a["title"] + " " + a["text"] for a in arts)
    # people of this story: writer's face fields + names the articles mention 3+ times
    names = {f.split("_")[-1] for f in (s.get("face") for s in d["slides"]) if f}
    pairs = re.findall(r"\b[A-Z][a-z]+ [A-Z][a-z]{2,}\b", " ".join(a["text"] for a in arts))
    names |= {m.split()[-1] for m in set(pairs) if pairs.count(m) >= 3}  # named 3+ times in the articles
    anyone = names | {m.split()[-1] for m in pairs} - TITLES  # anyone the articles name, for the slide check
    pool = article_photos(out, names)
    faces = {}  # surname -> fetched Wikipedia face, reused on that person's quote slide
    read_outlets = [a["outlet"] for a in arts if not a["text"].startswith("(headline only)")]
    def credit_src(txt):  # slides credit only outlets whose full article was read
        keep = [o for o in read_outlets if o.lower() in (txt or "").lower()]
        return " / ".join(keep or read_outlets)
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    slides, used = [], {}
    nxt = 0  # next unused article photo
    for i, s in enumerate(d["slides"]):
        lay = s.get("layout") or "photo"
        sl = {k: s[k] for k in ("kicker", "headline", "attr", "teaser", "hero", "sub") if s.get(k)}
        for k in ("headline", "sub", "attr"):
            if k in sl: sl[k] = cn_nums(sl[k])
        # writer JSON uses objects (strict schema); build.py takes pairs
        if s.get("rows"): sl["rows"] = [[r["k"], r["v"]] for r in s["rows"]]
        if s.get("events"): sl["events"] = [[e["date"], e["event"]] for e in s["events"]]
        if len(s.get("cols") or []) == 2: sl["cols"] = [[c["title"], c["items"]] for c in s["cols"]]
        if lay in ("table", "timeline", "versus") and not sl.get({"table": "rows", "timeline": "events", "versus": "cols"}[lay]):
            lay = "text"  # missing data for that card: fall back to a text card
        sl.update(layout=lay, source=credit_src(s.get("source")))
        if lay == "poster":  # front subject + faint real image behind (Wilson's rule, 12 Dec); no real photo -> held
            fph, bph, cut = poster_images(s, pool, out, src_txt)
            if not fph and os.environ.get("OUTAGE_NO_PHOTO", "off") == "on" and re.search(r"outage|went down|\bdown\b|disruption|incident|unavailable|service issue", (s.get("headline", "") + " " + " ".join(d.get("facts") and [f.get("fact", "") for f in d["facts"]] or [])), re.I):
                # Wilson's exception (OFF by default, switch on with repo variable OUTAGE_NO_PHOTO=on): outage/incident stories may use the plain headline panel
                sl["outage_panel"] = True; slides.append(sl); continue
            if not fph:
                if imgsearch_errors(): print("SEARCH_ERROR:", "; ".join(imgsearch_errors()[:2]), file=sys.stderr)
                print("POSTER_NO_PHOTO: no real photo found for this poster; held", file=sys.stderr); sys.exit(3)
            sl.update(cutout_kind=s.get("front_kind") or "object", photo=fph["path"], credit=fph["credit"], _src=fph["_src"], crop=[100, 50, 15] if fph.get("face") else [100, 50, 50])
            if bph and cut:  # overlay: related image under the whole, un-faded cut-out subject
                sl.update(bg=bph["path"], bg_credit=bph["credit"].replace("图片：", "背景：", 1), _bg_src=bph["_src"], cutout=cut)
                if fph.get("face") and (s.get("front_kind") or "person") == "person":
                    geo = cut_geometry(cut)
                    if geo: sl["cut_geo"] = geo
            slides.append(sl); continue
        if s.get("body"): sl["body"] = s["body"][:3]
        ph = None
        if s.get("face"):
            ph = faces.get(s["face"]) or face_photo(s["face"], out, src_txt)
            if ph:
                ph = dict(ph, who={s["face"].split("_")[-1]})  # so the "photo of X on a slide about Y" rule below covers faces too
                faces[s["face"]] = ph
        elif lay == "quote":  # the speaker's own face, if we already have it
            ph = next((f for t, f in faces.items() if t.split("_")[-1].lower() in (s.get("attr") or "").lower()), None)
        if not ph and lay != "quote":  # text slides get a photo too when one is left: an all-text slide looks empty
            if nxt < len(pool): ph = pool[nxt]; nxt += 1
            elif pool:  # reuse with a different crop rather than a generic graphic
                ph = pool[i % len(pool)]
            elif lay == "poster":  # no article photo at all: look for a real one online (never generated)
                ph = web_photo(entity_of(s), out)
                if ph: print("poster photo from web search:", ph["credit"], file=sys.stderr)
            if lay == "poster" and ph and not ph.get("face") and entity_of(s):  # generic article photo (no word of the entity in its alt/caption/url)? try a real, specific one first
                toks = [w.lower() for w in re.findall(r"[A-Za-z0-9]{4,}", entity_of(s))]
                if toks and not any(t in (ph.get("text", "") or "").lower() for t in toks):
                    wp = web_photo(entity_of(s), out)
                    if wp: print("generic article photo replaced by web search:", wp["credit"], file=sys.stderr); ph = wp
        if ph and ph.get("who"):  # a photo of X never sits on a slide that names Y but not X
            here = {m for m in anyone if re.search(rf"\b{re.escape(m)}\b", slide_txt(s), re.I)}
            if here and not (ph["who"] & here): ph = None
        # quote/text cards stay text-only unless the writer named a relevant face; no face is ever forced in
        if ph and not ph.get("face") and used.get(ph["path"], 0) >= 2:
            ph = None  # long stories: a photo appears at most twice; extra slides become clean text/table cards
        if ph:
            n = used.get(ph["path"], 0); used[ph["path"]] = n + 1
            sl.update(photo=ph["path"], credit=ph["credit"], _src=ph["_src"])
            if ph.get("fit"): sl["fit"] = ph["fit"]
            elif n and ph.get("face"): sl["crop"] = [100, 50, 22]
            elif n: sl["crop"] = REUSE_CROPS[(n - 1) % len(REUSE_CROPS)]
            elif ph.get("face"): sl["crop"] = [100, 50, 15]
            elif i == 0: sl["crop"] = [100, 50, 30]
        elif lay == "photo":
            sl["layout"] = "text"
        if lay == "poster" and not ph:  # no face, no article photo, no web photo: never a number-only panel (Wilson, 12 Dec): hold the story
            print("POSTER_NO_PHOTO: no real photo found for this poster; held", file=sys.stderr); sys.exit(3)
        if lay == "poster" and ph and ph.get("fit") != "contain":  # main subject in front (person, plane, passport, building...), a different related real image faintly behind
            bg = next((p for p in pool if p is not ph and not p.get("who") and p.get("fit") != "contain"), None)
            if bg:
                sl["bg"] = bg["path"]; sl["bg_credit"] = bg["credit"].replace("图片：", "背景：", 1); sl["_bg_src"] = bg["_src"]
            elif s.get("bg_wiki"):  # no person-free article image: the Writer names the organisation/place whose Wikipedia photo fits
                bw = wiki_bg(s["bg_wiki"], out, src_txt)
                if bw: sl["bg"] = bw["path"]; sl["bg_credit"] = bw["credit"]; sl["_bg_src"] = bw["_src"]
            if not sl.get("bg") and entity_of(s):  # still nothing: a different real person-free photo from a web search (never the main photo itself)
                bw = web_photo(entity_of(s), out, exclude={ph.get("_src"), sl.get("photo")})
                if bw: sl["bg"] = bw["path"]; sl["bg_credit"] = bw["credit"].replace("图片：", "背景：", 1); sl["_bg_src"] = bw["_src"]
        slides.append(sl)
    post = {"meta": {"date": now.strftime("%d %b %Y").upper(), "kicker": KICK[d["region"]], "handle": HANDLE},
            "slides": slides}
    (out / "post.json").write_text(json.dumps(post, ensure_ascii=False, indent=1), "utf-8")
    tags = [t for t in d["hashtags"] if not (re.search(r"malaysia|马来西亚|大马", t, re.I) and not re.search(r"malaysia", src_txt, re.I))]
    tags = (["#AI快讯"] + [t for t in tags if t.lower() not in ("#ai快讯", "#ai", "#ainews")])[:2]  # @beritaks style: one brand tag, at most one topic tag
    paras = [cn_nums(x.strip()) for x in d["caption_lines"] if x.strip()]
    if paras:  # @beritaks dateline: "<place>，<M>月<D>日 —— lead"; fix other forms and add it when missing
        dl = f"{now.month}月{now.day}日"
        m = re.match(r"^\s*([^，,—\-\d]{1,14})[，,]\s*(?:\d{1,2}\s*[A-Za-z]{3}|\d{1,2}月\d{1,2}日)\s*(?:——|—|-|–)\s*", paras[0])
        m2 = None if m else re.match(r"^\s*(?:\d{1,2}月\d{1,2}日|\d{1,2}\s*[A-Za-z]{3})\s*(?:——|—|-|–)\s*", paras[0])  # date-only dateline
        if m2: m = m2
        place = m.group(1).strip() if m and m.groups() else ""
        if place in ("全球", "马来西亚", "国际", "海外", "世界", "全世界"): place = ""  # a real city or nothing, never a region word (@beritaks)
        lead = paras[0][m.end():] if m else paras[0]
        paras[0] = (f"{place}，{dl} —— " if place else f"{dl} —— ") + lead
    creds = []
    for sl in slides:  # photo credits go on their own line, once each
        for k in ("credit", "bg_credit"):
            c = (sl.get(k) or "").strip()
            if c and c not in creds: creds.append(c)
    cap = "\n\n".join(paras) + ("\n\n" + " ".join(creds) if creds else "") + "\n\n" + " ".join(tags)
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
