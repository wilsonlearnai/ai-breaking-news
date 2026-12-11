"""Watchdog for the breaking-news watcher (no AI, fixed rules). Runs hourly from health.yml.
Alerts on Telegram when:
  - the watcher workflow is disabled
  - no successful watcher run in the last STALL_H hours
  - 3+ failed watcher runs in the last hour
Every run writes state/status.json (public, read by the dashboard and the daily Claude review):
runs, failures, stories by status, cron delay, dead feeds. At DAILY_HOUR_MYT it also sends a short daily report.
Repeated alerts are muted: the same problem is re-sent at most every REMIND_H hours (state/health.json).
env: GITHUB_TOKEN GITHUB_REPOSITORY TG_TOKEN TG_CHAT_ID [FORCE_DAILY=1]"""
import os, io, sys, json, pathlib, contextlib, urllib.request, datetime as dt
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from tg import telegram

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE = ROOT / "state"; STATE.mkdir(exist_ok=True)
REPO = os.environ.get("GITHUB_REPOSITORY", "wilsonlearnai/ai-breaking-news")
MYT = dt.timezone(dt.timedelta(hours=8))
STALL_H, REMIND_H, DAILY_HOUR_MYT = 2, 6, 9
now = dt.datetime.now(dt.timezone.utc)

def api(path):
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/{path}",
                                 headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                                          "Accept": "application/vnd.github+json"})
    return json.loads(urllib.request.urlopen(req, timeout=30).read())

def ts(s): return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))

def runs(hours):
    """Watcher runs created in the last `hours` hours (newest first)."""
    since = (now - dt.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out, page = [], 1
    while True:
        r = api(f"actions/workflows/watch.yml/runs?per_page=100&page={page}&created=>={since}")["workflow_runs"]
        out += r
        if len(r) < 100 or page >= 5: return out
        page += 1

def feeds():
    """Which feeds fail right now (same fetch code as the watcher)."""
    import watch
    with contextlib.redirect_stderr(io.StringIO()):
        try: watch.fetch_all()
        except Exception as e: return {"(all)": str(e)[:80]}
    return dict(watch.FAILS)

def main():
    hs_path = STATE / "health.json"
    hs = json.loads(hs_path.read_text()) if hs_path.exists() else {"alerts": {}}
    problems = {}
    wf = api("actions/workflows/watch.yml")
    if wf.get("state") != "active":
        problems["disabled"] = f"The watcher workflow is {wf.get('state')}. Turn it back on: Actions → breaking-news → Enable workflow."
    rs = runs(24)
    tick = [r for r in rs if r["event"] in ("schedule", "workflow_dispatch")]  # dispatch = cron-job.org timer (and manual tests)
    ok = [r for r in tick if r["conclusion"] == "success"]
    if not ok or ts(ok[0]["created_at"]) < now - dt.timedelta(hours=STALL_H):
        last = ts(ok[0]["created_at"]).astimezone(MYT).strftime("%d %b %H:%M") if ok else "none in 24h"
        problems["stalled"] = f"No successful watcher run in {STALL_H}h (last: {last} MYT). Check the cron-job.org timer and GitHub Actions."
    failed_1h = [r for r in tick if r["conclusion"] == "failure" and ts(r["created_at"]) > now - dt.timedelta(hours=1)]
    if len(failed_1h) >= 3:
        problems["failing"] = f"{len(failed_1h)} watcher runs failed in the last hour. Latest: {failed_1h[0]['html_url']}"

    # alert new problems, remind old ones every REMIND_H hours, announce recoveries
    sent = hs.get("alerts", {})
    for k, msg in problems.items():
        last = sent.get(k)
        if not last or ts(last) < now - dt.timedelta(hours=REMIND_H):
            telegram(f"🚨 AI 快讯 watcher problem\n{msg}")
            sent[k] = now.isoformat()
    for k in [k for k in sent if k not in problems]:
        telegram(f"✅ Fixed: {k} (watcher is healthy again)")
        del sent[k]
    hs["alerts"] = sent

    # public status.json every run; Telegram daily report once a day
    my = now.astimezone(MYT)
    log = json.loads((STATE / "log.json").read_text()) if (STATE / "log.json").exists() else []
    day = [e for e in log if e["at"] >= (my - dt.timedelta(hours=24)).isoformat(timespec="minutes")]
    by = {}
    for e in day: by[e["status"]] = by.get(e["status"], 0) + 1
    starts = sorted(ts(r["created_at"]) for r in tick)
    gaps = [(b - a).total_seconds() / 60 for a, b in zip(starts, starts[1:])]
    bad = feeds()
    status = {
        "generated_myt": my.isoformat(timespec="minutes"),
        "workflow_state": wf.get("state"),
        "runs_1h": sum(1 for r in tick if ts(r["created_at"]) > now - dt.timedelta(hours=1)),
        "last_run_myt": ts(tick[0]["created_at"]).astimezone(MYT).isoformat(timespec="minutes") if tick else None,
        "runs_24h": len(tick), "failed_runs_24h": sum(1 for r in tick if r["conclusion"] == "failure"),
        "avg_gap_min": round(sum(gaps) / len(gaps), 1) if gaps else None,
        "max_gap_min": round(max(gaps), 1) if gaps else None,
        "stories_24h": by,
        "stories": [{k: e.get(k) for k in ("at", "status", "headline", "why")} for e in day],
        "failing_feeds": bad,
        "open_problems": problems,
    }
    (STATE / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=1), "utf-8")
    if os.environ.get("FORCE_DAILY") or (my.hour == DAILY_HOUR_MYT and hs.get("daily") != my.date().isoformat()):
        lines = [f"📊 AI 快讯 daily report ({my:%d %b})",
                 "✅ All OK" if not problems else "⚠️ " + "; ".join(problems),
                 f"Runs 24h: {len(tick)} ({status['failed_runs_24h']} failed), avg every {status['avg_gap_min']} min, longest gap {status['max_gap_min']} min",
                 "Stories 24h: " + (", ".join(f"{k} {v}" for k, v in by.items()) or "none")]
        lines += [f"• {e['status']}: {e['headline'][:70]}" for e in day[-6:]]
        if bad: lines.append("Feeds failing now: " + ", ".join(f"{o} ({w[:40]})" for o, w in bad.items()))
        telegram("\n".join(lines))
        hs["daily"] = my.date().isoformat()
    hs_path.write_text(json.dumps(hs, indent=1))
    print(json.dumps({"problems": problems}, ensure_ascii=False))

if __name__ == "__main__": main()
