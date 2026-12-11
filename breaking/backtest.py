"""Backtest: which stories would the CURRENT rules have flagged over the last N days?
Detection only: no Claude, no posting, no state written. Replays a check every STEP minutes
using the items the feeds still expose (Google News searches widened to the full period).
usage: python breaking/backtest.py [days=7] [step_min=5]  -> prints a report, writes backtest.json"""
import sys, json, re, tempfile, pathlib, datetime as dt
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import watch as W

DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 7
STEP = int(sys.argv[2]) if len(sys.argv) > 2 else 5
MAX_PER_DAY, MIN_GAP_MIN = 6, 45
MYT = dt.timezone(dt.timedelta(hours=8))

W.STATE = pathlib.Path(tempfile.mkdtemp())  # never touch the real state/
for o, f in list(W.FEEDS.items()):
    if "when:1d" in f[3]:
        W.FEEDS[o] = f[:3] + (f[3].replace("when:1d", f"when:{DAYS}d"),)
W.FEEDS.pop("Anthropic", None)  # its page has no dates; live runs date items by first sighting

now = dt.datetime.now(dt.timezone.utc)
items = W.fetch_all()
for i in items: i["_d"] = dt.datetime.fromisoformat(i["date"])
start = now - dt.timedelta(days=DAYS)

# feed history coverage
cov = {}
for o in W.FEEDS:
    ds = [i["_d"] for i in items if i["outlet"] == o]
    cov[o] = {"items": len(ds), "oldest_myt": min(ds).astimezone(MYT).strftime("%d %b %H:%M") if ds else None,
              "full": bool(ds) and min(ds) <= start, "error": W.FAILS.get(o)}

import judge as J
USE_JUDGE = "--no-judge" not in sys.argv
JF = pathlib.Path("backtest_judge_cache.json")  # reused between backtest runs, so a re-run costs no model calls
cache = json.loads(JF.read_text("utf-8")) if JF.exists() else {}
calls = 0

def clusters_at(t):
    cur = [i for i in items if i["_d"] <= t and (t - i["_d"]).total_seconds() < 36 * 3600]
    if not cur: return []
    cl = [W.score(c, t) for c in W.cluster([dict(i) for i in cur])]
    cl = [c for c in cl if c["tech"] >= 3]
    cl.sort(key=lambda c: (c["my"], -c["score"]))
    return cl

ticks = []
t = start
while t <= now:
    ticks.append((t, clusters_at(t))); t += dt.timedelta(minutes=STEP)

if USE_JUDGE:  # warm the cache: every story that ever passes the code filter, first sighting, 15 per call
    first = []
    for t, cl in ticks:
        for c in W.candidates(cl, []):
            if not any(W.similar_key(c["key"], f["key"]) for f in first) and \
               not any(k == c["key"] or W.similar_key(k, c["key"]) for k in cache): first.append(c)
    for n in range(0, len(first), 15):
        calls += J.judge(first[n:n + 15], cache, W.similar_key)
    JF.write_text(json.dumps(cache, ensure_ascii=False, indent=1), "utf-8")

def simulate(judged):
    global calls
    picks, seen = [], []
    for t, cl in ticks:
        tm = t.astimezone(MYT); day = tm.date().isoformat()
        cands = W.candidates([dict(c) for c in cl], seen)
        if not cands: continue
        if judged: calls += J.judge(cands, cache, W.similar_key)
        c = W.choose(cands, judged)
        made = [p for p in picks if p["day"] == day]
        gap_ok = not picks or (t - picks[-1]["_t"]).total_seconds() >= MIN_GAP_MIN * 60
        if c and len(made) < MAX_PER_DAY and gap_ok:
            seen.append(c["key"])
            picks.append({"_t": t, "day": day, "key": c["key"], "at_myt": tm.strftime("%d %b %H:%M"), "headline": c["headline"],
                          "score": c["score"], "bar": c["bar"], "outlets": [s["outlet"] for s in c["sources"]],
                          "lane": c["lane"], "my": c["my"], "judge": c.get("judge")})
    for p in picks: p.pop("_t")
    return picks

old = simulate(False)
picks = simulate(True) if USE_JUDGE else old
JF.write_text(json.dumps(cache, ensure_ascii=False, indent=1), "utf-8")
same = lambda p, ps: any(W.similar_key(p["key"], q["key"]) for q in ps)
dropped = [p for p in old if not same(p, picks)]
added = [p for p in picks if not same(p, old)]
# what the judge said about every story that passed the code filter
verdicts = [{"headline": next((c["headline"] for _, cl in ticks for c in cl if c["key"] == k), k), **v} for k, v in cache.items()]

def fmt(p):
    j = p.get("judge")
    jt = f" [AI: {j['type']} fit {j['audience_fit']}/5 - {j['reason']}]" if j else ""
    return f"  {p['at_myt']} [{p['score']}/{p['bar']}] {p['lane'].upper()} {'MY ' if p['my'] else ''}{p['headline'][:100]}  <- {', '.join(p['outlets'])}{jt}"

out = {"days": DAYS, "step_min": STEP, "judge_calls": calls, "old_rules": old, "with_judge": picks,
       "dropped_by_judge": dropped, "added_by_judge": added, "verdicts": verdicts, "coverage": cov}
pathlib.Path("backtest.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
print(f"BACKTEST last {DAYS} days, check every {STEP} min, {len(items)} items, judge calls {calls}\n")
print(f"OLD RULES (code only): {len(old)} posters")
for p in old: print(fmt(p))
if USE_JUDGE:
    print(f"\nWITH AI JUDGE: {len(picks)} posters")
    for p in picks: print(fmt(p))
    print(f"\nDROPPED by judge ({len(dropped)}):"); [print(fmt(p)) for p in dropped]
    print(f"\nADDED by judge ({len(added)}):"); [print(fmt(p)) for p in added]
    print(f"\nALL JUDGE VERDICTS ({len(verdicts)} stories passed the code filter):")
    for v in verdicts:
        print(f"  {'POST' if J.approve({'outlets': v.get('outlets', 1)}, v) else 'no  '} {v['type']:8} fit {v['audience_fit']} {v.get('outlets',1)}o  {v['headline'][:90]}  ({v['reason']})")
print("\nFEED HISTORY (full = reaches back the whole period)")
for o, c in cov.items():
    print(f"  {o:18} {c['items']:>4} items, oldest {c['oldest_myt']}, {'FULL' if c['full'] else 'PARTIAL'}{' ERROR ' + c['error'] if c['error'] else ''}")
