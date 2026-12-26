"""Real online photos for posters that have no good article photo (Wilson, 12 Dec: real photos only, never generated).
find(query, out, who_ok=False) -> {"path","credit","_src"} or None.
Order: Serper.dev google images (env SERPER_API_KEY, POST google.serper.dev/images), SerpAPI google_images (env SERPAPI_KEY, real Google Images results, credit = source domain), then keyless
Wikimedia Commons, then Openverse. Every candidate must be >=900px wide, landscape-ish, a real photo (not a flat logo/card),
not a magazine cover, not from a watermarked stock site, and show no person (unless who_ok). Never raises."""
import json, io, os, re, sys, urllib.request, urllib.parse, hashlib, pathlib
import numpy as np
from concurrent.futures import ThreadPoolExecutor

UA = {"User-Agent": "ai-breaking-news/1.0 (news poster renderer)"}
STOCK = re.compile(r"shutterstock|alamy|gettyimages|istockphoto|dreamstime|depositphotos|123rf|adobestock|stock\.adobe|pinterest|"
                   r"facebook|instagram|tiktok|twimg|redd\.it|reddit|vecteezy|freepik|pngtree|pngwing|pngimg|clipart|logos?\.|"
                   r"youtube|youtu\.be|ytimg|vimeo|dailymotion|fbcdn|wallpaper|stock|watermark|alamyimages|bigstock|canstock|pond5|agefotostock|eyeem", re.I)
BAD_WORD = re.compile(r"\b(cover|magazine|front[ -]page|logo|icon|flag|map|chart|diagram|poster|screenshot|stock photo|vector)\b|封面|杂志", re.I)

def _get(url, timeout=25):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read()

def _json(url):
    return json.loads(_get(url, 20))

ERRORS = []  # search failures this run (quota, bad key...), shown in the hold reason

_SERPER_CACHE = {}

def serper(query, key):
    """One Serper search (1 credit for 10 results) per distinct query per run."""
    if query not in _SERPER_CACHE: _SERPER_CACHE[query] = _serper(query, key)
    return _SERPER_CACHE[query]

def _serper(query, key):
    req = urllib.request.Request("https://google.serper.dev/images", data=json.dumps({"q": query, "num": 10, "gl": "us", "hl": "en"}).encode(),
                                 headers={**UA, "X-API-KEY": key, "Content-Type": "application/json"})
    try: r = json.loads(urllib.request.urlopen(req, timeout=25).read())
    except urllib.error.HTTPError as e:
        msg = f"Serper HTTP {e.code}: " + e.read().decode("utf-8", "replace")[:150]; ERRORS.append(msg); raise RuntimeError(msg)
    out = []
    for i in (r.get("images") or [])[:14]:
        dom = (i.get("domain") or i.get("source") or urllib.parse.urlparse(i.get("link") or "").netloc or "")
        out.append({"url": i.get("imageUrl"), "w": i.get("imageWidth") or 0, "h": i.get("imageHeight") or 0,
                    "text": f'{i.get("title","")} {dom}', "credit": f"图片：{re.sub(r'^www[.]', '', dom)[:30]}", "page": i.get("link") or i.get("imageUrl")})
    return out

_SERP_CACHE = {}

def serp(query, key):
    """One paid SerpAPI search per distinct query per run (the plain-photo fallback re-asks the same query)."""
    if query not in _SERP_CACHE: _SERP_CACHE[query] = _serp(query, key)
    return _SERP_CACHE[query]

def _serp(query, key):
    q = urllib.parse.urlencode({"engine": "google_images", "q": query, "api_key": key, "imgsz": "l", "safe": "active", "hl": "en"})
    try: r = _json(f"https://serpapi.com/search.json?{q}")
    except urllib.error.HTTPError as e:
        msg = f"SerpAPI HTTP {e.code}: " + e.read().decode("utf-8", "replace")[:150]; ERRORS.append(msg); raise RuntimeError(msg)
    if r.get("error") and "hasn't returned any results" not in r["error"]:  # e.g. out of searches, bad key: say so instead of looking like "no photo"
        ERRORS.append("SerpAPI: " + str(r["error"])[:150]); raise RuntimeError(r["error"])
    out = []
    for i in (r.get("images_results") or [])[:14]:
        dom = re.sub(r"\s*[-–]\s*Wikimedia\.?$", "", (i.get("source") or "")) or urllib.parse.urlparse(i.get("link") or "").netloc
        out.append({"url": i.get("original"), "w": i.get("original_width") or 0, "h": i.get("original_height") or 0,
                    "text": f'{i.get("title","")} {dom}', "credit": f"图片：{re.sub(r'^www[.]', '', dom)[:30]}", "page": i.get("link") or i.get("original")})
    return out

def commons(query):
    q = urllib.parse.urlencode({"action": "query", "generator": "search", "gsrsearch": f"{query} filetype:bitmap", "gsrnamespace": 6,
                                "gsrlimit": 12, "prop": "imageinfo", "iiprop": "url|size|mime", "format": "json"})
    pages = (_json(f"https://commons.wikimedia.org/w/api.php?{q}").get("query") or {}).get("pages", {})
    out = []
    for p in pages.values():
        ii = (p.get("imageinfo") or [{}])[0]
        if ii.get("mime") != "image/jpeg": continue
        out.append({"url": ii.get("url"), "w": ii.get("width", 0), "h": ii.get("height", 0), "text": p.get("title", ""),
                    "credit": "图片：Wikimedia Commons", "page": ii.get("url")})
    return out

def openverse(query):
    q = urllib.parse.urlencode({"q": query, "page_size": 12, "size": "large", "category": "photograph", "mature": "false"})
    out = []
    for i in _json(f"https://api.openverse.org/v1/images/?{q}").get("results", []):
        out.append({"url": i.get("url"), "w": i.get("width") or 0, "h": i.get("height") or 0, "text": f'{i.get("title","")} {i.get("source","")}',
                    "credit": f"图片：{(i.get('source') or i.get('provider') or 'Openverse')[:30]}", "page": i.get("foreign_landing_url") or i.get("url")})
    return out

NEWS = re.compile(r"bbc|reuters|apnews|ap\.org|cnbc|theguardian|bloomberg|economist|ft\.com|cnn|nytimes|wsj|washingtonpost|techcrunch|theverge|wired|arstechnica|engadget|straitstimes|channelnewsasia|cna\.|thestar|nst\.com|malaymail|theedge|lowyat|soyacincau|forbes|axios|politico|aljazeera|dw\.com|nbcnews|abcnews|cbsnews|sky|independent\.co|irishtimes|rte\.ie|wikipedia|wikimedia", re.I)
GENERIC = {"portrait", "aircraft", "headquarters", "building", "photo", "office", "plane", "terminal", "airport", "logo", "screen", "stage", "hq", "campus", "exterior", "interior", "official", "news", "image", "the", "and", "with"}

def tokens(query):
    t = [w.lower() for w in re.findall(r"[A-Za-z0-9]{3,}", query)]
    named = [w for w in t if w not in GENERIC]
    return named or t

def sharp(im):
    """Laplacian variance on a small grey copy: blurry/upscaled images score low."""
    g = np.asarray(im.convert("L").resize((400, int(400 * im.height / im.width))), dtype=np.float32)
    lap = g[1:-1, 1:-1] * 4 - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]
    return float(lap.var())

import threading
_CV_LOCK = threading.Lock()

def has_text(im):
    with _CV_LOCK: return _has_text(im)

def _has_text(im):
    """True when the photo carries big burned-in text (video thumbnail, titled banner): text-like wide dense blobs covering >2.5% of the frame."""
    try:
        import cv2
        g = np.asarray(im.convert("L").resize((640, max(1, int(640 * im.height / im.width)))))
        grad = cv2.morphologyEx(g, cv2.MORPH_GRADIENT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
        _, bw = cv2.threshold(grad, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        bw = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (15, 3)))
        cs, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        H, W = g.shape; area = 0
        for c in cs:
            x, y, w, h = cv2.boundingRect(c)
            if w > 60 and 10 < h < 0.14 * H and w / h > 2.5 and cv2.contourArea(c) / (w * h) > 0.55 and cv2.countNonZero(bw[y:y+h, x:x+w]) / (w * h) > 0.6:
                area += w * h
        return area / (H * W) > 0.025
    except Exception:
        return False

def edge_text(im):
    """True when a big sign/lettering runs off the photo's edge (a cropped logo such as half a shop sign)."""
    try:
        import cv2
        g = np.asarray(im.convert("L").resize((640, max(1, int(640 * im.height / im.width)))))
        H, W = g.shape
        grad = cv2.morphologyEx(g, cv2.MORPH_GRADIENT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
        _, bw = cv2.threshold(grad, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        bw = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (25, 5)))
        cs, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in cs:
            x, y, w, h = cv2.boundingRect(c)
            if (x <= 3 or x + w >= W - 3 or y <= 3) and w > 0.12 * W and 0.04 * H < h < 0.3 * H and w / h > 2.2 and cv2.countNonZero(bw[y:y+h, x:x+w]) / (w * h) > 0.5:
                return True
    except Exception:
        pass
    return False

def _check(c, who_ok, helpers, toks, reject=None, skip_text=None):
    """Download one candidate, apply the hard photo rules, and score it. Returns (score, image) or None."""
    fetch, flat_card, n_faces = helpers
    u = c.get("url") or ""
    if not u.startswith("http") or STOCK.search(u + " " + c["credit"]) or BAD_WORD.search(c["text"] + " " + u): return None
    if skip_text and skip_text.search(c["text"] + " " + u + " " + (c.get("page") or "")): return None
    hay = (c["text"] + " " + u + " " + (c.get("page") or "")).lower()
    hits = sum(1 for t in toks if t in hay)
    if not hits: return None  # the name/brand must appear in the title, domain or file name
    if c["w"] and (c["w"] < 900 or (c["h"] and c["w"] / c["h"] < 0.9)): return None
    try:
        im = fetch(u)
        if im.width < 900 or im.width / im.height < 0.9 or flat_card(im): return None
        if not who_ok and n_faces(im) > 0: return None
        if has_text(im): return None
        if not who_ok and edge_text(im): return None  # logo/sign cut off by the photo edge
        if reject and reject(im): return None
        sc = 3 * min(hits, 3) + (3 if NEWS.search(c["credit"] + " " + (c.get("page") or "")) else 0) + (1 if im.width >= 1600 else 0) + min(sharp(im) / 150, 3)
        return sc, im
    except Exception:
        return None

def find(query, out, who_ok, helpers, exclude=(), reject=None, skip_text=None):
    """Best-scoring real photo for the query (name in title, news domain, size, sharpness), or None. helpers = (fetch, flat_card, n_faces)."""
    out = pathlib.Path(out); toks = tokens(query)
    sources = []
    if os.environ.get("SERPER_API_KEY", "").strip(): sources.append(("serper", lambda: serper(query, os.environ["SERPER_API_KEY"].strip())))
    if os.environ.get("SERPAPI_KEY", "").strip(): sources.append(("serpapi", lambda: serp(query, os.environ["SERPAPI_KEY"].strip())))
    sources += [("commons", lambda: commons(query)), ("openverse", lambda: openverse(query))]
    for name, fn in sources:
        try: cands = [c for c in fn() if c.get("url") and c["url"] not in exclude and c.get("page") not in exclude]
        except Exception as e:
            print(f"imgsearch {name} failed: {str(e)[:100]}", file=sys.stderr); continue
        with ThreadPoolExecutor(6) as ex: res = list(ex.map(lambda c: _check(c, who_ok, helpers, toks, reject, skip_text), cands))
        scored = sorted(((r[0], c, r[1]) for c, r in zip(cands, res) if r), key=lambda x: -x[0])
        if scored:
            sc, c, im = scored[0]
            p = out / f"web_{hashlib.md5(c['url'].encode()).hexdigest()[:8]}.jpg"; im.thumbnail((2400, 2400)); im.save(p, quality=90)
            print(f"imgsearch {name}: {query!r} -> {c['url'][:90]} (score {sc:.1f}, {len(scored)} passed)", file=sys.stderr)
            return {"path": str(p), "credit": c["credit"], "_src": c["page"], "score": round(sc, 1)}
    print(f"imgsearch: nothing usable for {query!r}", file=sys.stderr)
    return None
