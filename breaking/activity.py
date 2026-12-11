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
    decision = {"ready": "🟢 carousel made (sent above)", "held": "🟠 carousel held by fact check",
                "skipped": "⚪ writer skipped it", "error": "🔴 error",
                }.get(st, "no big new story" if snap else "check skipped (daily cap / gap)")
    since = (now - dt.datetime.fromisoformat(mem["last_sent"])).total_seconds() / 60 if mem["last_sent"] else 1e9
    if new or jnew or st != "none" or since >= HEARTBEAT_MIN:
        t = now.astimezone(MYT).strftime("%H:%M")
        lines = [f"🔎 {t} check · " + (f"{snap['feeds'] - len(snap['fails'])}/{snap['feeds']} feeds ok" if snap else "no fetch")]
        if snap and snap["fails"]: lines.append("Failed: " + ", ".join(snap["fails"]))
        if new and not first_run:
            lines.append(f"New AI stories ({len(new)}):")
            for s in sorted(new, key=lambda s: -s["score"])[:SHOW]:
                mark = "✅" if s["score"] >= s["bar"] and s["outlets"] >= 2 else "·"
                src = f"{s['outlets']} outlets" if s["outlets"] >= 2 else "1 outlet, needs 2"
                lines.append(f"{mark} score {s['score']:g}/{s['bar']} ({src}) {s['headline'][:90]}")
        elif first_run and snap:
            lines.append(f"Activity log started: tracking {len(snap['stories'])} current AI stories.")
        elif not jnew:
            lines.append("Nothing new since last check (heartbeat).")
        if jnew:
            lines.append("🤖 AI judge" + ("" if jd["judged"] else " unavailable, used code rules") + ":")
            for x in jnew[:SHOW]:
                j = x.get("judge")
                if j: lines.append(f"{'✅' if x['ok'] else '✖️'} {j['type']} · fit {j['audience_fit']}/5 · {x['outlets']} outlet(s) · {x['headline'][:80]} ({j['reason'][:80]})")
                else: lines.append(f"· {x['headline'][:80]} (no verdict)")
        try:
            from agents import log_lines
            if st != "none": lines += log_lines()
        except Exception as ex: print("agent lines skipped:", ex)
        lines.append("Decision: " + decision + (f" — {os.environ.get('HEADLINE','')[:80]}" if st != "none" else ""))
        chat = os.environ.get("TG_LOG_CHAT_ID") or os.environ.get("TG_CHAT_ID")
        if chat: os.environ["TG_CHAT_ID"] = chat
        if telegram("\n".join(lines)): mem["last_sent"] = now.isoformat()
    if snap:
        mem["urls"] = (mem["urls"] + [u for s in snap["stories"] for u in s["urls"] if u not in known])[-3000:]
    if jd: mem["jk"] = (mem.get("jk", []) + [x["key"] for x in jd["cands"] if x["key"] not in jk])[-500:]
    (D / "mem.json").write_text(json.dumps(mem))

if __name__ == "__main__": main()
