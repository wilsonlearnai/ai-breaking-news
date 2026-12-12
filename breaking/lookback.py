"""Lookback: which stories of the last ~2 days would the BROADER rules have flagged? (Wilson, 12 Dec)
Replays feeds (widened to 2 days) through the new keyword net, scores, 2-outlet + bar rules and the judge,
and marks which of them the OLD keyword net would have missed. Nothing is posted or saved to state/.
usage: python breaking/lookback.py <out_dir> [hours=48] [top=30]  -> <out_dir>/lookback.json + lookback.md"""
import sys, json, re, pathlib, tempfile, datetime as dt
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "breaking"))
import watch as W, judge, run as R

out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
HOURS = float(sys.argv[2]) if len(sys.argv) > 2 else 48
TOP = int(sys.argv[3]) if len(sys.argv) > 3 else 30
W.STATE = pathlib.Path(tempfile.mkdtemp())
for o, f in list(W.FEEDS.items()):
    if "when:1d" in f[3]: W.FEEDS[o] = f[:3] + (f[3].replace("when:1d", "when:2d"),)
W.FEEDS.pop("Anthropic", None)  # undated page

now = dt.datetime.now(dt.timezone.utc)
items = [i for i in W.fetch_all() if (now - dt.datetime.fromisoformat(i["date"])).total_seconds() < HOURS * 3600]
cl = [W.score(c, now) for c in W.cluster(items)]
for c in cl:
    blob = " ".join(s["title"] + " " + (s.get("summary") or "") for s in c["sources"])
    c["tech_old"] = W.hits(W.TECH_OLD, blob)
seen = json.loads((ROOT / "state" / "seen.json").read_text("utf-8")) if (ROOT / "state" / "seen.json").exists() else []
seen_keys = [k["key"] for k in seen]
pool = [c for c in cl if c["tech"] >= 3 and c["outlets"] >= W.MIN_OUTLETS
        and c["score"] >= (W.MIN_SCORE_MY if c["my"] else W.MIN_SCORE) and any(s["readable"] for s in c["sources"])]
pool.sort(key=lambda c: -c["score"])
pool = pool[:TOP]
R.ensure_cli()
verdicts = {}
for k in range(0, len(pool), 15):
    batch = pool[k:k + 15]
    try: judge.judge(batch, {}, W.similar_key)
    except Exception as e: print("judge failed:", e, file=sys.stderr)
rows = []
for c in pool:
    v = c.get("judge")
    rows.append({"headline": c["headline"], "outlets": c["outlets"], "score": c["score"], "age_h": c["age_h"], "my": c["my"],
                 "old_net_would_catch": c["tech_old"] >= 3, "already_posted": any(W.similar_key(c["key"], k) for k in seen_keys),
                 "judge": v, "approved": bool(v and judge.approve(c, v))})
(out / "lookback.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), "utf-8")
ok = [r for r in rows if r["approved"]]
new_only = [r for r in ok if not r["old_net_would_catch"]]
md = [f"# Lookback {HOURS:.0f}h: {len(items)} items, {len(cl)} stories, {len(rows)} passed the broad net, {len(ok)} approved ({len(new_only)} only the broader net found)", ""]
for r in sorted(rows, key=lambda r: (not r["approved"], -r["score"])):
    j = r["judge"] or {}
    md.append(f"- {'✅' if r['approved'] else '✖'} {'🆕' if not r['old_net_would_catch'] else '  '} {r['headline'][:90]} · {r['outlets']} outlets · score {r['score']} · {j.get('type','?')}/fit {j.get('audience_fit','?')}"
              f"{' · already posted' if r['already_posted'] else ''}{'' if r['approved'] else ' · ' + str(j.get('reason', 'no verdict'))[:70]}")
(out / "lookback.md").write_text("\n".join(md), "utf-8")
print("\n".join(md))
