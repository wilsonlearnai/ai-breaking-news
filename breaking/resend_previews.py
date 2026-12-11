"""Resend finished previews to Telegram (labelled PREVIEW). usage: resend_previews.py run1 [run2 ...]; only stories whose result is ready."""
import sys, json, pathlib, re, os
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from tg import telegram
os.environ.setdefault("TG_LOG", "/tmp/tg_resend.log")
for run in [a for a in sys.argv[1:] if "=" not in a]:
    only = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("only=")), "")
    base = pathlib.Path("docs/previews") / run
    if not (base / "summary.json").exists(): print("no summary for", run); continue
    for s in json.loads((base / "summary.json").read_text("utf-8")):
        if s.get("result") != "ready" or (only and only not in s["dir"]): continue
        d = base / s["dir"]
        jpgs = sorted(d.glob("slide*.jpg"), key=lambda q: int(re.sub(r"\D", "", q.stem) or 0))
        rv = s.get("review") or {}
        txt = (f"🧪 PREVIEW - not posted\n{s['headline'][:120]}\n{s.get('format','')} · {s.get('slides','?')} slide(s) · arc {s.get('arc','')} · READY"
               + (f"\nReviewer: {rv['summary'][:200]}" if rv.get("summary") else ""))
        telegram(txt, jpgs)
