"""Source test (Wilson, 12 Dec): would MORE SOURCES deliver more breaking stories per day, with the SAME judge and bar?
Fetches the live feeds plus candidate new feeds (NEW below, NOT added to the live watcher), replays checks over the
last N days and counts stories that pass the existing gate + AI judge (no daily cap, no gap), before (live feeds only)
and after (live + new). Detection only: nothing is written to state/, nothing is posted.
usage: python breaking/srctest.py <out_dir> [days=3] [step_min=30]"""
import sys, json, pathlib, tempfile, datetime as dt, collections, re
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "breaking"))
import watch as W, judge as J, run as R

out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
DAYS = int(sys.argv[2]) if len(sys.argv) > 2 else 3
STEP = int(sys.argv[3]) if len(sys.argv) > 3 else 30
MYT = dt.timezone(dt.timedelta(hours=8))
W.STATE = pathlib.Path(tempfile.mkdtemp())
import urllib.parse, shutil, subprocess, os
GNZ = "https://news.google.com/rss/search?hl=zh-CN&gl=CN&ceid=CN:zh-Hans&q="
zq = lambda q: urllib.parse.quote(q, safe="+():")  # Chinese search terms must be percent-encoded
_get = W.get
def _lenient(url):  # 36Kr etc. send bare '&' that breaks the XML parser
    raw = _get(url)
    return re.sub(rb"&(?!#?\w+;)", b"&amp;", raw)
W.get = _lenient
NEW = {  # outlet: (track, weight, readable, url)
    # Chinese tech
    "36Kr":           ("CN", 1, True,  "https://36kr.com/feed"),
    "IT之家":          ("CN", 1, True,  "https://www.ithome.com/rss/"),
    "新浪科技":         ("CN", 1, False, GNZ + zq("site:tech.sina.com.cn+when:3d")),
    "中文科技(GNews)":   ("CN", 1, False, GNZ + zq("DeepSeek+OR+华为+OR+阿里巴巴+OR+字节跳动+OR+小米+OR+英伟达+OR+OpenAI+OR+Anthropic+when:3d")),
    # MY / SG tech
    "The Star Tech":  ("MY", 1, False, W.GN + "site:thestar.com.my/tech+when:3d"),
    "Straits Times Tech": ("GL", 2, False, W.GN + "site:straitstimes.com+(tech+OR+AI+OR+chip+OR+cyber)+when:3d"),
    "CNA Tech":       ("GL", 1, True,  "https://www.channelnewsasia.com/rssfeeds/8395986"),
    # first-hand
    "Apple Newsroom": ("GL", 2, True,  "https://www.apple.com/newsroom/rss-feed.rss"),
    "AWS":            ("GL", 2, True,  "https://aws.amazon.com/about-aws/whats-new/recent/feed/"),
    # outage signals (official status pages + news searches)
    "OpenAI status":  ("GL", 2, True,  "https://status.openai.com/history.rss"),
    "Claude status":  ("GL", 2, True,  "https://status.claude.com/history.rss"),
    "Cloudflare status": ("GL", 2, True, "https://www.cloudflarestatus.com/history.rss"),
    "GitHub status":  ("GL", 2, True,  "https://www.githubstatus.com/history.rss"),
    "Outage news":    ("GL", 1, False, W.GN + "(outage+OR+%22went+down%22+OR+%22down+for+thousands%22)+(ChatGPT+OR+Google+OR+AWS+OR+Microsoft+OR+Cloudflare+OR+Instagram+OR+WhatsApp+OR+X)+when:3d"),
}
NEW_NAMES = set(NEW)
for o, f in list(W.FEEDS.items()):
    if "when:1d" in f[3]: W.FEEDS[o] = f[:3] + (f[3].replace("when:1d", f"when:{DAYS}d"),)
W.FEEDS.pop("Anthropic", None)
W.FEEDS.update(NEW)

now = dt.datetime.now(dt.timezone.utc)
items = W.fetch_all()
for i in items: i["_d"] = dt.datetime.fromisoformat(i["date"])
start = now - dt.timedelta(days=DAYS)
cov = {}
for o in W.FEEDS:
    ds = [i["_d"] for i in items if i["outlet"] == o]
    cov[o] = {"new": o in NEW_NAMES, "items": len(ds), "in_period": sum(1 for d in ds if d >= start), "error": W.FAILS.get(o)}

CN_TERMS = r"DeepSeek|华为|阿里|字节|小米|腾讯|百度|英伟达|OpenAI|苹果|特斯拉|芯片|大模型|AI|人工智能|宕机|故障|崩溃|发布|Anthropic|微软|谷歌|美团|京东|比亚迪|蔚来|理想|台积电"
def translate(titles):
    """One cheap batch (Haiku): Chinese headlines -> English, so the normal clustering/judge can match them to Western stories."""
    schema = {"type": "object", "additionalProperties": False, "required": ["t"], "properties": {"t": {"type": "array", "items": {"type": "string"}}}}
    system = "Translate each Chinese tech headline into a plain English news headline. Keep company/product names and numbers exact. Return the same count and order."
    prompt = json.dumps(titles, ensure_ascii=False)
    exe = shutil.which("claude")
    with __import__("tempfile").TemporaryDirectory() as tmp:
        sp = pathlib.Path(tmp) / "s.txt"; sp.write_text(system, "utf-8")
        r = subprocess.run([exe, "-p", "--output-format", "json", "--model", "claude-haiku-5-5", "--max-turns", "3", "--tools", "", "--system-prompt-file", str(sp),
                            "--json-schema", json.dumps(schema)], input=prompt, capture_output=True, text=True, encoding="utf-8", cwd=tmp, timeout=300)
    return json.loads(r.stdout)["structured_output"]["t"]
R.ensure_cli()
cn_items = [i for i in items if i["track"] == "CN" and i["_d"] >= start and re.search(CN_TERMS, i["title"])][:120]
try:
    en = translate([i["title"] for i in cn_items])
    for i, e in zip(cn_items, en): i["title_cn"], i["title"], i["summary"] = i["title"], e, ""
    cn_items = cn_items[:len(en)]
except Exception as ex:
    print("translation failed:", str(ex)[:200], file=sys.stderr); cn_items = []
for i in items:
    if i["track"] == "CN" and "title_cn" not in i: i["_drop"] = True
items = [i for i in items if not i.get("_drop")]
cache = {}
def ticks_for(its):
    res, t = [], start
    while t <= now:
        cur = [dict(i) for i in its if i["_d"] <= t and (t - i["_d"]).total_seconds() < 36 * 3600]
        cl = [W.score(c, t) for c in W.cluster(cur)] if cur else []
        cl = [c for c in cl if c["tech"] >= 3]
        cl.sort(key=lambda c: (c["my"], -c["score"]))
        res.append((t, cl)); t += dt.timedelta(minutes=STEP)
    return res

def simulate(its, topup=False):
    tk = ticks_for(its); picks, seen = [], []
    first = []
    for t, cl in tk:
        for c in W.candidates([dict(c) for c in cl], [], topup=topup):
            if not any(W.similar_key(c["key"], f["key"]) for f in first) and not any(W.similar_key(k, c["key"]) for k in cache): first.append(c)
    for n in range(0, len(first), 15): J.judge(first[n:n + 15], cache, W.similar_key)
    for t, cl in tk:
        cands = W.candidates([dict(c) for c in cl], seen, topup=topup)
        if not cands: continue
        J.judge(cands, cache, W.similar_key)
        c = W.choose(cands, True, topup)
        # (topup=True is today's daily top-up rule: bar x0.6, 20h window, fit>=2)
        if c:
            seen.append(c["key"])
            picks.append({"day": t.astimezone(MYT).date().isoformat(), "at": t.astimezone(MYT).strftime("%d %b %H:%M"), "key": c["key"], "headline": c["headline"],
                          "first": c["first_seen"], "score": c["score"], "fit": (c.get("judge") or {}).get("audience_fit"), "jtype": (c.get("judge") or {}).get("type"), "lane": c["lane"], "sources": [s["outlet"] for s in c["sources"]]})
    return picks

before = simulate([i for i in items if i["outlet"] not in NEW_NAMES])
after = simulate(items)
light = [p for p in simulate(items, True) if not any(W.similar_key(p['key'], q['key']) for q in after)]
per_day = lambda ps: dict(sorted(collections.Counter(p["day"] for p in ps).items()))
same = lambda p, ps: any(W.similar_key(p["key"], q["key"]) for q in ps)
added = [p for p in after if not same(p, before)]
by_src = collections.defaultdict(list)
for p in after:
    for s in set(p["sources"]) & NEW_NAMES: by_src[s].append(p["headline"])
cn = cn_items
res = {"light": light, "days": DAYS, "before_per_day": per_day(before), "after_per_day": per_day(after), "before": before, "after": after, "added": added,
       "by_new_source": by_src, "coverage": cov, "cn_items_matching": len(cn), "cn_examples": [f'{i["title"]} <- {i.get("title_cn","")[:40]}' for i in cn[:15]]}
def funnel(ps):
    """Live rules on top of the qualifying stories: 45-min gap (bypass score>=30) by first-seen time, then 6/day cap."""
    ps = sorted(ps, key=lambda p: p["first"]); keep, lost_gap, lost_cap, last = [], [], [], None
    for p in ps:
        t = dt.datetime.fromisoformat(p["first"]); day = t.astimezone(MYT).date()
        if sum(1 for k in keep if dt.datetime.fromisoformat(k["first"]).astimezone(MYT).date() == day) >= W_MAX: lost_cap.append(p); continue
        if last and (t - last).total_seconds() < 45 * 60 and p["score"] < 30: lost_gap.append(p); continue
        keep.append(p); last = t
    return keep, lost_gap, lost_cap
W_MAX = 6
keep, lost_gap, lost_cap = funnel(after)
(out / "srctest.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
L = [f"# Source test, last {DAYS} days (judge + bar unchanged, no caps)", "",
     f"Before (live feeds): {len(before)} qualifying stories, per day {per_day(before)}",
     f"After (+new sources): {len(after)} qualifying stories, per day {per_day(after)}", "", f"Added by the new sources ({len(added)}):"]
L += [f"- {p['at']} [{p['lane']}] {p['headline'][:100]} <- {', '.join(p['sources'])}" for p in added]
def by_day(ps, tag):
    o = [f"## {tag}"]
    for day in sorted({p["day"] for p in ps}):
        dd = sorted([p for p in ps if p["day"] == day], key=lambda p: p["first"])
        o.append(f"{day} ({len(dd)})")
        o += [f"- {dt.datetime.fromisoformat(p['first']).astimezone(MYT).strftime('%d %b %H:%M')} | {p['headline'][:95]} | {', '.join(p['sources'][:4])}{'…' if len(p['sources'])>4 else ''} | score {p['score']:g}" + (f" | fit {p['fit']}/5 {p['jtype']}" if p.get('fit') else "") for p in dd]
    return o
L += [""] + by_day(after, f"A. BREAKING (passes today's bar), {len(after)}") + [""] + by_day(light, f"B. LIGHTER 'big news' tier adds, {len(light)}")
L += ["", "Stories involving each new source:"]
for s, hs in by_src.items(): L += [f"- {s} ({len(hs)}): " + " | ".join(h[:70] for h in hs[:3])]
L += ["", f"FUNNEL (after): {len(after)} qualify -> lost to 45-min gap: {len(lost_gap)} -> lost to 6/day cap: {len(lost_cap)} -> {len(keep)} sent to production, per day {per_day(keep)}"]
L += [f"  gap-lost: {p['headline'][:80]}" for p in lost_gap]
try:  # what actually happened to stories that reached the Writer in production
    lg = json.loads((ROOT / "state" / "log.json").read_text("utf-8"))
    cause = lambda e: ("posted/ready" if e["status"] == "ready" else "photo" if re.search(r"photo|POSTER_NO", e.get("why", "")) else "fact/number" if "number" in e.get("why", "") else
                       "allegation / 2 outlets" if "allegation" in e.get("why", "") or "outlets" in e.get("why", "") else "tool error" if e["status"] == "error" else "reviewer/other")
    cnt = collections.Counter(cause(e) for e in lg)
    L += ["", f"PRODUCTION OUTCOMES ({len(lg)} stories reached the Writer since 11 Dec 13:04): " + ", ".join(f"{k} {v}" for k, v in cnt.most_common())]
except Exception as ex: L += ["", f"(production log unreadable: {ex})"]
L += ["", "Feed status:"] + [f"- {'NEW ' if c['new'] else ''}{o}: {c['in_period']} items in period{' ERROR ' + c['error'] if c['error'] else ''}" for o, c in cov.items()]
L += ["", f"Chinese items translated and fed in: {len(cn)}"] + [f"- {t}" for t in res["cn_examples"][:10]]
(out / "srctest.md").write_text("\n".join(L), "utf-8")
print("\n".join(L))
