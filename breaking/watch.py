"""Breaking-news watcher. Pure code, no AI.
Pulls feeds, clusters the same story across outlets, scores it, and prints the
best NEW story that passes the "big news" gate as JSON (or nothing).

usage: python breaking/watch.py [--all]     (--all prints every cluster, for tuning)
State: state/seen.json (cluster keys already handled).
"""
import json, re, sys, html, math, pathlib, datetime as dt, urllib.request, concurrent.futures as cf
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE = ROOT / "state"; STATE.mkdir(exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130 Safari/537.36"}
GN = "https://news.google.com/rss/search?hl=en-MY&gl=MY&ceid=MY:en&q="

# outlet: (track, weight, readable, url).  readable=False -> paywalled/redirect: headline counts as corroboration only.
FEEDS = {
    # Tech / AI sections only (Wilson, 10 Dec). Malaysian general papers use their tech feed, or a Google News
    # site search limited to AI / chips / data centres (headline + link only, counts as corroboration).
    # Malaysia
    "Lowyat.NET":      ("MY", 1, True,  "https://www.lowyat.net/feed/"),                      # tech site
    "SoyaCincau":      ("MY", 1, True,  "https://soyacincau.com/feed/"),                      # tech site
    "Malay Mail":      ("MY", 1, True,  "https://www.malaymail.com/feed/rss/tech-gadgets"),  # tech section
    "NST":             ("MY", 1, False, GN + "site:nst.com.my+(AI+OR+chip+OR+%22data+centre%22+OR+cyber+OR+hack+OR+breach+OR+tech)+when:1d"),
    "BusinessToday":   ("MY", 1, False, GN + "site:businesstoday.com.my+(AI+OR+chip+OR+%22data+centre%22+OR+cyber+OR+hack+OR+breach+OR+tech)+when:1d"),
    "The Star":        ("MY", 1, False, GN + "site:thestar.com.my+(AI+OR+chip+OR+%22data+centre%22+OR+cyber+OR+hack+OR+breach+OR+tech)+when:1d"),
    "The Edge Malaysia": ("MY", 1, False, GN + "site:theedgemalaysia.com+(AI+OR+chip+OR+%22data+centre%22+OR+cyber+OR+hack+OR+breach+OR+tech)+when:1d"),
    # Global tech / AI sections
    "Reuters":         ("GL", 2, False, GN + "site:reuters.com+(AI+OR+chip+OR+Nvidia+OR+OpenAI+OR+Anthropic+OR+cyber+OR+hack+OR+Apple+OR+Google+OR+Microsoft+OR+Meta+OR+Tesla+OR+Samsung)+when:1d"),
    "Bloomberg":       ("GL", 2, False, "https://feeds.bloomberg.com/technology/news.rss"),
    "NYT":             ("GL", 2, False, "https://rss.nytimes.com/services/xml/rss/nyt/Technology.xml"),
    "BBC":             ("GL", 2, True,  "https://feeds.bbci.co.uk/news/technology/rss.xml"),
    "The Guardian":    ("GL", 2, True,  "https://www.theguardian.com/technology/rss"),
    "CNBC":            ("GL", 2, True,  "https://www.cnbc.com/id/19854910/device/rss/rss.html"),
    "TechCrunch":      ("GL", 1, True,  "https://techcrunch.com/feed/"),
    "The Verge":       ("GL", 1, True,  "https://www.theverge.com/rss/index.xml"),
    "Ars Technica":    ("GL", 1, True,  "https://feeds.arstechnica.com/arstechnica/index"),
    "Engadget":        ("GL", 1, True,  "https://www.engadget.com/rss.xml"),
    "Wired":           ("GL", 1, True,  "https://www.wired.com/feed/rss"),
    "VentureBeat":     ("GL", 1, True,  "https://feeds.feedburner.com/venturebeat/SZYF"),
    # Official newsrooms (authoritative for their own news; fast lane)
    "OpenAI":          ("GL", 2, True,  "https://openai.com/news/rss.xml"),
    "Anthropic":       ("GL", 2, True,  "html:https://www.anthropic.com/news"),               # no RSS: page is read
    "Google AI blog":  ("GL", 2, True,  "https://blog.google/technology/ai/rss/"),
    "Google DeepMind": ("GL", 2, True,  "https://deepmind.google/blog/rss.xml"),
    "NVIDIA":          ("GL", 2, True,  "https://nvidianews.nvidia.com/releases.xml"),
    "Microsoft":       ("GL", 2, True,  "https://news.microsoft.com/source/tag/ai/feed/"),
    "Meta":            ("GL", 2, True,  "https://about.fb.com/news/feed/"),                   # AI items only (TECH filter)
    # Added 12 Dec after the source test (more breaking coverage, same Judge and bar)
    "CNA Tech":        ("GL", 1, True,  "https://www.channelnewsasia.com/rssfeeds/8395986"),
    "The Star Tech":   ("MY", 1, False, GN + "site:thestar.com.my/tech+when:1d"),
    "Straits Times Tech": ("GL", 2, False, GN + "site:straitstimes.com+(tech+OR+AI+OR+chip+OR+cyber)+when:1d"),
    "OpenAI status":   ("GL", 2, True,  "https://status.openai.com/history.rss"),
    "Claude status":   ("GL", 2, True,  "https://status.claude.com/history.rss"),
    "Outage news":     ("GL", 1, False, GN + "(outage+OR+%22went+down%22+OR+%22down+for+thousands%22)+(ChatGPT+OR+Google+OR+AWS+OR+Microsoft+OR+Cloudflare+OR+Instagram+OR+WhatsApp+OR+X)+when:1d"),
}
# Fast lane (Wilson, 10 Dec): one report is enough from an official newsroom or a wire service.
TRUSTED = {"OpenAI", "Anthropic", "Google AI blog", "Google DeepMind", "NVIDIA", "Microsoft", "Meta", "Reuters"}
FAST_MAX_AGE_H = 8      # single trusted outlet: allowed up to 8h old (Wilson 12 Dec 'yes 1'; was 2h)
NEWSY = r"launch|introduc|announc|releas|unveil|rolls? out|now available|GPT-?\d|gemini \d|llama \d|model|acqui|merger|invest|billion|partnership|deal|price|ban|lawsuit|sues|resign|appoint|ceo|export|outage|breach"
ROUTINE = r"customer|case study|how .{0,40} uses|webinar|podcast|recap|tips|guide to|best practices|event|livestream|hackathon|community|spotlight|story of"
TECH_OLD = {r"\bAI\b": 3, r"artificial intelligence": 3, r"\bchips?\b": 2, r"semiconductor": 2, r"data ?cent(er|re)s?": 2,
        r"\bGPU": 2, r"\bLLM": 2, r"chatbot": 2, r"\bmodel\b": 1, r"openai|chatgpt|anthropic|claude|gemini|deepmind|nvidia|copilot|grok|xai\b|mistral|deepseek|llama": 3}
TECH = dict(TECH_OLD, **{  # 12 Dec: broader net (Wilson): big tech, cyber, outages, devices, robots, regulation
    r"cyber ?(attack|security|crime)|ransomware|hack(ed|ers?)?\b|data breach|data leak": 3,
    r"deepfake|spyware|malware": 2, r"outage|went down|shut ?down": 2,
    r"\btech(nology)?\b": 1, r"layoffs?|job cuts|redundanc": 2,
    r"apple|iphone|samsung|tesla|huawei|tsmc|intel\b|\bamd\b|qualcomm|broadcom|microsoft|google|\bmeta\b|amazon|\baws\b|starlink|spacex|tiktok|bytedance|\bx\.com|twitter": 2,
    r"smartphone|robot|humanoid|self-driving|robotaxi|quantum|satellite|\b[56]g\b|cloud|software|app store|streaming": 2,
    r"privacy|surveillance|antitrust|regulator|\bbans?\b|banned|fined?\b|sanction": 1,
})
BIG = {r"openai|chatgpt": 3, r"anthropic|claude": 3, r"nvidia": 3, r"google|gemini|deepmind": 2, r"microsoft": 2,
       r"\bmeta\b": 2, r"apple": 2, r"musk|xai\b|grok": 2, r"deepseek": 2, r"altman|amodei|huang|pichai|nadella|zuckerberg": 2,
       r"billion|\$\d|IPO|acqui|lawsuit|sues|ban|banned|export control|launch|releases?|unveil|outage|hack|breach|resign|fired|ceo": 1,
       r"tesla|samsung|tsmc|huawei|intel\\b|qualcomm|broadcom|amazon|\\baws\\b|spacex|starlink|tiktok": 2,
       r"cyber ?attack|ransomware|data breach|outage|layoffs?|job cuts|antitrust|fined?\\b": 2,
       r"malaysia|johor|anwar|putrajaya|MITI|MIDA|MDEC": 3}
CASE = {r"\bAI\b", r"\bLLM", r"\bGPU", r"IPO", r"MITI|MIDA|MDEC"}
STOP = set("the a an of to in on for and with by at from is are as its it be new says said will has have over after into than "
           "about more what how why who this that their they you your can could would just now amid report reports up out not".split())

# Gate (tune here; all deterministic)
TOPUP_WINDOW_H = 20     # top-up mode looks back this far
TOPUP_BAR = 0.6         # top-up mode: score bar x this
WINDOW_H = 6           # only stories first seen in the last N hours
SINGLE_MIN_SCORE = 8  # single trusted outlet (was 11); the judge still needs audience_fit>=4
MIN_OUTLETS = 2        # independent outlets reporting it (Wilson's 2-outlet rule)
MIN_SCORE = 12         # total score to count as "big"
MIN_SCORE_MY = 8       # Malaysia stories: lower bar (fewer outlets cover local news)
JOIN_MAX, JOIN_AVG = 0.5, 0.4   # clustering: best match and average match needed to join a story

def hits(table, blob): return sum(w for k, w in table.items() if re.search(k, blob, 0 if k in CASE else re.I))

def get(url):
    raw = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20).read()
    if raw[:2] == b"\x1f\x8b":  # some servers (e.g. DeepMind) send gzip even when not asked
        import gzip; raw = gzip.decompress(raw)
    return raw.lstrip(b"\xef\xbb\xbf \r\n\t")  # BOM / leading whitespace breaks the XML parser

def parse(outlet, raw):
    track, weight, readable, _ = FEEDS[outlet]
    A = "{http://www.w3.org/2005/Atom}"; M = "{http://search.yahoo.com/mrss/}"
    root = ET.fromstring(raw); out = []
    for it in root.findall(".//item") or root.findall(f".//{A}entry"):
        g = lambda *t: next(((x.text or x.get("href") or "").strip() for x in (it.find(k) for k in t) if x is not None and (x.text or x.get("href"))), "")
        title = html.unescape(g("title", A + "title"))
        title = re.sub(r"\s+-\s+[A-Za-z .]+$", "", title) if "news.google" in FEEDS[outlet][3] else title
        link = g("link", A + "link")
        d = g("pubDate", A + "published", A + "updated", "{http://purl.org/dc/elements/1.1/}date")
        try: date = parsedate_to_datetime(d)
        except Exception:
            try: date = dt.datetime.fromisoformat(d.replace("Z", "+00:00"))
            except Exception: continue
        if date.tzinfo is None: date = date.replace(tzinfo=dt.timezone.utc)
        summ = " ".join(re.sub("<[^>]+>", " ", html.unescape(g("description", A + "summary"))).split())[:500]
        img = next((x.get("url") for x in (it.find(M + "content"), it.find(M + "thumbnail"), it.find("enclosure")) if x is not None and x.get("url")), "")
        out.append(dict(title=title.strip(), outlet=outlet, track=track, weight=weight, readable=readable and "news.google" not in link,
                        url=link, date=date.astimezone(dt.timezone.utc).isoformat(), summary=summ, image_url=img))
    return out

def toks(t):
    t = re.sub(r"[’']s\b", "", t.lower())
    return {w for w in re.findall(r"[a-z0-9$%.]+", t) if w not in STOP and len(w) > 2}

def parse_html(outlet, raw):
    """Newsroom page with no RSS (Anthropic). Takes article links + titles; the time is when we first saw the
    link (state/html_seen.json). On the very first run everything is marked old, so nothing fires on old news."""
    page = raw.decode("utf-8", "replace"); base = re.match(r"https://[^/]+", FEEDS[outlet][3][5:]).group()
    seenf = STATE / "html_seen.json"
    first_run = not seenf.exists()
    seen = json.loads(seenf.read_text()) if seenf.exists() else {}
    now = dt.datetime.now(dt.timezone.utc).isoformat(); out = []
    for href, inner in re.findall(r'<a[^>]+href="((?:https://www\.anthropic\.com)?/(?:news/[^"#?]+|claude-[^"#?/]+))"[^>]*>(.*?)</a>', page, re.S):
        url = href if href.startswith("http") else base + href
        text = " ".join(html.unescape(re.sub("<[^>]+>", " ", inner)).split())
        title = re.split(r"\s(?:Announcements|Product|Policy|Research|Company|Societal Impacts|Economic Research)\s|\s[A-Z][a-z]{2} \d{1,2}, \d{4}", text)[0].strip()
        if len(title) < 15 or url in (o["url"] for o in out): continue
        if url not in seen: seen[url] = "1970-01-01T00:00:00+00:00" if first_run else now
        out.append(dict(title=title, outlet=outlet, track="GL", weight=FEEDS[outlet][1], readable=True, url=url,
                        date=seen[url], summary="", image_url=""))
    seenf.write_text(json.dumps(dict(list(seen.items())[-400:]), indent=0))
    return out

FAILS = {}  # outlet -> error of the last fetch_all() (read by health.py)

def get_gn(urls):
    """Google News searches (Reuters, NST, BusinessToday, Star, Edge) all hit news.google.com, which answers
    HTTP 429 when several arrive at once from a GitHub runner. Fetch them one after another, spaced out,
    and back off (4s, 12s, 25s) on 429/503. Returns {url: bytes or Exception}."""
    import time, urllib.error
    res = {}
    for n, u in enumerate(urls):
        if n: time.sleep(1.5)
        for wait in (0, 4, 12, 25):
            if wait: time.sleep(wait)
            try: res[u] = get(u); break
            except urllib.error.HTTPError as e:
                res[u] = e
                if e.code not in (429, 500, 502, 503, 504): break  # busy/overloaded: back off and retry
            except Exception as e: res[u] = e; break
    return res

def fetch_all():
    items, log = [], []
    FAILS.clear()
    gn = [f[3] for f in FEEDS.values() if f[3].startswith(GN)]
    with cf.ThreadPoolExecutor(12) as ex:
        gn_fut = ex.submit(get_gn, gn)  # one worker for all Google News searches, the rest in parallel
        def via_gn(u):
            r = gn_fut.result()[u]
            if isinstance(r, Exception): raise r
            return r
        futs = {ex.submit(via_gn if f[3].startswith(GN) else get, f[3].removeprefix("html:")): o for o, f in FEEDS.items()}
        for fu in cf.as_completed(futs):
            o = futs[fu]
            try:
                got = (parse_html if FEEDS[o][3].startswith("html:") else parse)(o, fu.result())
                items += got; log.append(f"{o}:{len(got)}")
            except Exception as e: log.append(f"{o}:FAIL({str(e)[:40]})"); FAILS[o] = str(e)[:80]
    print(" ".join(sorted(log)), file=sys.stderr)
    return items

def cluster(items):
    """Average-linkage clustering on IDF-weighted token overlap. Titles must share >=2 rare-ish words
    (stops one shared name like 'Nvidia' or 'Trump' from pulling unrelated pieces in)."""
    df = {}
    for i in items:
        i["_t"] = toks(i["title"]); i["_b"] = i["_t"] | toks(i["summary"][:200])
        for w in i["_b"]: df[w] = df.get(w, 0) + 1
    N = len(items) or 1
    idf = lambda w: math.log(N / df.get(w, 1))
    def sim(a, b):
        if len(a["_t"] & b["_t"]) < 2: return 0
        sh = a["_t"] & b["_b"] | a["_b"] & b["_t"]
        return sum(idf(w) for w in sh) / max(1e-9, min(sum(idf(w) for w in a["_t"]), sum(idf(w) for w in b["_t"])))
    items.sort(key=lambda i: i["date"])
    clusters = []
    for i in items:
        cand = [(sum(sim(i, j) for j in c) / len(c), max(sim(i, j) for j in c), c) for c in clusters]
        cand = [x for x in cand if x[1] >= JOIN_MAX and x[0] >= JOIN_AVG]
        if cand: max(cand, key=lambda x: x[0])[2].append(i)
        else: clusters.append([i])
    merged = True  # second pass: merge clusters whose items clearly match (same story split by arrival order)
    while merged:
        merged = False
        for a in range(len(clusters)):
            for b in range(a + 1, len(clusters)):
                ca, cb = clusters[a], clusters[b]
                avg = sum(sim(x, y) for x in ca for y in cb) / (len(ca) * len(cb))
                if avg >= JOIN_AVG and max(sim(x, y) for x in ca for y in cb) >= JOIN_MAX:
                    ca.extend(cb); del clusters[b]; merged = True; break
            if merged: break
    for c in clusters:  # relevance of each item = average similarity to the rest of its story
        for i in c: i["rel"] = round(sum(sim(i, j) for j in c if j is not i) / max(1, len(c) - 1), 2) if len(c) > 1 else 1.0
    return clusters

def score(c, now):
    by = {}
    for i in sorted(c, key=lambda i: -i["rel"]): by.setdefault(i["outlet"], i)  # best-matching item per outlet
    outlets = list(by.values())
    blob = " ".join(i["title"] + " " + i["summary"][:200] for i in outlets)
    first = min(dt.datetime.fromisoformat(i["date"]) for i in c)
    age_h = (now - first).total_seconds() / 3600
    blob_my = re.sub(r"the edge malaysia|malay mail|malaysiakini|new straits times|the star malaysia", " ", blob, flags=re.I)
    my = bool(re.search(r"malaysia|johor|penang|putrajaya|selangor|kuala lumpur|anwar|MITI|MIDA|MDEC", blob_my, re.I))
    s = 4 * sum(i["weight"] for i in outlets) + min(hits(BIG, blob), 8) + max(0, 4 - age_h)
    lead = max(outlets, key=lambda i: (i["rel"], i["weight"]))  # most central item names the story
    key = "-".join(sorted(sorted(lead["_t"], key=len, reverse=True)[:5]))
    return dict(key=key, score=round(s, 1), outlets=len(outlets), tech=hits(TECH, blob), my=my, age_h=round(age_h, 1),
                headline=lead["title"], first_seen=first.isoformat(),
                sources=[{k: i[k] for k in ("outlet", "title", "url", "date", "summary", "image_url", "readable", "rel")}
                         for i in sorted(outlets, key=lambda i: -i["rel"])])

def similar_key(a, b): return len(set(a.split("-")) & set(b.split("-"))) >= 3

def write_activity(cl, now):
    """Snapshot of this check for activity.py (Telegram activity log). Not committed (.activity/ is gitignored)."""
    d = ROOT / ".activity"; d.mkdir(exist_ok=True)
    top = [{"headline": c["headline"], "score": c["score"], "bar": MIN_SCORE_MY if c["my"] else MIN_SCORE,
            "outlets": c["outlets"], "my": c["my"], "age_h": c["age_h"],
            "urls": [x["url"] for x in c["sources"]]} for c in cl[:40]]
    # public top-5 for the monitor; rewritten only when the set of top stories changes (keeps commits rare)
    t5 = [{"key": c["key"], "headline": c["headline"], "score": c["score"],
           "bar": MIN_SCORE_MY if c["my"] else MIN_SCORE, "outlets": c["outlets"]} for c in cl[:5]]
    tf = STATE / "top.json"
    old = json.loads(tf.read_text("utf-8")).get("top", []) if tf.exists() else None
    if old is None or [x["key"] for x in old] != [x["key"] for x in t5]:
        tf.write_text(json.dumps({"generated_myt": now.astimezone(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="minutes"),
                                  "top": t5}, ensure_ascii=False, indent=1), "utf-8")
    (d / "now.json").write_text(json.dumps({"at": now.isoformat(), "feeds": len(FEEDS), "fails": dict(FAILS),
                                            "stories": top}, ensure_ascii=False), "utf-8")

def main():
    now = dt.datetime.now(dt.timezone.utc)
    items = [i for i in fetch_all() if (now - dt.datetime.fromisoformat(i["date"])).total_seconds() < 36 * 3600]
    cl = [score(c, now) for c in cluster(items)]
    cl = [c for c in cl if c["tech"] >= (2 if "--topup" in sys.argv else 3)]  # top-up: a slightly wider AI/tech net
    cl.sort(key=lambda c: (c["my"], -c["score"]))  # big global news first, then Malaysia (Wilson, 10 Dec)
    write_activity(cl, now)
    if "--all" in sys.argv:
        for c in cl[:25]:
            print(f"[{c['score']:>5}] {c['outlets']}o {'MY' if c['my'] else 'GL'} {c['age_h']:>4}h  {c['headline'][:90]}  <- {', '.join(s['outlet'] for s in c['sources'])}")
        return
    seen = [] if "--ignore-seen" in sys.argv else (json.loads((STATE / "seen.json").read_text()) if (STATE / "seen.json").exists() else [])
    test = "--ignore-seen" in sys.argv  # test mode: take the best multi-outlet story even below the "big" bar
    cands = candidates(cl, [k["key"] for k in seen], test, topup="--topup" in sys.argv)
    print(json.dumps(cands, ensure_ascii=False))
    if not cands: print("no big new story", file=sys.stderr)

def candidates(cl, seen_keys, test=False, limit=8, topup=False):
    """Stories that pass the code filter, in priority order (global first, then score). Lanes:
    multi  = 2+ independent outlets, fresh (WINDOW_H) and score >= bar
    single = 1 report from a top source (weight 2: wires, BBC/Guardian/CNBC, official newsrooms), <= 2h old,
             score >= 11 -- only posted if the AI judge says it's breaking (old_fast = the code-only fallback rule)"""
    out = []
    for c in cl:
        bar = MIN_SCORE_MY if c["my"] else MIN_SCORE
        if topup: bar = bar * TOPUP_BAR  # daily top-up: the best stories of the day, not only the biggest
        if c["outlets"] >= MIN_OUTLETS:
            if not test and (c["age_h"] > (TOPUP_WINDOW_H if topup else WINDOW_H) or c["score"] < bar): continue
            lane = "multi"
        else:
            if test or c["age_h"] > FAST_MAX_AGE_H or c["score"] < SINGLE_MIN_SCORE: continue
            if not any(FEEDS.get(s["outlet"], (0, 1))[1] >= 2 for s in c["sources"]): continue
            lane = "single"
        if not any(s["readable"] for s in c["sources"]): continue
        if any(similar_key(c["key"], k) for k in seen_keys): continue
        c["lane"], c["bar"] = lane, bar
        c["old_fast"] = lane == "single" and any(s["outlet"] in TRUSTED for s in c["sources"]) \
            and bool(re.search(NEWSY, c["headline"], re.I)) and not re.search(ROUTINE, c["headline"], re.I)
        c["fast_lane"] = lane == "single"
        out.append(c)
        if len(out) >= limit: break
    return out

def choose(cands, judged, topup=False):
    """Final pick. With the judge: fixed rules on its verdict. Judge failed: old code-only rules (fail open)."""
    from judge import approve
    for c in cands:
        if judged and approve(c, c.get("judge"), topup): return c
        if not judged and (c["lane"] == "multi" or c["old_fast"]): return c
    return None

if __name__ == "__main__": main()
