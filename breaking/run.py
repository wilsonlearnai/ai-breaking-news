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
    if not r.stdout.strip(): return emit(status="none")
    cl = json.loads(r.stdout)
    slug = re.sub(r"[^a-z0-9]+", "-", cl["headline"].lower())[:40].strip("-")
    pid = f"{now:%Y%m%d-%H%M}-{slug}"
    out = ROOT / "posts" / pid; out.mkdir(parents=True)
    (out / "cluster.json").write_text(json.dumps(cl, ensure_ascii=False, indent=1), "utf-8")
    # mark seen first, so a failing story never loops
    seen = json.loads((STATE / "seen.json").read_text()) if (STATE / "seen.json").exists() else []
    seen = (seen + [{"key": cl["key"], "headline": cl["headline"], "at": now.isoformat(timespec="minutes")}])[-300:]
    (STATE / "seen.json").write_text(json.dumps(seen, ensure_ascii=False, indent=1), "utf-8")
    status, why = "error", ""
    fonts = None  # CJK fonts for the renderer; install in parallel with the writer on CI runners
    if os.environ.get("CI") and "CJK" not in subprocess.run(["fc-list"], capture_output=True, text=True).stdout:
        fonts = subprocess.Popen("sudo apt-get -qq update && sudo apt-get -qq install -y fonts-noto-cjk >/dev/null", shell=True)
    if os.environ.get("CI") and not os.environ.get("ANTHROPIC_API_KEY") and not shutil.which("claude"):
        # subscription mode: writer calls the Claude Code CLI (CLAUDE_CODE_OAUTH_TOKEN); install only when a story is found
        subprocess.run("npm install -g --silent @anthropic-ai/claude-code@latest", shell=True)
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
