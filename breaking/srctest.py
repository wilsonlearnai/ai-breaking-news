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
GNZ = "https://news.google.com/rss/search?hl=zh-CN&gl=CN&ceid=CN:zh-Hans&q="
NEW = {  # outlet: (track, weight, readable, url)
    # Chinese tech
    "36Kr":           ("CN", 1, True,  "https://36kr.com/feed"),
    "IT之家":          ("CN", 1, True,  "https://www.ithome.com/rss/"),
    "新浪科技":         ("CN", 1, True,  "https://rss.sina.com.cn/tech/rollnews.xml"),
    "中文科技(GNews)":   ("CN", 1, False, GNZ + "DeepSeek+OR+华为+OR+阿里巴巴+OR+字节跳动+OR+小米+OR+英伟达+when:3d"),
    # MY / SG tech
    "The Star Tech":  ("MY", 1, True,  "https://www.thestar.com.my/rss/tech/tech-news"),
    "Straits Times Tech": ("GL", 2, True, "https://www.straitstimes.com/news/tech/rss.xml"),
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

def simulate(its):
    tk = ticks_for(its); picks, seen = [], []
    first = []
    for t, cl in tk:
        for c in W.candidates([dict(c) for c in cl], []):
            if not any(W.similar_key(c["key"], f["key"]) for f in first) and not any(W.similar_key(k, c["key"]) for k in cache): first.append(c)
    for n in range(0, len(first), 15): J.judge(first[n:n + 15], cache, W.similar_key)
    for t, cl in tk:
        cands = W.candidates([dict(c) for c in cl], seen)
        if not cands: continue
        J.judge(cands, cache, W.similar_key)
        c = W.choose(cands, True)
        if c:
            seen.append(c["key"])
            picks.append({"day": t.astimezone(MYT).date().isoformat(), "at": t.astimezone(MYT).strftime("%d %b %H:%M"), "key": c["key"], "headline": c["headline"],
                          "score": c["score"], "lane": c["lane"], "sources": [s["outlet"] for s in c["sources"]]})
    return picks

R.ensure_cli()
before = simulate([i for i in items if i["outlet"] not in NEW_NAMES])
after = simulate(items)
per_day = lambda ps: dict(sorted(collections.Counter(p["day"] for p in ps).items()))
same = lambda p, ps: any(W.similar_key(p["key"], q["key"]) for q in ps)
added = [p for p in after if not same(p, before)]
by_src = collections.defaultdict(list)
for p in after:
    for s in set(p["sources"]) & NEW_NAMES: by_src[s].append(p["headline"])
# Chinese-first candidates the strict rules cannot cluster (Chinese titles): headlines with big-company terms, for judgement
CN_TERMS = r"DeepSeek|华为|阿里|字节|小米|腾讯|百度|英伟达|OpenAI|苹果|特斯拉|芯片|大模型|AI|人工智能|宕机|故障|崩溃|发布"
cn = [i for i in items if i["track"] == "CN" and i["_d"] >= start and re.search(CN_TERMS, i["title"])]
res = {"days": DAYS, "before_per_day": per_day(before), "after_per_day": per_day(after), "before": before, "after": after, "added": added,
       "by_new_source": by_src, "coverage": cov, "cn_items_matching": len(cn), "cn_examples": [i["title"] for i in cn[:15]]}
(out / "srctest.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
L = [f"# Source test, last {DAYS} days (judge + bar unchanged, no caps)", "",
     f"Before (live feeds): {len(before)} qualifying stories, per day {per_day(before)}",
     f"After (+new sources): {len(after)} qualifying stories, per day {per_day(after)}", "", f"Added by the new sources ({len(added)}):"]
L += [f"- {p['at']} [{p['lane']}] {p['headline'][:100]} <- {', '.join(p['sources'])}" for p in added]
L += ["", "Stories involving each new source:"]
for s, hs in by_src.items(): L += [f"- {s} ({len(hs)}): " + " | ".join(h[:70] for h in hs[:3])]
L += ["", "Feed status:"] + [f"- {'NEW ' if c['new'] else ''}{o}: {c['in_period']} items in period{' ERROR ' + c['error'] if c['error'] else ''}" for o, c in cov.items()]
L += ["", f"Chinese-source items matching big-company terms: {len(cn)}"] + [f"- {t}" for t in res["cn_examples"][:10]]
(out / "srctest.md").write_text("\n".join(L), "utf-8")
print("\n".join(L))
