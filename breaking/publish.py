"""Publish one rendered post to Instagram (@news_beyondai) via the official Graph API.
Images are served from this public repo (raw.githubusercontent.com) at the pushed commit.

usage: python breaking/publish.py <outdir> [--dry]
env:   IG_TOKEN (secret), IG_USER_ID (optional), GITHUB_REPOSITORY, PUBLISH_SHA
Writes <outdir>/posted.json; refuses to post twice or to any account but @news_beyondai.
"""
import json, os, sys, time, pathlib, urllib.request, urllib.parse, urllib.error, re

ACCOUNT = "news_beyondai"
VER = "v25.0"
TOKEN = os.environ["IG_TOKEN"].strip()
BASE = f"https://graph.instagram.com/{VER}" if TOKEN.startswith("IG") else f"https://graph.facebook.com/{VER}"
ROOT = pathlib.Path(__file__).resolve().parent.parent

def api(method, path, **p):
    p["access_token"] = TOKEN
    q = urllib.parse.urlencode(p)
    req = urllib.request.Request(f"{BASE}/{path}" + (f"?{q}" if method == "GET" else ""),
                                 data=None if method == "GET" else q.encode(), method=method)
    try: return json.loads(urllib.request.urlopen(req, timeout=60).read())
    except urllib.error.HTTPError as e: raise SystemExit(f"IG API error on {path}: {e.read().decode()[:400]}")

def account():
    uid = os.environ.get("IG_USER_ID", "").strip()
    if not uid:
        if BASE.startswith("https://graph.instagram"): uid = api("GET", "me", fields="user_id")["user_id"]
        else: uid = next(p["instagram_business_account"]["id"] for p in api("GET", "me/accounts", fields="instagram_business_account")["data"] if p.get("instagram_business_account"))
    name = api("GET", str(uid), fields="username")["username"]
    if name.lower() != ACCOUNT: raise SystemExit(f"token is for @{name}, not @{ACCOUNT}; not posting")
    return uid

def wait(cid):
    for _ in range(40):
        st = api("GET", cid, fields="status_code").get("status_code")
        if st == "FINISHED": return
        if st == "ERROR": raise SystemExit(f"IG could not process {cid}")
        time.sleep(3)
    raise SystemExit(f"{cid} not ready after 120s")

def main():
    out = pathlib.Path(sys.argv[1]).resolve(); dry = "--dry" in sys.argv
    log = out / "posted.json"
    if log.exists(): raise SystemExit("already posted")
    jpgs = sorted(out.glob("slide*.jpg"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0)); cap = (out / "caption.txt").read_text("utf-8").strip()
    if not 1 <= len(jpgs) <= 10: raise SystemExit(f"need 1-10 slides, found {len(jpgs)}")
    uid = account(); print(f"@{ACCOUNT} ok, {len(jpgs)} slides")
    if dry: print("dry run, stopping"); return
    collab = {"collaborators": json.dumps([c.strip().lstrip("@") for c in os.environ["IG_COLLABORATORS"].split(",") if c.strip()][:3])} if os.environ.get("IG_COLLABORATORS", "").strip() else {}  # e.g. wilson.learn.ai (max 3); the invitee must accept
    raw = f"https://raw.githubusercontent.com/{os.environ['GITHUB_REPOSITORY']}/{os.environ['PUBLISH_SHA']}"
    if len(jpgs) == 1:  # single-poster post: one image, no carousel
        car = api("POST", f"{uid}/media", image_url=f"{raw}/{jpgs[0].relative_to(ROOT).as_posix()}", caption=cap, **collab)["id"]; wait(car)
    else:
        kids = [api("POST", f"{uid}/media", image_url=f"{raw}/{j.relative_to(ROOT).as_posix()}", is_carousel_item="true")["id"] for j in jpgs]
        for k in kids: wait(k)
        car = api("POST", f"{uid}/media", media_type="CAROUSEL", children=",".join(kids), caption=cap, **collab)["id"]; wait(car)
    mid = api("POST", f"{uid}/media_publish", creation_id=car)["id"]
    link = api("GET", mid, fields="permalink").get("permalink")
    log.write_text(json.dumps({"media_id": mid, "permalink": link, "posted_at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}, indent=1))
    print("POSTED", link)

if __name__ == "__main__": main()
