"""Telegram alert to Wilson: the slides as an album, with headline, status and caption.
env: TG_TOKEN (from @BotFather), TG_CHAT_ID (your id, from @userinfobot)
test: python breaking/tg.py "hello"            (text only)
      python breaking/tg.py --album <post_dir>  (send that post's slides)"""
import os, sys, json, uuid, pathlib, urllib.request, re

def _call(method, fields, files=()):
    token = os.environ["TG_TOKEN"]
    b = uuid.uuid4().hex
    body = b""
    for k, v in fields.items():
        body += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    for name, path in files:
        body += (f'--{b}\r\nContent-Disposition: form-data; name="{name}"; filename="{pathlib.Path(path).name}"\r\n'
                 f"Content-Type: image/jpeg\r\n\r\n").encode() + pathlib.Path(path).read_bytes() + b"\r\n"
    body += f"--{b}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    return json.loads(urllib.request.urlopen(req, timeout=60).read())

def _log(msg, text=""):
    """Preview runs set TG_LOG so the outcome of each send is committed next to the slides (no Actions-log access needed)."""
    f = os.environ.get("TG_LOG")
    if f:
        with open(f, "a", encoding="utf-8") as h: h.write(f"{msg} | {text[:60]!r}\n")

def telegram(text, slides=(), buttons=()):
    """Never raises: an alert failure must not fail the pipeline. Returns True when Telegram accepted it.
    buttons: [(label, url), ...] shown as tap-to-open links under the message (under a short note after an album)."""
    kb = {"reply_markup": json.dumps({"inline_keyboard": [[{"text": t, "url": u}] for t, u in buttons if u]})} if buttons else {}
    for k in ("TG_TOKEN", "TG_CHAT_ID"):  # tolerate spaces/newlines pasted into the secret
        if os.environ.get(k): os.environ[k] = os.environ[k].strip()
    if not (os.environ.get("TG_TOKEN") and os.environ.get("TG_CHAT_ID")):
        print("telegram: TG_TOKEN/TG_CHAT_ID not set, skipped")
        _log("SKIPPED: TG_TOKEN/TG_CHAT_ID not set", text)
        return False
    chat = os.environ["TG_CHAT_ID"]
    try:
        slides = [str(p) for p in slides][:10]
        if len(slides) == 1:  # sendMediaGroup needs 2+ items: a single poster goes as a plain photo
            r = _call("sendPhoto", {"chat_id": chat, "caption": text[:1024]}, [("photo", slides[0])])
            if kb and r.get("ok"):
                r = _call("sendMessage", {"chat_id": chat, "text": "👆 " + text.splitlines()[0][:100], **kb})
        elif slides:
            media = [{"type": "photo", "media": f"attach://s{i}"} for i in range(len(slides))]
            media[0]["caption"] = text[:1024]
            r = _call("sendMediaGroup", {"chat_id": chat, "media": json.dumps(media, ensure_ascii=False)},
                      [(f"s{i}", p) for i, p in enumerate(slides)])
            if len(text) > 1024 and r.get("ok"):
                r = _call("sendMessage", {"chat_id": chat, "text": text[1024:4096]})
            if kb and r.get("ok"):  # albums can't carry buttons: send them right under it
                r = _call("sendMessage", {"chat_id": chat, "text": "👆 " + text.splitlines()[0][:100], **kb})
        else:
            r = _call("sendMessage", {"chat_id": chat, "text": text[:4096], "disable_web_page_preview": "true", **kb})
    except Exception as ex:
        # never print the URL: it contains the token. Telegram's error body (e.g. "chat not found") is safe.
        detail = ""
        try: detail = json.loads(ex.read()).get("description", "")
        except Exception: pass
        print("telegram failed:", type(ex).__name__, getattr(ex, "code", ""), detail, file=sys.stderr)
        _log(f"FAILED {type(ex).__name__} {getattr(ex, 'code', '')} {detail}", text)
        return False
    msg = "sent" if r.get("ok") else "API said: " + str(r.get("description"))[:200]
    print("telegram:", msg)
    _log(msg, text)
    return bool(r.get("ok"))

if __name__ == "__main__":
    if sys.argv[1:2] == ["--album"]:
        d = pathlib.Path(sys.argv[2])
        cap = (d / "caption.txt").read_text("utf-8") if (d / "caption.txt").exists() else d.name
        ok = telegram("🧪 TEST\n" + cap, sorted(d.glob("slide*.jpg"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0)))
    else:
        ok = telegram(" ".join(sys.argv[1:]) or "AI 快讯 alert test ✅")
    sys.exit(0 if ok else 1)
