"""Open a GitHub issue for each new story so Wilson gets a phone/email alert with the slides.
Also sends a Telegram alert with the slides (TG_TOKEN + TG_CHAT_ID) and/or a WhatsApp text via CallMeBot (WA_PHONE + WA_APIKEY).
env: STATUS DIR HEADLINE WHY LINK SHA GITHUB_REPOSITORY GH_TOKEN [WA_PHONE WA_APIKEY]"""
import os, json, pathlib, subprocess, re
from wa import whatsapp
from tg import telegram

e = os.environ.get
st, d = e("STATUS"), e("DIR")
icon = {"ready": "🟢 Posted" if e("LINK") else "🟡 Ready to post", "held": "🟠 Held (failed fact check)",
        "skipped": "⚪ Skipped by writer", "error": "🔴 Error"}.get(st, st)
raw = f"https://raw.githubusercontent.com/{e('GITHUB_REPOSITORY')}/{e('SHA')}/{d}"
root = pathlib.Path(d) if d else None
lines = [f"**{icon}**", ""]
if e("LINK"): lines += [f"Instagram: {e('LINK')}", ""]
if e("WHY"): lines += [f"Reason: {e('WHY')}", ""]
if root and root.exists():
    for p in sorted(root.glob("slide*.jpg"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0)): lines.append(f"![{p.stem}]({raw}/{p.name})")
    if (root / "caption.txt").exists(): lines += ["", "**Caption**", "```", (root / "caption.txt").read_text("utf-8"), "```"]
    cl = json.loads((root / "cluster.json").read_text("utf-8"))
    lines += ["", "**Outlets**"] + [f"- {s['outlet']}: [{s['title']}]({s['url']})" for s in cl["sources"]]
    lines += ["", f"Files: https://github.com/{e('GITHUB_REPOSITORY')}/tree/main/{d}"]
title = f"{icon.split(' ',1)[1] if ' ' in icon else icon}: {e('HEADLINE','')[:90]}"
url = subprocess.run(["gh", "issue", "create", "--title", title, "--body", "\n".join(lines)],
                     check=True, capture_output=True, text=True).stdout.strip().splitlines()[-1]
print(url)

if st in ("ready", "held", "error"):
    wa = [f"*{icon}*", e("HEADLINE", "")[:150]]
    if e("LINK"): wa.append(f"IG: {e('LINK')}")
    if e("WHY") and st != "ready": wa.append(f"Reason: {e('WHY')[:200]}")
    wa.append(f"Slides + caption: {url}")
    whatsapp("\n".join(wa))
    cap = (root / "caption.txt").read_text("utf-8") if root and (root / "caption.txt").exists() else ""
    tg = "\n".join(wa) + ("\n\n" + cap if cap else "")
    repo = e("GITHUB_REPOSITORY", "")
    owner, _, name = repo.partition("/")
    buttons = [("👀 Preview carousel + caption", url)]
    if e("LINK"): buttons.append(("📱 Open on Instagram", e("LINK")))
    buttons += [("📊 Agents dashboard", f"https://{owner}.github.io/{name}/" if repo else ""),
                ("📂 Files", f"https://github.com/{repo}/tree/main/{d}" if repo and d else "")]
    ok = telegram(tg, sorted(root.glob("slide*.jpg"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0)) if root and root.exists() else [], buttons)
    pathlib.Path(".run").mkdir(exist_ok=True)
    pathlib.Path(".run/notified.json").write_text(json.dumps({"telegram": ok, "issue": url}))
