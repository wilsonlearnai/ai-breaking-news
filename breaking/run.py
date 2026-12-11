"""One watcher tick: watch -> (if big new story) write -> verify -> assemble.
Writes the result for the workflow to $GITHUB_OUTPUT: post_dir, status (none|ready|held|skipped|error).
Rate limits are code: MAX_PER_DAY posts per Malaysia day, MIN_GAP_MIN minutes apart.
usage: python breaking/run.py [--force-top]   (--force-top: ignore seen/limits, for testing)
"""
import shutil, json, os, re, sys, pathlib, subprocess, datetime as dt

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE = ROOT / "state"; STATE.mkdir(exist_ok=True)
MAX_PER_DAY = int(os.environ.get("MAX_PER_DAY", "6"))
MIN_GAP_MIN = int(os.environ.get("MIN_GAP_MIN", "45"))
MYT = dt.timezone(dt.timedelta(hours=8))

def emit(**kv):
    print(json.dumps(kv, ensure_ascii=False))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            for k, v in kv.items(): f.write(f"{k}={v}\n")

def py(*a):
    return subprocess.run([sys.executable, *map(str, a)], capture_output=True, text=True)

def ensure_cli():
    # subscription mode: judge + writer call the Claude Code CLI (CLAUDE_CODE_OAUTH_TOKEN); install only when needed
    if os.environ.get("CI") and not os.environ.get("ANTHROPIC_API_KEY") and not shutil.which("claude"):
        subprocess.run("npm install -g --silent @anthropic-ai/claude-code@latest", shell=True)

def pick(cands, force=False):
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
    c = cands[0] if force else watch.choose(cands, judged)
    act = ROOT / ".activity"; act.mkdir(exist_ok=True)
    (act / "judge.json").write_text(json.dumps({"at": dt.datetime.now(dt.timezone.utc).isoformat(), "judged": judged,
        "picked": c["key"] if c else None,
        "cands": [{"key": x["key"], "headline": x["headline"], "lane": x["lane"], "outlets": x["outlets"],
                   "judge": x.get("judge"), "ok": judge.approve(x, x.get("judge")) if judged else None} for x in cands]},
        ensure_ascii=False), "utf-8")
    return c

def main():
    force = "--force-top" in sys.argv
    now = dt.datetime.now(MYT)
    log = json.loads((STATE / "log.json").read_text()) if (STATE / "log.json").exists() else []
    made = [e for e in log if e["status"] in ("ready", "posted")]
    if not force:
        if sum(1 for e in made if e["at"][:10] == now.date().isoformat()) >= MAX_PER_DAY: return emit(status="none", reason="daily cap")
        if made and (now - dt.datetime.fromisoformat(made[-1]["at"])).total_seconds() < MIN_GAP_MIN * 60: return emit(status="none", reason="gap")
    r = py(ROOT / "breaking/watch.py", *(["--ignore-seen"] if force else []))
    print(r.stderr, file=sys.stderr)
    cands = json.loads(r.stdout) if r.stdout.strip() else []
    if not cands: return emit(status="none")
    cl = pick(cands, force)
    if not cl: return emit(status="none", reason="judge: nothing breaking")
    slug = re.sub(r"[^a-z0-9]+", "-", cl["headline"].lower())[:40].strip("-")
    pid = f"{now:%Y%m%d-%H%M}-{slug}"
    out = ROOT / "posts" / pid; out.mkdir(parents=True)
    (out / "cluster.json").write_text(json.dumps(cl, ensure_ascii=False, indent=1), "utf-8")
    # mark seen first, so a failing story never loops
    seen = json.loads((STATE / "seen.json").read_text()) if (STATE / "seen.json").exists() else []
    seen = (seen + [{"key": cl["key"], "headline": cl["headline"], "at": now.isoformat(timespec="minutes")}])[-300:]
    (STATE / "seen.json").write_text(json.dumps(seen, ensure_ascii=False, indent=1), "utf-8")
    status, why = "error", ""
    ensure_cli()
    fonts = None  # CJK fonts for the renderer; install in parallel with the writer on CI runners
    if os.environ.get("CI") and "CJK" not in subprocess.run(["fc-list"], capture_output=True, text=True).stdout:
        fonts = subprocess.Popen("sudo apt-get -qq update && sudo apt-get -qq install -y fonts-noto-cjk >/dev/null", shell=True)
    w = py(ROOT / "breaking/write.py", out / "cluster.json", out); print(w.stdout, w.stderr, file=sys.stderr)
    if w.returncode: why = (w.stderr.strip().splitlines() or ["write failed"])[-1]
    elif json.loads(w.stdout.strip().splitlines()[-1])["verdict"] == "skip":
        status, why = "skipped", json.loads(w.stdout.strip().splitlines()[-1])["skip_reason"]
    else:
        v = py(ROOT / "breaking/verify.py", out, out / "cluster.json"); print(v.stdout, file=sys.stderr)
        if fonts: fonts.wait()
        a = py(ROOT / "breaking/assemble.py", out); print(a.stdout, a.stderr, file=sys.stderr)
        if a.returncode: why = (a.stderr.strip().splitlines() or ["render failed"])[-1]
        else: status, why = ("ready", "") if v.returncode == 0 else ("held", v.stdout.replace("\n", " "))
    log.append({"id": pid, "at": now.isoformat(timespec="minutes"), "status": status, "headline": cl["headline"], "why": why[:300]})
    (STATE / "log.json").write_text(json.dumps(log[-500:], ensure_ascii=False, indent=1), "utf-8")
    emit(status=status, post_dir=f"posts/{pid}", headline=cl["headline"].replace("\n", " "), why=why[:300].replace("\n", " "))

if __name__ == "__main__": main()
