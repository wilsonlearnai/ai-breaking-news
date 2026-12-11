"""Turn one story cluster (from watch.py) into a post: reads the open articles,
asks Claude for the Mandarin slides as strict JSON, and saves post.json + facts.
The model only writes; verify.py checks it with fixed rules afterwards.

usage: python breaking/write.py <cluster.json> <outdir>
needs: ANTHROPIC_API_KEY (API billing), or else the Claude Code CLI signed in with a
       Claude subscription (CLAUDE_CODE_OAUTH_TOKEN from `claude setup-token` on CI).
"""
import json, os, re, sys, time, html, shutil, subprocess, tempfile, pathlib, datetime as dt, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130 Safari/537.36"}
MODEL = "claude-opus-5-5"
MAX_ARTICLE_CHARS = 7000

BAD_IMG = re.compile(r"\.(svg|gif)(\?|$)|logo|icon|avatar|sprite|badge|placeholder|data:", re.I)

def images(page):
    """Photos in the article itself (largest srcset entry per <figure>/<picture>), then og:image.
    og:image goes last when it is a pre-cropped social card with a logo overlay (e.g. the Guardian's); such a card is used only if nothing else."""
    og = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', page) or \
         re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image', page)
    found = []
    for fig in re.findall(r"(?is)<(?:figure|picture)\b.*?</(?:figure|picture)>", page)[:8]:
        best, bw = "", 0
        for ss in re.findall(r'srcset=["\'](https?:[^"\']+|//[^"\']+)', fig, re.I):
            for part in html.unescape(ss).split(","):
                bits = part.split()
                w = int(bits[1][:-1]) if len(bits) == 2 and bits[1].endswith("w") and bits[1][:-1].isdigit() else 0
                if len(bits) == 1:  # no width tag (e.g. the Guardian): read width= x dpr= from the URL
                    mw, md = re.search(r"[?&]width=(\d+)", bits[0]), re.search(r"[?&]dpr=(\d+)", bits[0])
                    w = int(mw.group(1)) * (int(md.group(1)) if md else 1) if mw else 1
                if w > bw:
                    best, bw = bits[0], w
        if not best:
            m = re.search(r'<img[^>]+src=["\']([^"\']+)', fig)
            best = html.unescape(m.group(1)) if m else ""
        if best.startswith("//"): best = "https:" + best
        if best.startswith("http") and not BAD_IMG.search(best):
            found.append(best)
    ogu = html.unescape(og.group(1)) if og else ""
    card = ogu and re.search(r"overlay|fit=crop|social|share", ogu, re.I)
    out = ([] if card or not ogu else [ogu]) + found + ([ogu] if card and not found else [])  # logo card only as last resort
    seen, uniq = set(), []
    for u in out:
        k = u.split("?")[0]
        if k not in seen: seen.add(k); uniq.append(u)
    return uniq[:3]

def read(url):
    """Open article text (no paywall bypass: we only call outlets marked readable)."""
    page = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25).read().decode("utf-8", "replace")
    body = re.sub(r"(?is)<(script|style|nav|footer|header|aside|form|figure)\b.*?</\1>", " ", page)
    paras = re.findall(r"(?is)<(?:p|h2|h3|li|blockquote)\b[^>]*>(.*?)</(?:p|h2|h3|li|blockquote)>", body)
    txt = [" ".join(html.unescape(re.sub("<[^>]+>", " ", p)).split()) for p in paras]
    # keep real sentences only: drops "related stories" headline lists, captions and nav text
    txt = "\n".join(t for t in txt if len(t) > 40 and re.search(r"[.!?\"”’)]$", t))
    return txt[:MAX_ARTICLE_CHARS], images(page)

SYSTEM = """You write breaking AI-news Instagram carousels for a Malaysian audience, in Malaysian Mandarin (Simplified Chinese) with English terms mixed in the way Malaysians speak (AI, chip, data centre, cloud, IPO, CEO, model, company and product names stay in English).

HARD RULES (never break):
1. PURE NEWS. Only facts stated in the SOURCE ARTICLES given to you. No analysis, opinion, analogy, advice, prediction, stock/investment framing, call to action, or "follow us".
2. Never invent anything. Every number, name, date and quote must come from the sources. If the sources don't say it, leave it out.
3. Allegations/accusations/lawsuit claims are labelled 指控，未证实 (or 指控 in a headline); denials are 否认. Never state an allegation as fact. Say who claims what.
4. Numbers as digits. Currency exact: US$ for dollars, RM for ringgit; never convert. Use B for billion, M for million (US$6.6B).
5. Dates exact as the source gives them. Do not add a weekday.
6. If the only source is a company's own announcement, attribute it ("OpenAI 宣布…", "据 Nvidia 声明") and do not add claims from elsewhere.
7. If the story is a routine marketing post, customer story, event or tutorial rather than news, skip it.
8. If the sources are thin, contradictory, only rumour/opinion, not really AI/tech news, or you cannot write 2 factual slides, set verdict to "skip" and say why.

COPY CRAFT (adapted from the carousel / hook guides in genwfurukawa/marketing-agents, MIT licence; news-only version)
- Slide 1 is the hook and deserves most of the effort. Lead with the single most specific fact: a named person or company plus a number or a concrete action. Specificity test: does it name WHO, WHAT (number/action) and, if relevant, WHERE? A headline that could fit any AI story ("AI 又有新进展") fails: rewrite it.
- Allowed hook shapes (all must be in the sources): specific number ("市值 US$1.5T"); named actor + action ("SEC 调查 Nvidia"); first / only / record, only if a source says so; contrast of two sourced facts (去年 vs 今年).
- Never: questions, opinion or "hot take", predictions, "你知道吗", story moments or scenes not in the sources, contrarian claims, superlatives the source does not use, clickbait words (重磅, 震惊, 颠覆, 史上最, 炸裂, 疯了, 革命性).
- One idea per slide. Every slide adds a NEW fact; no filler or recap slides. Fewer, stronger slides beat more weak ones.
- Order for the swipe: what happened -> the key number or detail -> who said what / both sides -> what is still unknown or happens next (only if sourced).
- Readable at phone size: if a line needs a second read, cut words. Prefer concrete nouns and digits over adjectives.
- Quotes: use the most specific line from a named person, shortened only by cutting, never rephrased inside quote marks.
- No call-to-action slide or line (this overrides any marketing habit): the last slide ends on a fact or the factual teaser.
- Before you answer, check slide 1 once more: remove the names; if it would still fit another story, make it more specific.

FORMAT
- SLIDE COUNT is your editorial call, story by story, like a news editor deciding how much space a story deserves. Count the distinct, sourced facts a reader would want after the hook (new number, who said what, the other side, timeline, what is still unknown, Malaysia angle if sourced) and give each its own slide. A one-fact announcement may need 2 slides; a big multi-angle story can use up to 10. Never pad to fill space and never cram two ideas into one slide to keep it short. Explain your choice in one short sentence in slide_plan_reason.
- Slide 1: declarative headline (no question, no subtitle), 2-3 short lines separated by \\n, about 6-9 Chinese characters per line (an English word counts as about half its letters, so "Jensen Huang" is ~6). Mark the 1-2 key words with [[ ]] for yellow highlight.
- Later slides: short headline (\\n line breaks), 0-3 short body lines (each must fit one line: max 14 characters, counting an English word as 2), optional teaser (one short blue line pointing to what is still unknown or next, factual only).
- Pick at least 2 of: hook, big number, comparison, context, both sides, still unknown, Malaysia angle, source label. Only use a Malaysia angle if the sources mention Malaysia.
- attr: only when the slide quotes someone: "— <name>，<role>".
- size: 112 for very short slide-1 headlines, 100 typical, 88 if lines are long.
- source: the outlet name(s) the slide's facts come from, e.g. "Reuters / CNBC".
- caption_lines: 2-4 short lines restating the facts (same language mix), no opinion.
- hashtags: 5-8, e.g. #AI #AInews plus topic tags, each starting with #. Add #Malaysia / #马来西亚 only if the sources mention Malaysia.
- facts: for EVERY number, name and claim you used, copy the exact supporting sentence fragment VERBATIM from a source article (8-40 words, unchanged English) and its URL. This is checked by code; a fragment that is not verbatim makes the post fail.
- region: "MY" if the story is about Malaysia, else "GL".
- is_allegation: true if any slide reports an accusation, allegation, lawsuit claim or unconfirmed report."""

SCHEMA = {"type": "object", "additionalProperties": False,
  "required": ["verdict", "skip_reason", "region", "is_allegation", "slide_plan_reason", "slides", "caption_lines", "hashtags", "facts"],
  "properties": {
    "verdict": {"type": "string", "enum": ["post", "skip"]},
    "skip_reason": {"type": "string"},
    "region": {"type": "string", "enum": ["MY", "GL"]},
    "is_allegation": {"type": "boolean"},
    "slide_plan_reason": {"type": "string"},
    "slides": {"type": "array", "items": {"type": "object", "additionalProperties": False,
        "required": ["headline", "size", "attr", "body", "teaser", "source"],
        "properties": {"headline": {"type": "string"}, "size": {"type": "integer"}, "attr": {"type": "string"},
                       "body": {"type": "array", "items": {"type": "string"}}, "teaser": {"type": "string"}, "source": {"type": "string"}}}},
    "caption_lines": {"type": "array", "items": {"type": "string"}},
    "hashtags": {"type": "array", "items": {"type": "string"}},
    "facts": {"type": "array", "items": {"type": "object", "additionalProperties": False,
        "required": ["claim", "verbatim", "url"],
        "properties": {"claim": {"type": "string"}, "verbatim": {"type": "string"}, "url": {"type": "string"}}}}}}

def main():
    cluster = json.loads(pathlib.Path(sys.argv[1]).read_text("utf-8"))
    out = pathlib.Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
    arts, ogs = [], []
    MIN_REL = 0.4  # only articles that clearly match the story's main headline give facts and photos
    for s in sorted(cluster["sources"], key=lambda s: (not s["readable"], -s.get("rel", 1))):
        if s.get("rel", 1) < MIN_REL and s["outlet"] not in ("Reuters", "Bloomberg", "NYT"):
            continue  # weak match: drop entirely
        if s["readable"] and s.get("rel", 1) >= MIN_REL and sum(1 for a in arts if not a["text"].startswith("(headline only)")) < 3:
            try:
                txt, imgs = read(s["url"])
                if len(txt) > 400:
                    arts.append({"outlet": s["outlet"], "url": s["url"], "title": s["title"], "text": txt})
                    ogs += [{"outlet": s["outlet"], "url": u} for u in imgs if u.split("?")[0] not in {o["url"].split("?")[0] for o in ogs}]
                    continue
            except Exception as e:
                print("read failed", s["outlet"], e, file=sys.stderr)
        # headline-only corroboration (paywalled or unreadable): title + feed summary
        arts.append({"outlet": s["outlet"], "url": s["url"], "title": s["title"], "text": "(headline only) " + s["summary"]})
    if not any(not a["text"].startswith("(headline only)") for a in arts):
        raise SystemExit("no readable article text")
    src = "\n\n".join(f"=== SOURCE {n}: {a['outlet']} ===\nURL: {a['url']}\nTITLE: {a['title']}\n{a['text']}" for n, a in enumerate(arts, 1))
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%d %b %Y").upper()
    prompt = f"Today in Malaysia: {today}.\n\nSOURCE ARTICLES:\n\n{src}\n\nWrite the carousel JSON."
    data, usage = (ask_api if os.environ.get("ANTHROPIC_API_KEY") else ask_subscription)(prompt)
    (out / "sources.json").write_text(json.dumps(arts, ensure_ascii=False, indent=1), "utf-8")
    (out / "draft.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    (out / "og_images.json").write_text(json.dumps(ogs, indent=1), "utf-8")
    print(json.dumps({"verdict": data["verdict"], "skip_reason": data["skip_reason"], "slides": len(data["slides"]), "slide_plan_reason": data.get("slide_plan_reason", ""),
                      **usage}, ensure_ascii=False))

def ask_api(prompt):
    """Claude API with an API key (pay per token)."""
    import anthropic
    resp = anthropic.Anthropic().beta.messages.create(
        model=MODEL, max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        system=SYSTEM, messages=[{"role": "user", "content": prompt}])
    if resp.stop_reason == "refusal":
        raise SystemExit("model declined")
    data = json.loads(next(b.text for b in resp.content if b.type == "text"))
    return data, {"backend": "api", "in_tokens": resp.usage.input_tokens, "out_tokens": resp.usage.output_tokens}

def cli_error(r):
    """Short, readable reason from a failed `claude -p --output-format json` run."""
    try:
        o = json.loads(r.stdout)
        return f"{o.get('terminal_reason') or o.get('subtype') or 'error'}: {str(o.get('result') or '')[:300]}"
    except Exception:
        return (r.stderr or r.stdout or "no output")[-300:]

def ask_subscription(prompt):
    """Claude Code CLI in print mode: uses the signed-in Claude subscription
    (or CLAUDE_CODE_OAUTH_TOKEN). No tools, run in an empty folder, schema-checked JSON."""
    exe = shutil.which("claude") or shutil.which("claude.cmd") or shutil.which("claude.exe")
    if not exe:
        raise SystemExit("no ANTHROPIC_API_KEY and no claude CLI found")
    why = ""
    for attempt in range(3):  # temporary API errors (overload, rate limit) get 2 retries: 20s, then 60s later
        if attempt: time.sleep((20, 60)[attempt - 1])
        with tempfile.TemporaryDirectory() as tmp:
            sp = pathlib.Path(tmp) / "system.txt"
            sp.write_text(SYSTEM, "utf-8")
            try:
                r = subprocess.run([exe, "-p", "--output-format", "json", "--model", MODEL, "--max-turns", "3",
                                    "--tools", "", "--system-prompt-file", str(sp),
                                    "--json-schema", json.dumps(SCHEMA, ensure_ascii=False)],
                                   input=prompt, capture_output=True, text=True, encoding="utf-8", cwd=tmp, timeout=600)
            except subprocess.TimeoutExpired:
                why = "timed out after 10 min"; continue
        if not r.returncode: break
        why = cli_error(r)
        print(f"claude CLI attempt {attempt + 1} failed: {why}", file=sys.stderr)
    else:
        raise SystemExit(f"claude CLI failed (3 tries): {why}")
    out = json.loads(r.stdout)
    data = out.get("structured_output")
    if not isinstance(data, dict):
        raise SystemExit(f"claude CLI returned no structured output: {str(out.get('result'))[:400]}")
    u = out.get("usage") or {}
    return data, {"backend": "subscription", "in_tokens": u.get("input_tokens"), "out_tokens": u.get("output_tokens")}

if __name__ == "__main__": main()
