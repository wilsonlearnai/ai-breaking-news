"""Real online photos for posters that have no good article photo (Wilson, 12 Dec: real photos only, never generated).
find(query, out, who_ok=False) -> {"path","credit","_src"} or None.
Order: SerpAPI google_images (env SERPAPI_KEY, real Google Images results, credit = source domain), then keyless
Wikimedia Commons, then Openverse. Every candidate must be >=900px wide, landscape-ish, a real photo (not a flat logo/card),
not a magazine cover, not from a watermarked stock site, and show no person (unless who_ok). Never raises."""
import json, io, os, re, sys, urllib.request, urllib.parse, hashlib, pathlib
from concurrent.futures import ThreadPoolExecutor

UA = {"User-Agent": "ai-breaking-news/1.0 (news poster renderer)"}
STOCK = re.compile(r"shutterstock|alamy|gettyimages|istockphoto|dreamstime|depositphotos|123rf|adobestock|stock\.adobe|pinterest|"
                   r"facebook|instagram|tiktok|twimg|redd\.it|reddit|vecteezy|freepik|pngtree|pngwing|pngimg|clipart|logos?\.|"
                   r"wallpaper|stock|watermark|alamyimages|bigstock|canstock|pond5|agefotostock|eyeem", re.I)
BAD_WORD = re.compile(r"\b(cover|magazine|front[ -]page|logo|icon|flag|map|chart|diagram|poster|screenshot|stock photo|vector)\b|封面|杂志", re.I)

def _get(url, timeout=25):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read()

def _json(url):
    return json.loads(_get(url, 20))

def serp(query, key):
    q = urllib.parse.urlencode({"engine": "google_images", "q": query, "api_key": key, "imgsz": "l", "safe": "active", "hl": "en"})
    r = _json(f"https://serpapi.com/search.json?{q}")
    out = []
    for i in (r.get("images_results") or [])[:14]:
        dom = (i.get("source") or "") or urllib.parse.urlparse(i.get("link") or "").netloc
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

def _check(c, who_ok, helpers):
    """Download one candidate and apply the photo rules; returns the PIL image or None."""
    fetch, flat_card, n_faces = helpers
    u = c.get("url") or ""
    if not u.startswith("http") or STOCK.search(u + " " + c["credit"]) or BAD_WORD.search(c["text"] + " " + u): return None
    if c["w"] and (c["w"] < 900 or (c["h"] and c["w"] / c["h"] < 0.9)): return None
    try:
        im = fetch(u)
        if im.width < 900 or im.width / im.height < 0.9 or flat_card(im): return None
        if not who_ok and n_faces(im) > 0: return None
        return im
    except Exception:
        return None

def find(query, out, who_ok, helpers, exclude=()):
    """helpers = (fetch, flat_card, n_faces) from assemble.py. Returns the first candidate that passes, in source order."""
    out = pathlib.Path(out)
    sources = []
    if os.environ.get("SERPAPI_KEY", "").strip(): sources.append(("serpapi", lambda: serp(query, os.environ["SERPAPI_KEY"].strip())))
    sources += [("commons", lambda: commons(query)), ("openverse", lambda: openverse(query))]
    for name, fn in sources:
        try: cands = [c for c in fn() if c.get("url") and c["url"] not in exclude and c.get("page") not in exclude]
        except Exception as e:
            print(f"imgsearch {name} failed: {str(e)[:100]}", file=sys.stderr); continue
        with ThreadPoolExecutor(6) as ex: ims = list(ex.map(lambda c: _check(c, who_ok, helpers), cands))
        for c, im in zip(cands, ims):
            if im is None: continue
            p = out / f"web_{hashlib.md5(c['url'].encode()).hexdigest()[:8]}.jpg"; im.thumbnail((2400, 2400)); im.save(p, quality=90)
            print(f"imgsearch {name}: {query!r} -> {c['url'][:90]}", file=sys.stderr)
            return {"path": str(p), "credit": c["credit"], "_src": c["page"]}
    print(f"imgsearch: nothing usable for {query!r}", file=sys.stderr)
    return None
