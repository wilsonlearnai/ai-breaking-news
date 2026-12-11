"""WhatsApp alert to Wilson's own number via CallMeBot (free, text only).
env: WA_PHONE (international format, e.g. +60123456789), WA_APIKEY (from the CallMeBot bot)
test: python breaking/wa.py "hello"   (prints the API's answer)"""
import os, sys, urllib.parse, urllib.request

def whatsapp(text):
    """Never raises: an alert failure must not fail the pipeline."""
    phone, key = os.environ.get("WA_PHONE"), os.environ.get("WA_APIKEY")
    if not (phone and key):
        print("whatsapp: WA_PHONE/WA_APIKEY not set, skipped")
        return False
    q = urllib.parse.urlencode({"phone": phone, "apikey": key, "text": text})
    try:
        r = urllib.request.urlopen("https://api.callmebot.com/whatsapp.php?" + q, timeout=30).read().decode("utf-8", "replace")
    except Exception as ex:
        print("whatsapp failed:", ex, file=sys.stderr)
        return False
    ok = "queued" in r.lower() or "sent" in r.lower()
    print("whatsapp:", "sent" if ok else "API said: " + " ".join(r.split())[:300])
    return ok

if __name__ == "__main__":
    sys.exit(0 if whatsapp(" ".join(sys.argv[1:]) or "AI 快讯 alert test ✅") else 1)
