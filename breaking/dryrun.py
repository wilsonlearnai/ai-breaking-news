"""Dry run of the whole storytelling chain on chosen stories, nothing posted or committed:
feeds -> pick stories by pattern -> ✍️ Writer -> ✅ Checker -> 🎨 Designer -> 👀 Reviewer (1 rewrite) -> summary.
usage: python breaking/dryrun.py <out_dir> [--hours 72] [--top N] [--skip dirA,dirB] "regex1" "regex2" ...
--skip: folders of earlier dry runs; stories whose slug folder exists there are not run again.
Each regex picks the best-scored story whose headline or source titles match it (case-insensitive).
--top N also adds the N best multi-outlet stories not picked yet. Writes <out_dir>/<slug>/ and <out_dir>/summary.json."""
import json, re, sys, time, subprocess, pathlib, datetime as dt

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "breaking"))
import watch, os
from tg import telegram

def tg_preview(s, out):
    """PREVIEW album to Telegram, labelled so it can't be mistaken for a live alert. Never raises."""
    if os.environ.get("PREVIEW_TG") != "1": return
    rv = s.get("review") or {}
    verdict = {"ready": "READY", "held": "HELD"}.get(s.get("result"), (s.get("result") or "?").upper())
    why = "; ".join((str(i.get("kind",""))+": "+str(i.get("detail",""))[:70]) for i in (rv.get("issues") or [])[:2]) or str(s.get("checker", ""))[:120]
    txt = (f"🧪 PREVIEW - not posted\n{s['headline'][:120]}\n"
           f"{s.get('format','')} · {s.get('slides','?')} slide(s) · arc {s.get('arc','')} · {verdict}" + (f"\nReviewer: {rv.get('summary','')[:200]}" if rv.get("summary") else "") +
           (f"\n{why}" if verdict != "READY" and why else ""))
    ss = s.get("stage_secs") or {}
    if ss:
        tot = round((s.get("detect_secs") or 0) + sum(ss.values()), 1)
        txt += f"\n⏱ detect {s.get('detect_secs')}s · write {ss.get('write')}s · check {ss.get('verify')}s · design {ss.get('assemble')}s · review {ss.get('review')}s · TOTAL {tot}s"
    jpgs = sorted(out.glob("slide*.jpg"), key=lambda q: int(re.sub(r"\D", "", q.stem) or 0))
    telegram(txt, jpgs)
    cap = out / "caption.txt"
    if jpgs and cap.exists(): telegram("📝 Caption for the poster above:\n\n" + cap.read_text("utf-8")[:3800])

import threading
DETECT = {}
_TL = threading.local()  # stage seconds per story (each story runs in its own thread)  # per-story stage seconds (summed over rewrites), filled by py()
def py(*a):
    t0 = time.time()
    try: return _py(*a)
    finally:
        T = _TL.__dict__.setdefault('t', {}); k = pathlib.Path(str(a[0])).stem; T[k] = round(T.get(k, 0) + time.time() - t0, 1)

def _py(*a):
    r = subprocess.run([sys.executable, "-X", "faulthandler", *map(str, a)], capture_output=True, text=True, encoding="utf-8")
    return r

def last(r): return json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}

def one(cl, out, reuse=False):
    _TL.t = {}
    out.mkdir(parents=True, exist_ok=True)
    (out / "cluster.json").write_text(json.dumps(cl, ensure_ascii=False, indent=1), "utf-8")
    res = {"headline": cl["headline"], "outlets": [s["outlet"] for s in cl["sources"]], "dir": out.name}
    try:  # why would / wouldn't the live watcher have taken this story? (same gate as watch.candidates)
        sk = [k["key"] for k in json.loads((ROOT / "state" / "seen.json").read_text("utf-8"))]
        c2 = dict(cl); live = watch.candidates([c2], sk)
        res["gate"] = {"score": cl.get("score"), "bar": watch.MIN_SCORE_MY if cl.get("my") else watch.MIN_SCORE, "outlets": cl.get("outlets"), "tech": cl.get("tech"),
                       "age_h": cl.get("age_h"), "readable": [s["outlet"] for s in cl["sources"] if s.get("readable")], "unreadable": [s["outlet"] for s in cl["sources"] if not s.get("readable")],
                       "seen_similar": [k for k in sk if watch.similar_key(cl["key"], k)], "live_candidate": bool(live), "lane": live[0]["lane"] if live else None}
    except Exception as e: res["gate"] = {"error": str(e)[:150]}
    w = py(ROOT / "breaking/write.py", out / "cluster.json", out, *(["--reuse-sources"] if reuse else []))
    if w.returncode: return {**res, "result": "writer error", "why": (w.stderr or w.stdout).strip()[-300:]}
    wr = last(w)
    if wr.get("verdict") == "skip": return {**res, "result": "skipped", "why": wr.get("skip_reason")}
    rewrites = 0
    while True:
        v = py(ROOT / "breaking/verify.py", out, out / "cluster.json")
        for j in out.glob("slide*.jpg"): j.unlink()
        a = py(ROOT / "breaking/assemble.py", out)
        if a.returncode < 0:  # the renderer crashed (e.g. segfault in the cut-out model): retry once without cut-outs
            os.environ["NO_CUTOUT"] = "1"
            try: a = py(ROOT / "breaking/assemble.py", out)
            finally: os.environ.pop("NO_CUTOUT", None)
        if a.returncode == 3: return {**res, "result": "held", "checker": "no real photo found for the poster", "review": {}, "slides": 1, "format": "poster", "arc": "", "rewrites": rewrites}
        if a.returncode: return {**res, "result": "render error", "why": f"exit {a.returncode}: " + ("\n".join(l for l in (a.stderr or a.stdout).strip().splitlines() if not re.search(r"Warning|warn|getdata|onnxruntime|device_discovery", l)) or (a.stderr or a.stdout).strip())[-900:]}
        r = py(ROOT / "breaking/review.py", out)
        rv = last(r) if r.returncode in (0, 2) else {"pass": None, "why": (r.stderr or "")[-200:]}
        if rv.get("pass") is not False or rewrites: break
        w = py(ROOT / "breaking/write.py", out / "cluster.json", out, "--review", out / "review.json")
        if w.returncode: break
        wr = last(w); rewrites += 1
    d = json.loads((out / "draft.json").read_text("utf-8"))
    return {**res, "result": "ready" if v.returncode == 0 and rv.get("pass") is not False else "held",
            "checker": "OK" if v.returncode == 0 else v.stdout.strip()[:300],
            "review": rv, "rewrites": rewrites, "slides": len(d["slides"]), "format": d.get("format", "carousel"), "arc": d.get("arc", ""),
            "arc_reason": d.get("arc_reason", ""), "slide_plan_reason": d.get("slide_plan_reason", ""),
            "stage_secs": dict(_TL.__dict__.get("t", {})), "detect_secs": DETECT.get("s"),
            "purposes": [s.get("purpose", "") for s in d["slides"]]}

def main():
    a = sys.argv[1:]
    outdir = pathlib.Path(a.pop(0))
    hours = float(a[a.index("--hours") + 1]) if "--hours" in a else 72
    top = int(a[a.index("--top") + 1]) if "--top" in a else 0
    if "--format" in a: os.environ["FORCE_FORMAT"] = a[a.index("--format") + 1]
    skip = a[a.index("--skip") + 1].split(",") if "--skip" in a else []
    pats = [x for i, x in enumerate(a) if not x.startswith("--") and (i == 0 or a[i - 1] not in ("--hours", "--top", "--skip", "--format"))]
    slug_of = lambda c: re.sub(r"[^a-z0-9]+", "-", c["headline"].lower())[:40].strip("-")
    done = {q.name for d in skip for q in pathlib.Path(d).glob("*") if q.is_dir()}
    T0 = time.time()
    now = dt.datetime.now(dt.timezone.utc)
    fp = a[a.index("--from-posts") + 1].split(",") if "--from-posts" in a else []
    if fp:  # remake old posts from their saved sources (nothing fetched, nothing posted)
        a = [x for i, x in enumerate(a) if x != "--from-posts" and (i == 0 or a[i - 1] != "--from-posts")]
        import shutil
        from concurrent.futures import ThreadPoolExecutor as TPE
        def rm(d):
            src = ROOT / "posts" / d; out = outdir / d[:44]; out.mkdir(parents=True, exist_ok=True)
            for f in ("sources.json", "og_images.json", "cluster.json"): shutil.copy(src / f, out / f)
            cl = json.loads((out / "cluster.json").read_text("utf-8")); res = one(cl, out, reuse=True); res["dir"] = out.name; res["remake_of"] = d
            tg_preview(res, out); return res
        summary = []
        with TPE(int(os.environ.get("DRY_WORKERS", "4"))) as ex:
            for r in ex.map(rm, fp):
                summary.append(r); (outdir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), "utf-8")
        return
    items = [i for i in watch.fetch_all() if (now - dt.datetime.fromisoformat(i["date"])).total_seconds() < hours * 3600]
    cl = [watch.score(c, now) for c in watch.cluster(items)]
    cl = [c for c in cl if c["tech"] >= 3 and any(s["readable"] for s in c["sources"])]
    for c in cl:  # same single-trusted-outlet rule as the live Scout
        if c["outlets"] < watch.MIN_OUTLETS and any(watch.FEEDS.get(x["outlet"], (0, 1))[1] >= 2 for x in c["sources"]): c["fast_lane"] = True
    cl.sort(key=lambda c: -c["score"])
    cl = [c for c in cl if slug_of(c) not in done]
    picked = []
    for p in pats:
        m = next((c for c in cl if c not in picked and re.search(p, c["headline"] + " " + " ".join(s["title"] for s in c["sources"]), re.I)), None)
        print(f"{p!r}: {m['headline'][:90] if m else 'NOT FOUND'}", file=sys.stderr)
        if m: picked.append(m)
    picked += [c for c in cl if c not in picked and c["outlets"] >= 2][:top]
    DETECT["s"] = round(time.time() - T0, 1)
    from concurrent.futures import ThreadPoolExecutor
    workers = int(os.environ.get("DRY_WORKERS", "3"))  # stories are independent: write/check/render/review them side by side

    def run_one(c):
        slug = re.sub(r"[^a-z0-9]+", "-", c["headline"].lower())[:40].strip("-")
        print("writing:", c["headline"][:90], file=sys.stderr)
        try:
            r = one(c, outdir / slug)
        except Exception as e:
            r = {"headline": c["headline"], "dir": slug, "result": "error", "why": str(e)[:300]}
        print(json.dumps(r, ensure_ascii=False)[:600], file=sys.stderr)
        tg_preview(r, outdir / slug)
        return r
    summary = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for r in ex.map(run_one, picked):  # results come back in order, as each finishes
            summary.append(r)
            (outdir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps([{k: s.get(k) for k in ("dir", "result", "slides", "arc", "rewrites")} for s in summary], ensure_ascii=False))

if __name__ == "__main__": main()
