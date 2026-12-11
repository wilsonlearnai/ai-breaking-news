"""Pipeline 'agents' status board, code only (no AI). Each stage records what it just did:
  scout (watch + AI judge) · writer · checker · designer · reviewer · publisher
state/agents.json (public, read by the dashboard):
  {"generated_myt", "run_url", "agents": {name: {"status", "last_myt", "secs", "action", "story_id"}},
   "history": [{"at", "agent", "status", "action", "secs", "story_id"}]  (last 60)}
status: ok | error | skipped | held. The file is only rewritten when something other than timestamps changed,
so a quiet scout tick causes no commit. This run's records also go to .activity/run_agents.json for the Telegram log.
CLI (used by the workflow's Publisher step): python breaking/agents.py <agent> <status> <action> [secs] [story_id]"""
import os, sys, json, pathlib, datetime as dt

ROOT = pathlib.Path(__file__).resolve().parent.parent
F = ROOT / "state" / "agents.json"
RUN = ROOT / ".activity" / "run_agents.json"
MYT = dt.timezone(dt.timedelta(hours=8))
NAMES = ["scout", "writer", "checker", "designer", "reviewer", "publisher"]
ICON = {"scout": "🔎 Scout", "writer": "✍️ Writer", "checker": "✅ Checker", "designer": "🎨 Designer", "reviewer": "👀 Reviewer", "publisher": "📣 Publisher"}

def _strip(d):
    """The board without timestamps/durations/run link, to decide whether anything really changed."""
    return json.dumps({"agents": {k: {x: v[x] for x in ("status", "action", "story_id")} for k, v in d.get("agents", {}).items()},
                       "history": [{x: h[x] for x in ("agent", "status", "action", "story_id")} for h in d.get("history", [])]},
                      sort_keys=True, ensure_ascii=False)

def run_url():
    e = os.environ.get
    return f"{e('GITHUB_SERVER_URL')}/{e('GITHUB_REPOSITORY')}/actions/runs/{e('GITHUB_RUN_ID')}" if e("GITHUB_RUN_ID") else ""

def reset_run():
    RUN.parent.mkdir(exist_ok=True); RUN.write_text("[]")

def record(agent, status, action, secs=None, story_id=None):
    now = dt.datetime.now(MYT).isoformat(timespec="seconds")
    secs = None if secs is None else round(float(secs), 1)
    action = " ".join(str(action).split())[:160]
    # this run's lines for the Telegram activity log
    RUN.parent.mkdir(exist_ok=True)
    run = json.loads(RUN.read_text()) if RUN.exists() else []
    run.append({"agent": agent, "status": status, "action": action, "secs": secs, "story_id": story_id})
    RUN.write_text(json.dumps(run, ensure_ascii=False))
    # public board
    old = json.loads(F.read_text("utf-8")) if F.exists() else {"agents": {}, "history": []}
    new = {"generated_myt": now, "run_url": run_url(), "agents": dict(old.get("agents", {})), "history": list(old.get("history", []))}
    new["agents"][agent] = {"status": status, "last_myt": now, "secs": secs, "action": action, "story_id": story_id}
    last = next((h for h in reversed(new["history"]) if h["agent"] == agent), None)
    if not last or (last["status"], last["action"], last["story_id"]) != (status, action, story_id):
        new["history"] = (new["history"] + [{"at": now, "agent": agent, "status": status, "action": action,
                                              "secs": secs, "story_id": story_id}])[-60:]
    if _strip(new) != _strip(old):
        F.parent.mkdir(exist_ok=True)
        F.write_text(json.dumps(new, ensure_ascii=False, indent=1), "utf-8")

def log_lines():
    """Per-agent lines of this run, for activity.py."""
    run = json.loads(RUN.read_text()) if RUN.exists() else []
    mark = {"ok": "", "error": " 🔴", "held": " 🟠", "skipped": " ⚪"}
    return [f"{ICON.get(r['agent'], r['agent'])}{mark.get(r['status'], '')}: {r['action']}"
            + (f" ({r['secs']:g}s)" if r.get("secs") else "") for r in run]

def publisher_from_env():
    """📣 Publisher summary after the notify / Instagram steps. env: STATUS STORY_ID LINK IG_OUTCOME AUTO_POST DRY SECS"""
    e = os.environ.get
    n = json.loads((ROOT / ".run" / "notified.json").read_text()) if (ROOT / ".run" / "notified.json").exists() else {}
    tg = "Telegram sent" if n.get("telegram") else "Telegram FAILED"
    if e("LINK"): ig, st = f"posted to Instagram {e('LINK')}", "ok"
    elif e("IG_OUTCOME") == "failure": ig, st = "Instagram post FAILED", "error"
    elif e("STATUS") != "ready": ig, st = f"not posted ({e('STATUS')})", "held" if e("STATUS") == "held" else "skipped"
    elif e("AUTO_POST") != "on": ig, st = "IG auto-post off", "ok"
    elif e("DRY") == "true": ig, st = "dry run, IG skipped", "ok"
    else: ig, st = "IG not posted", "error"
    if not n.get("telegram") and st == "ok": st = "error"
    record("publisher", st, f"{tg}; {ig}", e("SECS") or None, e("STORY_ID") or None)

if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--from-env"]: publisher_from_env(); sys.exit()
    record(a[0], a[1], a[2], float(a[3]) if len(a) > 3 and a[3] else None, a[4] if len(a) > 4 and a[4] else None)
