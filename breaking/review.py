"""👀 Reviewer: looks at the rendered slides like a reader would, after the Designer.
1. Code checks first (free, same answer every run): empty areas on each slide JPG, raw English sentences,
   text repeated across slides or slide-1 body repeating the headline. Fixable ✅ Checker problems (verify.json) join too,
   so one rewrite fixes both.
2. One Claude call (subscription CLI, Read tool on one contact sheet of all slides + the slide JSON)
   judges what code can't: cut/overflowing words, wrong or irrelevant face, magazine covers or logos used as photos,
   weak hook, slide without a clear purpose, story that doesn't build to a payoff.
Writes <post>/review.json {"pass", "issues": [{"slide", "kind", "severity", "detail", "fix"}], "by"}.
Code decides pass/fail: any "major" issue fails. Exit 0 = pass, 2 = fail, 1 = reviewer itself broke (caller fails open).
usage: python breaking/review.py <post_dir>"""
import json, os, re, sys, shutil, subprocess, tempfile, time, pathlib
from PIL import Image

MODEL = os.environ.get("REVIEW_MODEL", "claude-sonnet-5-5")
BLANK_MAJOR = 0.37      # longest run of empty rows, as a share of slide height (calibrated: good slides 0.04-0.24, Wilson's "empty top" slide 0.39)
ENGLISH_RUN = 7         # this many Latin words in a row = an untranslated English sentence

def blank_frac(p):
    im = Image.open(p).convert("L").resize((108, 135)); px = im.load(); w, h = im.size
    best = cur = 0
    for y in range(h):
        row = [px[x, y] for x in range(w)]; m = sum(row) / w
        if (sum((v - m) ** 2 for v in row) / w) ** .5 < 4: cur += 1; best = max(best, cur)
        else: cur = 0
    return best / h

def slide_lines(s):
    out = [s.get("headline", ""), s.get("attr", ""), s.get("teaser", "")] + list(s.get("body", []))
    out += [r["k"] + " " + r["v"] for r in s.get("rows", [])]
    out += [i for c in s.get("cols", []) for i in c["items"]]
    out += [e["event"] for e in s.get("events", [])]
    return [l for l in out if l.strip()]

def norm(t): return re.sub(r"[\s\[\]「」“”\"'，。、：:！!？?—\-·]", "", t).lower()

def code_checks(d, jpgs):
    issues = []
    for i, p in enumerate(jpgs, 1):
        f = blank_frac(p)
        if f >= BLANK_MAJOR:
            issues.append({"slide": i, "kind": "blank_area", "severity": "major",
                           "detail": f"{round(f * 100)}% of the slide height is one empty band",
                           "fix": "add a photo, card or more facts to fill it, or merge this slide with the next"})
    seen = {}
    for i, s in enumerate(d["slides"], 1):
        for l in slide_lines(s):
            plain = re.sub(r"\[\[|\]\]", "", l)
            if l.strip() != (s.get("attr") or "").strip() and len(re.findall(r"[A-Za-z][A-Za-z'’\-]*(?:\s+|$)", plain)) >= ENGLISH_RUN and \
               re.search(r"(?:[A-Za-z][A-Za-z'’\-]*[\s,]+){%d}" % (ENGLISH_RUN - 1), plain):
                issues.append({"slide": i, "kind": "raw_english", "severity": "major",
                               "detail": f"English sentence: {plain[:80]}", "fix": "translate it faithfully into Chinese"})
            k = norm(l)
            if len(k) >= 6 and k in seen and seen[k] != i:
                issues.append({"slide": i, "kind": "repeated_text", "severity": "major",
                               "detail": f"same line as slide {seen[k]}: {plain[:60]}", "fix": "replace it with a new fact"})
            seen.setdefault(k, i)
    s1 = d["slides"][0] if d["slides"] else {}
    h = norm(s1.get("headline", ""))
    for b in s1.get("body", []):
        nb = norm(b)
        bg = {nb[i:i + 2] for i in range(len(nb) - 1)}  # character pairs, not single characters: Chinese reuses common characters
        if len(nb) >= 6 and h and bg and sum(1 for g in bg if g in h) / len(bg) > 0.7:
            issues.append({"slide": 1, "kind": "repeated_text", "severity": "major",
                           "detail": f"body repeats the headline: {b[:60]}", "fix": "one new fact, or leave the body empty"})
    return issues

def contact_sheet(jpgs, dest):
    w, h = 540, 675; cols = min(4, len(jpgs)); rows = -(-len(jpgs) // cols)
    g = Image.new("RGB", (w * cols, h * rows), "white")
    for n, p in enumerate(jpgs):
        g.paste(Image.open(p).convert("RGB").resize((w, h)), ((n % cols) * w, (n // cols) * h))
    g.save(dest, quality=88)

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["issues", "summary"], "properties": {
    "summary": {"type": "string"},
    "issues": {"type": "array", "items": {"type": "object", "additionalProperties": False,
        "required": ["slide", "kind", "severity", "detail", "fix"], "properties": {
            "slide": {"type": "integer"},
            "kind": {"type": "string", "enum": ["blank_area", "text_cut", "raw_english", "repeated_text", "wrong_face",
                     "bad_photo", "wrong_mood", "weak_hook", "no_purpose", "no_payoff", "other"]},
            "severity": {"type": "string", "enum": ["major", "minor"]},
            "detail": {"type": "string"}, "fix": {"type": "string"}}}}}}

PROMPT = """You review ONE breaking AI-news Instagram POSTER (Malaysian Mandarin) before it goes out. The account posts single posters only.
Read the image file sheet.jpg in this folder: the poster. The poster JSON it was rendered from is below. Report only real problems a reader would notice:
- text_cut: a word or line cut off, overflowing its box, or overlapping other text; the headline must be fully readable
- blank_area: a large empty part of the poster that looks unfinished
- raw_english: an English sentence that should have been translated (names, product terms, short labels and common tech terms such as data centre, chip, cloud, server, app, AI, GPU or cyberattack are fine: Malaysian Mandarin keeps them in English; only flag a full English sentence or a run of 4+ plain English words)
- wrong_face: a face that is not the person named in the headline, or a face that has nothing to do with the story; also a person's face on a poster about something else
- bad_photo: a magazine cover, logo or wordmark (especially cut off or cropped), screenshot of text, watermark, stock-photo watermark, ghosted double image, or a photo unrelated to the story used as the picture. Always severity "major" when a word/logo is cut off or the photo does not fit the story.
- wrong_mood: the person's facial expression clearly clashes with the headline (smiling or laughing on an indictment, accusation, death, outage, loss or condemnation; scowling or shouting on a celebration or good news). Always severity "major". A neutral or serious face is fine on almost any story.
- weak_hook: the headline does not make a reader stop (no clear who + striking fact)
Do not report repeated_text, no_purpose or no_payoff: there is only one slide.
Do NOT judge facts, opinions or wording style (another agent checks facts), and do not ask for analysis or opinion.
severity "major" = must be fixed before posting (always: wrong_face, bad_photo, wrong_mood, text_cut, blank_area, raw_english); "minor" = small polish. Each fix is one short instruction to the writer/designer.
An empty issues list means the poster is good.

Automatic measurements already found (confirm or ignore, don't repeat them as new issues): {auto}

SLIDE JSON:
{slides}"""

def ask(post, d, auto):
    exe = shutil.which("claude") or shutil.which("claude.cmd") or shutil.which("claude.exe")
    if not exe: raise RuntimeError("no claude CLI")
    slim = [{k: v for k, v in s.items() if v not in ("", [], None) and k not in ("size",)} for s in d["slides"]]
    prompt = PROMPT.replace("{auto}", json.dumps(auto, ensure_ascii=False) if auto else "none") \
                   .replace("{slides}", json.dumps(slim, ensure_ascii=False, indent=0))
    why = ""
    for attempt in range(2):
        if attempt: time.sleep(20)
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(post / "sheet.jpg", pathlib.Path(tmp) / "sheet.jpg")
            try:
                r = subprocess.run([exe, "-p", "--output-format", "json", "--model", MODEL, "--max-turns", "4",
                                    "--tools", "Read", "--allowedTools", "Read",
                                    "--json-schema", json.dumps(SCHEMA)],
                                   input=prompt, capture_output=True, text=True, encoding="utf-8", cwd=tmp, timeout=300)
            except subprocess.TimeoutExpired:
                why = "timed out"; continue
        if not r.returncode:
            o = json.loads(r.stdout); data = o.get("structured_output")
            if isinstance(data, dict): return data
            why = str(o.get("result"))[:200]
        else:
            why = (r.stderr or r.stdout)[-200:]
    raise RuntimeError(f"review CLI failed: {why}")

def main():
    post = pathlib.Path(sys.argv[1])
    d = json.loads((post / "draft.json").read_text("utf-8"))
    if (post / "post.json").exists():  # judge what was rendered: the Designer may have changed layouts / dropped photos
        for s, r in zip(d["slides"], json.loads((post / "post.json").read_text("utf-8"))["slides"]):
            s["layout"] = r.get("layout", s.get("layout"))
            if not r.get("photo"): s.pop("face", None); s["photo"] = "none (text-only card)" if s["layout"] == "text" else "none"
    jpgs = sorted(post.glob("slide*.jpg"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0))
    if not jpgs: print("no slides to review"); sys.exit(1)
    auto = code_checks(d, jpgs)
    try:  # subject must clear the headline band (objects/places); a person's lower body may fade into it
        import cutout
        for i, r in enumerate(json.loads((post / "post.json").read_text("utf-8"))["slides"], 1):
            c = r.get("cutout")
            if c and pathlib.Path(c).exists() and cutout.overlaps_band(c, r.get("cutout_kind") or "person"):
                auto.append({"slide": i, "kind": "text_cut", "severity": "major", "detail": "the main subject runs into the black headline band", "fix": "use a photo where one whole subject fits above the headline band"})
    except Exception as e: print("band check skipped:", e, file=sys.stderr)
    # ✅ Checker problems the Writer can fix (wrong face, banned phrase, number not in sources...) go into the same
    # one rewrite; source problems (too few outlets) can't be fixed by rewriting, so they stay with the Checker.
    vf = post / "verify.json"
    for prob in (json.loads(vf.read_text("utf-8")).get("problems", []) if vf.exists() else []):
        if re.search(r"outlet|readable", prob): continue
        m = re.match(r"slide (\d+):", prob)
        auto.append({"slide": int(m.group(1)) if m else 0, "kind": "fact_check", "severity": "major",
                     "detail": "Checker: " + prob, "fix": "change the slide so this rule passes, using only the sources"})
    contact_sheet(jpgs, post / "sheet.jpg")
    by = "code+" + MODEL
    try:
        ai = ask(post, d, auto) if "--code-only" not in sys.argv else {"issues": [], "summary": "code checks only"}
    except Exception as e:
        ai = {"issues": [], "summary": f"AI review unavailable ({e}); code checks only"}; by = "code"
    keys = {(i["slide"], i["kind"]) for i in auto}
    issues = auto + [i for i in ai["issues"] if (i["slide"], i["kind"]) not in keys]
    ok = not any(i["severity"] == "major" for i in issues)
    # photos the reviewer rejected (cropped logo, watermark, wrong subject) are never used again when the Designer re-renders
    if (post / "post.json").exists():
        rendered = json.loads((post / "post.json").read_text("utf-8"))["slides"]
        bf = post / "bad_photos.json"
        bad = set(json.loads(bf.read_text()) if bf.exists() else [])
        for i in issues:
            if i["kind"] in ("bad_photo", "wrong_mood") and 1 <= i["slide"] <= len(rendered) and rendered[i["slide"] - 1].get("_src"):
                bad.add(rendered[i["slide"] - 1]["_src"])
        if bad: bf.write_text(json.dumps(sorted(bad)))
    (post / "review.json").write_text(json.dumps({"pass": ok, "summary": ai.get("summary", ""), "issues": issues, "by": by},
                                                 ensure_ascii=False, indent=1), "utf-8")
    major = [i for i in issues if i["severity"] == "major"]
    print(json.dumps({"pass": ok, "major": len(major), "minor": len(issues) - len(major),
                      "why": "; ".join(f"slide {i['slide']} {i['kind']}: {i['detail']}" for i in major)[:300]}, ensure_ascii=False))
    sys.exit(0 if ok else 2)

if __name__ == "__main__": main()
