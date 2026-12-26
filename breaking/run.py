"""One watcher tick: watch -> (if big new story) write -> verify -> assemble.
Writes the result for the workflow to $GITHUB_OUTPUT: post_dir, status (none|ready|held|skipped|error).
Rate limits are code: MAX_PER_DAY posts per Malaysia day, MIN_GAP_MIN minutes apart.
usage: python breaking/run.py [scout|writer|checker|designer|reviewer|finish] [--force-top]
       (no stage = all in a row; --force-top: ignore seen/limits, for testing)
"""
import shutil, json, os, re, sys, time, pathlib, subprocess, datetime as dt

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE = ROOT / "state"; STATE.mkdir(exist_ok=True)
MAX_PER_DAY = int(os.environ.get("MAX_PER_DAY", "10"))
MIN_PER_DAY = int(os.environ.get("MIN_PER_DAY", "2"))      # Wilson, 12 Dec: at least 2 posts every day
TOPUP_HOUR = int(os.environ.get("TOPUP_HOUR", "18"))   # from this MYT hour, if fewer than MIN_PER_DAY are made, relax the bar
GAP_BYPASS_SCORE = int(os.environ.get("GAP_BYPASS_SCORE", "30"))
MIN_GAP_MIN = int(os.environ.get("MIN_GAP_MIN", "45"))
MYT = dt.timezone(dt.timedelta(hours=8))

def emit(**kv):
    print(json.dumps(kv, ensure_ascii=False))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            for k, v in kv.items(): f.write(f"{k}={v}\n")

def py(*a):
    return subprocess.run([sys.executable, "-X", "faulthandler", *map(str, a)], capture_output=True, text=True)  # faulthandler: a native crash (exit -11) prints the Python stack

def ensure_cli():
    # subscription mode: judge + writer call the Claude Code CLI (CLAUDE_CODE_OAUTH_TOKEN); install only when needed
    if os.environ.get("CI") and not os.environ.get("ANTHROPIC_API_KEY") and not shutil.which("claude"):
        subprocess.run("npm install -g --silent @anthropic-ai/claude-code@latest", shell=True)

def pick(cands, force=False, topup=False):
    """AI judge (one cheap batched Haiku call, new stories only, verdicts cached in state/judge.json),
    then fixed rules choose. Judge error -> old code-only rules (fail open). Verdicts go to .activity/ for the log."""
    sys.path.insert(0, str(ROOT / "breaking"))
    import judge, watch
    jf = STATE / "judge.json"
    cache = json.loads(jf.read_text("utf-8")) if jf.exists() else {}
    before = json.dumps(cache, sort_keys=True)
    try:
        judge.judge(cands, cache, watch.similar_key, ensure_cli); judged = True
    except Exception as e:
        print(f"judge failed, using code-only rules: {e}", file=sys.stderr); judged = False
    if json.dumps(cache, sort_keys=True) != before:
        jf.write_text(json.dumps(dict(list(cache.items())[-300:]), ensure_ascii=False, indent=1), "utf-8")
    c = cands[0] if force else watch.choose(cands, judged, topup)
    act = ROOT / ".activity"; act.mkdir(exist_ok=True)
    (act / "judge.json").write_text(json.dumps({"at": dt.datetime.now(dt.timezone.utc).isoformat(), "judged": judged,
        "picked": c["key"] if c else None,
        "cands": [{"key": x["key"], "headline": x["headline"], "lane": x["lane"], "outlets": x["outlets"],
                   "judge": x.get("judge"), "ok": judge.approve(x, x.get("judge"), topup) if judged else None} for x in cands]},
        ensure_ascii=False), "utf-8")
    return c

CTX = ROOT / ".run" / "ctx.json"   # hand-over between the workflow's agent steps (not committed)

def ctx(**kv):
    CTX.parent.mkdir(exist_ok=True)
    d = json.loads(CTX.read_text("utf-8")) if CTX.exists() else {}
    d.update(kv); CTX.write_text(json.dumps(d, ensure_ascii=False), "utf-8")
    return d

def last_line(r, default):
    return (r.stderr.strip().splitlines() or r.stdout.strip().splitlines() or [default])[-1]

def skip_posted_today(cands, made, now):
    """Drop candidates whose story matches a poster already made today (same similarity rule as the seen-list). Returns (kept, dropped headlines)."""
    import watch
    day = now.date().isoformat()
    keys = []
    for e in made:
        if e["at"][:10] != day: continue
        t = watch.toks(e["headline"]); keys.append("-".join(sorted(sorted(t, key=len, reverse=True)[:5])))
    kept, dropped = [], []
    for c in cands:
        if any(watch.similar_key(c["key"], k) for k in keys): dropped.append(c["headline"])
        else: kept.append(c)
    return kept, dropped

def unsee_photo_holds(log, now, max_tries=2):
    """Top-up only: a story held today because no photo was found (or the photo search failed) was marked 'seen' and never looked at again.
    Un-mark it so the top-up can try again (the photo sources may work now), at most max_tries times. TOPUP_RETRY_PHOTO_HOLDS=off reverts."""
    sp = STATE / "seen.json"; rp = STATE / "retry.json"
    if not sp.exists(): return 0
    day = now.date().isoformat()
    heads = {e["headline"] for e in log if e["at"][:10] == day and e["status"] == "held" and re.search(r"no real photo|photo search FAILED|bad_photo", e.get("why", ""))}
    if not heads: return 0
    tries = json.loads(rp.read_text()) if rp.exists() else {}
    seen = json.loads(sp.read_text()); keep, n = [], 0
    for e in seen:
        if e["headline"] in heads and tries.get("photo:" + e["key"], 0) < max_tries:
            tries["photo:" + e["key"]] = tries.get("photo:" + e["key"], 0) + 1; n += 1
        else: keep.append(e)
    if n:
        sp.write_text(json.dumps(keep, ensure_ascii=False, indent=1), "utf-8")
        rp.write_text(json.dumps(dict(list(tries.items())[-80:]), indent=1), "utf-8")
    return n

def scout(force):
    """🔎 Scout: rate limits -> watch.py (feeds, clustering, scores) -> AI judge -> pick one story."""
    import agents
    t0 = time.time(); agents.reset_run(); CTX.unlink(missing_ok=True)
    now = dt.datetime.now(MYT)
    log = json.loads((STATE / "log.json").read_text()) if (STATE / "log.json").exists() else []
    made = [e for e in log if e["status"] in ("ready", "posted")]
    gap_wait = False
    made_today = sum(1 for e in made if e["at"][:10] == now.date().isoformat())
    topup = (not force) and now.hour >= TOPUP_HOUR and made_today < MIN_PER_DAY
    if not force:
        if sum(1 for e in made if e["at"][:10] == now.date().isoformat()) >= MAX_PER_DAY:
            agents.record("scout", "skipped", f"Daily cap reached ({MAX_PER_DAY} posters today)", time.time() - t0)
            return ctx(found=False, reason="daily cap")
        if made and (now - dt.datetime.fromisoformat(made[-1]["at"])).total_seconds() < MIN_GAP_MIN * 60:
            gap_wait = True  # decided after the feed check: a clearly bigger story skips the wait
    if topup and os.environ.get("TOPUP_RETRY_PHOTO_HOLDS", "on") != "off":
        n = unsee_photo_holds(log, now)
        if n: print(f"top-up: {n} story(ies) held earlier today for a photo problem get another chance", file=sys.stderr)
    r = py(ROOT / "breaking/watch.py", *(["--ignore-seen"] if force else []), *(["--topup"] if topup else []))
    print(r.stderr, file=sys.stderr)
    if r.returncode:
        agents.record("scout", "error", "Feed check failed: " + last_line(r, "watch.py error"), time.time() - t0)
        raise SystemExit(r.returncode)
    cands = json.loads(r.stdout) if r.stdout.strip() else []
    if topup and cands and os.environ.get("TOPUP_SKIP_POSTED", "on") != "off":  # top-up only: never pick another version of a story already posted today (set TOPUP_SKIP_POSTED=off to revert)
        cands, dropped = skip_posted_today(cands, made, now)
        if dropped: print("top-up: skipped (already posted today):", "; ".join(d[:60] for d in dropped), file=sys.stderr)
        if not cands:
            agents.record("scout", "ok", "Top-up: every candidate repeats a story already posted today", time.time() - t0)
            return ctx(found=False, reason="none")
    if gap_wait:  # inside the min-gap window only a really big story (score >= GAP_BYPASS_SCORE) goes through: breaking news must not wait
        cands = [c for c in cands if c.get("score", 0) >= GAP_BYPASS_SCORE]
        if not cands:
            agents.record("scout", "skipped", f"Waiting: last post under {MIN_GAP_MIN} min ago, nothing big enough to skip the wait", time.time() - t0)
            return ctx(found=False, reason="gap")
    snap = json.loads((ROOT / ".activity" / "now.json").read_text("utf-8")) if (ROOT / ".activity" / "now.json").exists() else {}
    feeds = f"{snap['feeds'] - len(snap['fails'])}/{snap['feeds']} feeds ok" if snap else "feeds checked"
    if not cands:
        agents.record("scout", "ok", f"{feeds} · no story above the bar", time.time() - t0)
        return ctx(found=False, reason="none")
    cl = pick(cands, force, topup)
    if not cl:
        why = []
        try:  # short reason per candidate from the judge's verdicts (for the status page)
            for x in json.loads((ROOT / ".activity" / "judge.json").read_text("utf-8"))["cands"][:4]:
                j = x.get("judge") or {}
                why.append(f"{x['headline'][:35]}: " + ("no verdict" if not j else f"{'breaking' if j.get('breaking') else 'not breaking'}, {j.get('type')}, fit {j.get('audience_fit')}, {x['outlets']} outlet(s)" + (", not tech" if j.get("tech_angle") is False else "")))
        except Exception: pass
        agents.record("scout", "ok", f"{feeds} · {len(cands)} candidate(s), AI judge: none approved" + (" (daily top-up mode)" if topup else "") + (" | " + " | ".join(why) if why else ""), time.time() - t0)
        return ctx(found=False, reason="judge: nothing breaking")
    slug = re.sub(r"[^a-z0-9]+", "-", cl["headline"].lower())[:40].strip("-")
    pid = f"{now:%Y%m%d-%H%M}-{slug}"
    out = ROOT / "posts" / pid; out.mkdir(parents=True)
    (out / "cluster.json").write_text(json.dumps(cl, ensure_ascii=False, indent=1), "utf-8")
    # mark seen first, so a failing story never loops
    seen = json.loads((STATE / "seen.json").read_text()) if (STATE / "seen.json").exists() else []
    seen = (seen + [{"key": cl["key"], "headline": cl["headline"], "at": now.isoformat(timespec="minutes")}])[-300:]
    (STATE / "seen.json").write_text(json.dumps(seen, ensure_ascii=False, indent=1), "utf-8")
    j = cl.get("judge")
    agents.record("scout", "ok", f"Picked: {cl['headline'][:90]} ({cl['outlets']} outlet(s)"
                  + (f", AI: {j['type']} {j['audience_fit']}/5)" if j else ")"), time.time() - t0, pid)
    if os.environ.get("CI") and "CJK" not in subprocess.run(["fc-list"], capture_output=True, text=True).stdout:
        # CJK fonts for the Designer; installs in the background while the Writer works (same runner)
        subprocess.Popen("sudo apt-get -qq update && sudo apt-get -qq install -y fonts-noto-cjk >/dev/null 2>&1; touch /tmp/fonts.done",
                         shell=True, start_new_session=True)
    return ctx(found=True, pid=pid, at=now.isoformat(timespec="minutes"), headline=cl["headline"], status="error", why="")

def retry_later(out):
    """API/CLI outage, not a story problem: un-mark the story as seen so a later check tries it again (max 2 more times)."""
    key = json.loads((out / "cluster.json").read_text("utf-8"))["key"]
    rp = STATE / "retry.json"
    tries = json.loads(rp.read_text()) if rp.exists() else {}
    tries[key] = tries.get(key, 0) + 1
    if tries[key] > 2:
        return " (gave up after 3 checks)"
    sp = STATE / "seen.json"
    seen = [e for e in json.loads(sp.read_text()) if e["key"] != key]
    sp.write_text(json.dumps(seen, ensure_ascii=False, indent=1), "utf-8")
    rp.write_text(json.dumps(dict(list(tries.items())[-50:]), indent=1), "utf-8")
    return " (will retry at the next check)"

def writer():
    """✍️ Writer: Claude Opus writes the slides + caption from the saved sources."""
    import agents
    c = ctx(); t0 = time.time(); out = ROOT / "posts" / c["pid"]
    ensure_cli()
    w = py(ROOT / "breaking/write.py", out / "cluster.json", out); print(w.stdout, w.stderr, file=sys.stderr)
    if w.returncode:
        why = last_line(w, "write failed")
        if "CLI failed" in why or "timed out" in why:
            why += retry_later(out)
        agents.record("writer", "error", why, time.time() - t0, c["pid"]); emit(ok="false")
        return ctx(stage_ok=False, status="error", why=why)
    res = json.loads(w.stdout.strip().splitlines()[-1])
    if res["verdict"] == "skip":
        agents.record("writer", "skipped", "Skipped: " + res["skip_reason"], time.time() - t0, c["pid"]); emit(ok="false")
        return ctx(stage_ok=False, status="skipped", why=res["skip_reason"])
    d = json.loads((out / "draft.json").read_text("utf-8")) if (out / "draft.json").exists() else {}
    n = len(d.get("slides", [])) or "the"
    fmt = "1 poster" if d.get("format") == "poster" else f"{n} slides"
    why_n = " · ".join(x for x in [res.get("arc", ""), (res.get("arc_reason") or "")[:100], (res.get("slide_plan_reason") or "")[:100]] if x)
    agents.record("writer", "ok", f"Wrote {fmt} + caption" + (f" ({why_n})" if why_n else ""), time.time() - t0, c["pid"]); emit(ok="true")
    return ctx(stage_ok=True)

def checker():
    """✅ Checker: fixed-rule fact check (quotes, numbers, allegation labels, banned words)."""
    import agents
    c = ctx(); t0 = time.time(); out = ROOT / "posts" / c["pid"]
    v = py(ROOT / "breaking/verify.py", out, out / "cluster.json"); print(v.stdout, file=sys.stderr)
    if v.returncode == 0:
        agents.record("checker", "ok", "All facts found in sources", time.time() - t0, c["pid"]); return ctx(verified=True)
    why = v.stdout.replace("\n", " ").strip()
    agents.record("checker", "held", "Held: " + why[:140], time.time() - t0, c["pid"])
    return ctx(verified=False, why=why)

def designer():
    """🎨 Designer: renders the slides (posts/<id>/slide*.jpg)."""
    import agents
    c = ctx(); t0 = time.time(); out = ROOT / "posts" / c["pid"]
    if os.environ.get("CI") and "CJK" not in subprocess.run(["fc-list"], capture_output=True, text=True).stdout:
        for _ in range(120):  # wait for the background font install started by the Scout
            if pathlib.Path("/tmp/fonts.done").exists(): break
            time.sleep(1)
    a = py(ROOT / "breaking/assemble.py", out); print(a.stdout, a.stderr, file=sys.stderr)
    if a.returncode < 0:  # crashed (e.g. segfault in the cut-out model): retry once without cut-outs
        os.environ["NO_CUTOUT"] = "1"; a = py(ROOT / "breaking/assemble.py", out); os.environ.pop("NO_CUTOUT", None); print(a.stdout, a.stderr, file=sys.stderr)
    if a.returncode == 3:  # no real photo found: the story is held, never posted as a number-only panel
        why = "no real photo found for the poster"
        se = [l for l in (a.stderr or "").splitlines() if l.startswith("SEARCH_ERROR:")]
        if se: why = "photo search FAILED (" + se[-1][13:160].strip() + "), not a missing photo"
        agents.record("designer", "held", why, time.time() - t0, c["pid"]); return ctx(status="held", why=why)
    if a.returncode:
        lines = [l for l in (a.stderr or a.stdout).strip().splitlines() if l.strip() and not re.search(r"Warning|warn|onnxruntime|device_discovery|^\s+(g|px|im) ?=", l)]
        crash = [l.strip() for l in lines if l.lstrip().startswith(("File ", "Fatal Python", "Current thread"))][-3:]  # faulthandler stack
        crumb = [l for l in lines if l.startswith(("imgsearch", "cutout"))][-1:]
        why = f"render failed (exit {a.returncode}): " + " | ".join(crumb + crash + lines[-1:])[:600]
        try: why += retry_later(out)  # a renderer crash is usually transient: try the story again at the next check (max 2 more)
        except Exception: pass
        agents.record("designer", "error", why, time.time() - t0, c["pid"]); return ctx(status="error", why=why)
    n = len(list(out.glob("slide*.jpg")))
    agents.record("designer", "ok", f"Rendered {n} slides", time.time() - t0, c["pid"])
    return ctx(status="ready" if c.get("verified") else "held")

def reviewer():
    """👀 Reviewer: looks at the rendered slides (code checks + one Claude call). On fail: the Writer rewrites once
    from the same sources with the reviewer's notes, then Checker, Designer and Reviewer run again. Still failing -> held."""
    import agents
    c = ctx(); out = ROOT / "posts" / c["pid"]
    if not list(out.glob("slide*.jpg")): return c
    for attempt in (1, 2):
        t0 = time.time()
        r = py(ROOT / "breaking/review.py", out); print(r.stdout, r.stderr, file=sys.stderr)
        res = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode in (0, 2) and r.stdout.strip() else None
        if res is None:  # the reviewer itself broke: don't block the story on it
            agents.record("reviewer", "error", "Review failed: " + last_line(r, "no output"), time.time() - t0, c["pid"]); return c
        if res["pass"]:
            agents.record("reviewer", "ok", ("Looks good" if attempt == 1 else "Fixed after 1 rewrite")
                          + (f" ({res['minor']} small notes)" if res["minor"] else ""), time.time() - t0, c["pid"])
            return c
        if attempt == 2: break
        agents.record("reviewer", "held", f"Sent back to Writer: {res['why'][:120]}", time.time() - t0, c["pid"])
        ensure_cli()
        w = py(ROOT / "breaking/write.py", out / "cluster.json", out, "--review", out / "review.json"); print(w.stdout, w.stderr, file=sys.stderr)
        if w.returncode: break
        agents.record("writer", "ok", "Rewrote after review", None, c["pid"])
        for j in out.glob("slide*.jpg"): j.unlink()
        checker(); c = designer()
        if c.get("status") == "error": return c
    why = "Reviewer: " + res["why"]
    agents.record("reviewer", "held", "Held: " + res["why"][:140], time.time() - t0, c["pid"])
    return ctx(status="held", why=(c.get("why", "") + " | " if c.get("status") == "held" and c.get("why") else "") + why)

def finish():
    """Log the result and hand the outputs to the later workflow steps (notify, IG, activity log)."""
    c = ctx()
    if not c.get("found"): return emit(status="none", reason=c.get("reason", ""))
    st, why = c.get("status", "error"), c.get("why", "")
    if st in ("ready", "posted") and why: why = "fixed by rewrite (first pass: " + why[:200] + ")"  # the ready post is the corrected one; keep the first-pass note clearly labelled
    log = json.loads((STATE / "log.json").read_text()) if (STATE / "log.json").exists() else []
    log.append({"id": c["pid"], "at": c["at"], "status": st, "headline": c["headline"], "why": why[:700]})
    (STATE / "log.json").write_text(json.dumps(log[-500:], ensure_ascii=False, indent=1), "utf-8")
    emit(status=st, post_dir=f"posts/{c['pid']}", story_id=c["pid"],
         headline=c["headline"].replace("\n", " "), why=why[:300].replace("\n", " "))

def main():
    """Workflow steps call one agent each: run.py scout|writer|checker|designer|finish.
    No argument (local test): all of them in a row."""
    sys.path.insert(0, str(ROOT / "breaking"))
    force = "--force-top" in sys.argv
    stage = next((a for a in sys.argv[1:] if not a.startswith("--")), "all")
    if stage == "scout":
        c = scout(force); emit(found=str(bool(c.get("found"))).lower())
    elif stage == "writer": writer()
    elif stage == "checker": checker()
    elif stage == "designer": designer()
    elif stage == "reviewer": reviewer()
    elif stage == "finish": finish()
    else:
        if scout(force).get("found") and writer().get("stage_ok"):
            checker(); designer(); reviewer()
        finish()

if __name__ == "__main__": main()
