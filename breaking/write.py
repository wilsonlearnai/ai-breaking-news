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
MODEL = "claude-sonnet-5-5"

def force_note():
    return (f"\n\nFORMAT OVERRIDE: the editor asked for format \"{FORCE}\" on this story. Use it. A poster states ONE headline fact and nothing else: it is fine, and expected, to leave out everything else in the sources (background, allegations, other numbers). Choose the single most newsworthy fact that stands on its own, with a face or hero number. Set is_allegation false when the poster itself carries no accusation. Never skip just because there is no face or number: set hero to the story's key figure OR, if it has none, a very short key word or phrase (at most 6 Chinese characters or 10 Latin characters, e.g. 遭封杀, BANNED, 已上线) taken from the sources. Set verdict skip only if the story is not news or the sources do not support any single fact." if FORCE in ("poster", "carousel") else "")
MAX_ARTICLE_CHARS = 7000

BAD_IMG = re.compile(r"\.(svg|gif)(\?|$)|logo|icon|avatar|sprite|badge|placeholder|data:", re.I)

IMG_META = {}  # image URL (no query) -> alt text + figcaption, used by assemble.py to skip magazine covers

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
            alt = re.search(r'<img[^>]+alt=["\']([^"\']*)', fig)
            cap = re.search(r"(?is)<figcaption\b[^>]*>(.*?)</figcaption>", fig)
            IMG_META[best.split("?")[0]] = {"alt": html.unescape(alt.group(1)) if alt else "",
                                            "caption": " ".join(html.unescape(re.sub("<[^>]+>", " ", cap.group(1))).split())[:200] if cap else ""}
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

FORCE = os.environ.get("FORCE_FORMAT", "poster")  # Wilson, 11 Dec: single posters only, no carousels (set FORCE_FORMAT=carousel to bring them back)  # preview runs only: Wilson asked to see this story in a given format
SYSTEM = """You write ONE breaking AI-news Instagram POSTER for a Malaysian audience, in Malaysian Mandarin (Simplified Chinese) with English terms mixed in the way Malaysians speak (AI, chip, data centre, cloud, IPO, CEO, model, company and product names stay in English).
The account publishes SINGLE POSTERS ONLY (Wilson's decision, 11 Dec). Never write a carousel: "format" is always "poster" and "slides" holds exactly ONE slide with layout "poster".

HARD RULES (never break):
1. PURE NEWS. Only facts stated in the SOURCE ARTICLES given to you. No analysis, opinion, analogy, advice, prediction, stock/investment framing, call to action, or "follow us".
2. Never invent anything. Every number, name, date and quote must come from the sources. If the sources don't say it, leave it out.
3. Allegations/accusations/lawsuit claims are labelled 指控，未证实; denials are 否认. Never state an allegation as fact. Say who claims what.
4. Numbers as digits. Currency exact: US$ for dollars, RM for ringgit; never convert. Use B for billion, M for million (US$6.6B).
5. Dates exact as the source gives them. Do not add a weekday.
6. If the only source is a company's own announcement, attribute it ("OpenAI 宣布…", "据 Nvidia 声明") and do not add claims from elsewhere.
7. If the story is a routine marketing post, customer story, event or tutorial rather than news, skip it (verdict "skip" with the reason).
8. Skip if the sources are contradictory, only rumour/opinion, or not news. Do NOT skip just because the story is complex: a poster states ONE fact and may ignore everything else in the sources.

THE POSTER (one image: a photo fills the top, the headline sits in a black band below)
- Pick the single most newsworthy fact that stands on its own: WHO + one striking number or concrete action (e.g. "Altman 护照资料\n因边境漏洞曝光"). Leave out background, other numbers, both sides and timelines. A reader must grasp the news in two seconds.
- headline: 2 to 3 lines separated by \n, each at most 8 Chinese characters or 12 Latin characters. Declarative, never a question. Do NOT use [[ ]]. Keep numbers glued to their unit (US$2.5B, 2.9Wh). Specificity test: remove the names; if the headline would still fit another story, make it more specific.
- Allowed hook shapes (all must be in the sources): a specific number; a named actor + action; first / only / record only if a source says so; a contrast of two sourced facts.
- Never: questions, opinion or "hot take", predictions, "你知道吗", scenes not in the sources, superlatives the source does not use, clickbait words (重磅, 震惊, 颠覆, 史上最, 炸裂, 疯了, 革命性). No call-to-action. No raw English sentences (only names and terms like AI, chip, CEO stay English).
- kicker: "" ; body: [] (empty); teaser: ""; rows/cols/events: []; purpose: "announcement"; size 100.
- sub: ONLY for an allegation: the label 指控，未证实 or 否认 (otherwise "").
- hero: the big key figure (e.g. "US$2.5B", "1.7M", "92%") or, when there is none, a very short key word (at most 6 Chinese characters or 10 Latin characters, e.g. 遭封杀, BANNED) taken from the sources. Always fill it unless the poster has a face of a named public figure.
- face: English Wikipedia page title of the ONE public figure the poster is about (e.g. "Jensen_Huang"), or "". Use a face poster whenever a named public figure fits (a person named in the sources, or the head of the company or agency at the centre of the story). Never a private individual. Don't force it: "" when no person fits; then the pipeline looks for a real photo of the place, company or product. In allegation stories a person who is not accused never gets their face.
- bg_wiki (when you set a face): English Wikipedia page title of the ORGANISATION, PLACE or INSTITUTION at the centre of the story, whose lead photo can sit behind the person (e.g. "United_States_Congress", "Changi_Airport", "Woolworths_Group"). Pick a page whose lead image is a PHOTO of a building, site or place: company pages (e.g. Nvidia) usually have only a logo, which is rejected, so prefer the institution, headquarters or site. Without a face, still fill bg_wiki with the entity the photo should show (a place, company or product page), because it is used as the photo search term. "" only if nothing fits.
- source: the outlet name(s) the fact comes from, e.g. "Reuters / CNBC".
- caption_lines: 2-4 short lines restating the facts (same language mix), no opinion.
- hashtags: 5-8, e.g. #AI #AInews plus topic tags, each starting with #. Add #Malaysia / #马来西亚 only if the sources mention Malaysia.
- facts: for EVERY number, name and claim the poster and caption use, copy the exact supporting sentence fragment VERBATIM from a source article (8-40 words, unchanged English) and its URL. This is checked by code; a fragment that is not verbatim makes the post fail.
- region: "MY" if the story is about Malaysia, else "GL".
- is_allegation: true ONLY if the poster itself reports an accusation or claim of wrongdoing against a named person or company (alleged crime, fraud, smuggling, abuse, lawsuit claims) or an unconfirmed report. Plain business trouble (financing pressure, halted work, layoffs, losses), lawmakers or critics being unhappy, resignations, regulatory questions, security flaws that were fixed or confirmed by the company, and denials of ordinary facts are NOT allegations: false.
- arc: always "numbers"; arc_reason and slide_plan_reason: one short sentence on why this fact is the poster.
"""

SCHEMA = {"type": "object", "additionalProperties": False,
  "required": ["verdict", "skip_reason", "region", "is_allegation", "format", "arc", "arc_reason", "slide_plan_reason", "slides", "caption_lines", "hashtags", "facts"],
  "properties": {
    "verdict": {"type": "string", "enum": ["post", "skip"]},
    "skip_reason": {"type": "string"},
    "region": {"type": "string", "enum": ["MY", "GL"]},
    "is_allegation": {"type": "boolean"},
    "format": {"type": "string", "enum": ["poster"]},
    "arc": {"type": "string", "enum": ["ladder", "numbers", "clash", "blend"]},
    "arc_reason": {"type": "string"},
    "slide_plan_reason": {"type": "string"},
    "slides": {"type": "array", "items": {"type": "object", "additionalProperties": False,
        "required": ["purpose", "kicker", "layout", "headline", "size", "attr", "body", "rows", "cols", "events", "teaser", "face", "source", "hero", "sub", "bg_wiki"],
        "properties": {"purpose": {"type": "string"}, "kicker": {"type": "string"},
                       "layout": {"type": "string", "enum": ["poster"]},
                       "headline": {"type": "string"}, "size": {"type": "integer"}, "attr": {"type": "string"},
                       "body": {"type": "array", "items": {"type": "string"}},
                       "rows": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["k", "v"],
                                "properties": {"k": {"type": "string"}, "v": {"type": "string"}}}},
                       "cols": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["title", "items"],
                                "properties": {"title": {"type": "string"}, "items": {"type": "array", "items": {"type": "string"}}}}},
                       "events": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["date", "event"],
                                  "properties": {"date": {"type": "string"}, "event": {"type": "string"}}}},
                       "teaser": {"type": "string"}, "face": {"type": "string"}, "source": {"type": "string"},
                       "hero": {"type": "string"}, "sub": {"type": "string"}, "bg_wiki": {"type": "string"}}}},
    "caption_lines": {"type": "array", "items": {"type": "string"}},
    "hashtags": {"type": "array", "items": {"type": "string"}},
    "facts": {"type": "array", "items": {"type": "object", "additionalProperties": False,
        "required": ["claim", "verbatim", "url"],
        "properties": {"claim": {"type": "string"}, "verbatim": {"type": "string"}, "url": {"type": "string"}}}}}}

def main():
    cluster = json.loads(pathlib.Path(sys.argv[1]).read_text("utf-8"))
    out = pathlib.Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
    arts, ogs = [], []
    review = sys.argv[sys.argv.index("--review") + 1] if "--review" in sys.argv else ""
    if review:  # 👀 Reviewer sent it back: same sources, previous draft + the problems to fix
        return rewrite(out, json.loads(pathlib.Path(review).read_text("utf-8")))
    MIN_REL = 0.4  # only articles that clearly match the story's main headline give facts and photos
    for s in sorted(cluster["sources"], key=lambda s: (not s["readable"], -s.get("rel", 1))):
        if s.get("rel", 1) < MIN_REL and s["outlet"] not in ("Reuters", "Bloomberg", "NYT"):
            continue  # weak match: drop entirely
        if s["readable"] and s.get("rel", 1) >= MIN_REL and sum(1 for a in arts if not a["text"].startswith("(headline only)")) < 3:
            try:
                txt, imgs = read(s["url"])
                if len(txt) > 400:
                    arts.append({"outlet": s["outlet"], "url": s["url"], "title": s["title"], "text": txt})
                    ogs += [{"outlet": s["outlet"], "url": u, **IMG_META.get(u.split("?")[0], {})} for u in imgs if u.split("?")[0] not in {o["url"].split("?")[0] for o in ogs}]
                    continue
            except Exception as e:
                print("read failed", s["outlet"], e, file=sys.stderr)
        # headline-only corroboration (paywalled or unreadable): title + feed summary
        arts.append({"outlet": s["outlet"], "url": s["url"], "title": s["title"], "text": "(headline only) " + s["summary"]})
    if not any(not a["text"].startswith("(headline only)") for a in arts):
        raise SystemExit("no readable article text")
    src = src_text(arts)
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%d %b %Y").upper()
    prompt = f"Today in Malaysia: {today}.\n\nSOURCE ARTICLES:\n\n{src}\n\nWrite the poster JSON (one slide)."
    data, usage = ask(prompt)
    (out / "sources.json").write_text(json.dumps(arts, ensure_ascii=False, indent=1), "utf-8")
    (out / "og_images.json").write_text(json.dumps(ogs, indent=1), "utf-8")
    save(out, data, usage)

def src_text(arts):
    return "\n\n".join(f"=== SOURCE {n}: {a['outlet']} ===\nURL: {a['url']}\nTITLE: {a['title']}\n{a['text']}" for n, a in enumerate(arts, 1))

def rewrite(out, rv):
    """One rewrite after the Reviewer failed the slides: same saved sources, so no new facts can sneak in."""
    arts = json.loads((out / "sources.json").read_text("utf-8"))
    prev = json.loads((out / "draft.json").read_text("utf-8"))
    (out / "draft_v1.json").write_text(json.dumps(prev, ensure_ascii=False, indent=1), "utf-8")
    probs = "\n".join(f"- slide {i['slide']} [{i['kind']}] {i['detail']} -> {i['fix']}" for i in rv["issues"])
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%d %b %Y").upper()
    prompt = (f"Today in Malaysia: {today}.\n\nSOURCE ARTICLES:\n\n{src_text(arts)}\n\n"
              f"YOUR PREVIOUS DRAFT:\n{json.dumps(prev, ensure_ascii=False)}\n\n"
              f"A REVIEWER LOOKED AT THE RENDERED SLIDES AND FOUND THESE PROBLEMS. Fix every one; keep what works; "
              f"you may pick a different single fact or photo term if that fixes them (still exactly one poster slide). Facts still only from the sources.\n{probs}\n\n"
              "Write the corrected poster JSON: exactly ONE slide, format poster.")
    data, usage = ask(prompt)
    save(out, data, usage)

def ask(prompt):
    """One call to the Writer. Single posters only: a draft that is not exactly one poster slide gets ONE stern retry;
    anything still wrong is left for the Checker to hold (never a carousel)."""
    data, usage = (ask_api if os.environ.get("ANTHROPIC_API_KEY") else ask_subscription)(prompt)
    ok = lambda d: d.get("verdict") != "post" or (d.get("format") == "poster" and len(d.get("slides") or []) == 1)
    if not ok(data):
        print("writer returned a carousel; retrying as a single poster", file=sys.stderr)
        d2, u2 = (ask_api if os.environ.get("ANTHROPIC_API_KEY") else ask_subscription)(
            prompt + "\n\nYOUR LAST ANSWER WAS NOT A SINGLE POSTER. Answer again with format \"poster\" and exactly ONE slide: pick the single most newsworthy fact and drop the rest.")
        if ok(d2): data, usage = d2, u2
    return data, usage

def save(out, data, usage):
    (out / "draft.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({"verdict": data["verdict"], "skip_reason": data["skip_reason"], "slides": len(data["slides"]), "format": data.get("format", "carousel"), "slide_plan_reason": data.get("slide_plan_reason", ""), "arc": data.get("arc", ""), "arc_reason": data.get("arc_reason", ""),
                      **usage}, ensure_ascii=False))

def ask_api(prompt):
    """Claude API with an API key (pay per token)."""
    import anthropic
    resp = anthropic.Anthropic().beta.messages.create(
        model=MODEL, max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        system=SYSTEM + force_note(), messages=[{"role": "user", "content": prompt}])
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
            sp.write_text(SYSTEM + force_note(), "utf-8")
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
