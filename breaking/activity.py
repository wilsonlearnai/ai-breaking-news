"""Telegram activity log: one short message per watcher check, code only (no AI).
Shows time, feeds ok/failed, NEW AI stories since the last check (score vs the bar), and the decision.
Quiet when nothing is new, but sends a heartbeat at least every HEARTBEAT_MIN minutes.
Uses TG_LOG_CHAT_ID if set (a separate chat), else TG_CHAT_ID. Switch off: repo variable ACTIVITY_LOG=off.
Memory between runs lives in .activity/ (kept by the Actions cache, never committed).
env: TG_TOKEN TG_CHAT_ID [TG_LOG_CHAT_ID] STATUS HEADLINE WHY"""
import os, sys, json, pathlib, datetime as dt
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from tg import telegram

ROOT = pathlib.Path(__file__).resolve().parent.parent
D = ROOT / ".activity"; D.mkdir(exist_ok=True)
MYT = dt.timezone(dt.timedelta(hours=8))
HEARTBEAT_MIN, SHOW = 60, 5
now = dt.datetime.now(dt.timezone.utc)

def plain_why(w):
    w = (w or "").lower()
    if "no real photo" in w or "render" in w or "photo" in w: return "no good real photo found"
    if "outlet" in w: return "only one outlet so far"
    if "not in sources" in w or "number" in w: return "a figure could not be verified"
    if "allegation" in w or "指控" in w: return "allegation needs 2 outlets"
    if "reviewer" in w: return "failed the final review"
    return "did not pass the checks"

def main():
    mem = json.loads((D / "mem.json").read_text()) if (D / "mem.json").exists() else {"urls": [], "last_sent": None}
    snap = json.loads((D / "now.json").read_text("utf-8")) if (D / "now.json").exists() else None
    if snap and (now - dt.datetime.fromisoformat(snap["at"])).total_seconds() > 900: snap = None  # stale file from cache
    jd = json.loads((D / "judge.json").read_text("utf-8")) if (D / "judge.json").exists() else None
    if jd and (now - dt.datetime.fromisoformat(jd["at"])).total_seconds() > 900: jd = None
    jk = set(mem.get("jk", []))
    jnew = [x for x in (jd or {}).get("cands", []) if x["key"] not in jk or x["key"] == jd.get("picked")]
    st = os.environ.get("STATUS") or "none"
    known = set(mem["urls"])
    new = [s for s in (snap or {}).get("stories", []) if not set(s["urls"]) <= known]
    first_run = not mem["urls"]
    decision = {"ready": "🟢 poster made (sent above)", "held": "🟠 poster held by fact check",
                "skipped": "⚪ writer skipped it", "error": "🔴 error",
                }.get(st, "no big new story" if snap else "check skipped (daily cap / gap)")
    since = (now - dt.datetime.fromisoformat(mem["last_sent"])).total_seconds() / 60 if mem["last_sent"] else 1e9
    # One short plain line per check (Wilson, 12 Dec: poster + caption + detection updates only; no feed counts, scores or agent logs)
    t = now.astimezone(MYT).strftime("%I:%M %p").lstrip("0")
    head = os.environ.get("HEADLINE", "")[:90]
    if st == "ready": line = f"🚨 {t}: Big news detected: {head} → poster made"
    elif st == "held": line = f"⚠️ {t}: Detected: {head} → held ({plain_why(os.environ.get('WHY', ''))})"
    elif st == "skipped": line = f"⚪ {t}: Detected: {head} → skipped by the writer"
    elif st == "error": line = f"🔴 {t}: Detected: {head} → error, will retry"
    else:
        n = len((snap or {}).get("stories", []))
        line = f"🔎 {t}: " + (f"{n} stories checked, nothing big and new" if snap else "check skipped (daily cap / gap)")
        if new and not first_run: line += f" ({len(new)} new, below the bar)"
    if st == "none":  # quiet check: only one "all quiet" line per hour
        if since < HEARTBEAT_MIN: line = None
        else: line = f"🔎 {t}: all quiet, {len((snap or {}).get('stories', []))} stories checked"
    chat = os.environ.get("TG_LOG_CHAT_ID") or os.environ.get("TG_CHAT_ID")
    if chat: os.environ["TG_CHAT_ID"] = chat
    if line and os.environ.get("ACTIVITY_LOG", "on") != "off" and telegram(line): mem["last_sent"] = now.isoformat()
    if snap:
        mem["urls"] = (mem["urls"] + [u for s in snap["stories"] for u in s["urls"] if u not in known])[-3000:]
    if jd: mem["jk"] = (mem.get("jk", []) + [x["key"] for x in jd["cands"] if x["key"] not in jk])[-500:]
    (D / "mem.json").write_text(json.dumps(mem))

if __name__ == "__main__": main()
