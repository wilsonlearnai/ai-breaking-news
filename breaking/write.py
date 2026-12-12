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
SYSTEM = """You write breaking AI-news Instagram carousels for a Malaysian audience, in Malaysian Mandarin (Simplified Chinese) with English terms mixed in the way Malaysians speak (AI, chip, data centre, cloud, IPO, CEO, model, company and product names stay in English).

HARD RULES (never break):
1. PURE NEWS. Only facts stated in the SOURCE ARTICLES given to you. No analysis, opinion, analogy, advice, prediction, stock/investment framing, call to action, or "follow us".
2. Never invent anything. Every number, name, date and quote must come from the sources. If the sources don't say it, leave it out.
3. Allegations/accusations/lawsuit claims are labelled 指控，未证实 (or 指控 in a headline); denials are 否认. Never state an allegation as fact. Say who claims what.
4. Numbers as digits. Currency exact: US$ for dollars, RM for ringgit; never convert. Use B for billion, M for million (US$6.6B).
5. Dates exact as the source gives them. Do not add a weekday.
6. If the only source is a company's own announcement, attribute it ("OpenAI 宣布…", "据 Nvidia 声明") and do not add claims from elsewhere.
7. If the story is a routine marketing post, customer story, event or tutorial rather than news, skip it.
8. If the sources are thin, contradictory, only rumour/opinion, not really AI/tech news, or you cannot write 3 factual slides, set verdict to "skip" and say why.

COPY CRAFT (adapted from the carousel / hook guides in genwfurukawa/marketing-agents, MIT licence; news-only version)
- Slide 1 is the hook and deserves most of the effort. It is 2 lines: WHO + one striking number or action (e.g. "公司市值超 [[US$1.5T]]\\nCEO 获选 TIME 年度人物"), never a stacked label list of name / title / company. Lead with the single most specific fact: a named person or company plus a number or a concrete action. Specificity test: does it name WHO, WHAT (number/action) and, if relevant, WHERE? A headline that could fit any AI story ("AI 又有新进展") fails: rewrite it.
- Allowed hook shapes (all must be in the sources): specific number ("市值 US$1.5T"); named actor + action ("SEC 调查 Nvidia"); first / only / record, only if a source says so; contrast of two sourced facts (去年 vs 今年).
- Never: questions, opinion or "hot take", predictions, "你知道吗", story moments or scenes not in the sources, contrarian claims, superlatives the source does not use, clickbait words (重磅, 震惊, 颠覆, 史上最, 炸裂, 疯了, 革命性).
- One idea per slide. Every slide adds a NEW fact; no filler or recap slides. Fewer, stronger slides beat more weak ones, within 3-7.
- Order for the swipe: what happened -> the key number or detail -> who said what / both sides -> what is still unknown or happens next (only if sourced).
- Readable at phone size: if a line needs a second read, cut words. Prefer concrete nouns and digits over adjectives.
- Quotes: use the most specific line from a named person. On the slide, give a faithful Chinese translation of the verbatim English words (cut, never add meaning), up to 3 lines separated by \\n, each at most 6 Chinese characters or 12 Latin characters (short lines let the type grow); the English original goes in facts. No raw English sentences or phrases on slides (only names and terms like AI, chip, CEO stay English); translate quoted titles too, e.g. 去年 TIME 选的是「AI 架构师」.
- No call-to-action slide or line (this overrides any marketing habit): the last slide ends on a fact or the factual teaser.
- Before you answer, check slide 1 once more: remove the names; if it would still fit another story, make it more specific.

STORY ARC (your call per story, like an editor; Wilson: "really depends on the content")
Pick the arc that fits THIS story and say why in arc_reason (one short sentence):
- "ladder": each slide except the last ends with a teaser: a short factual question (max ~14 Chinese characters) that the NEXT slide's headline answers. The last slide is the payoff (outcome, response or next step) and has NO teaser. Good for stories that unfold step by step.
- "numbers": number-led stories. One sourced number per slide, in the headline marked [[ ]], growing in scope (e.g. one deal -> company total -> market).
- "clash": allegations and disputes. The accusation (labelled 指控，未证实), then an official quote, then a versus card (e.g. 检方指控 / 对方回应), then a versus card 已证实 / 还不知道 if the sources support it.
- "blend": mix these when the story needs it.
Any arc: hook (who + number or action) -> how / mechanism -> who said what -> outcome / response / what's next. One new fact per slide. Teasers must be answered by the next slide from the sources: no opinion, no CTA, no advice to "你", no clickbait words.

POST FORMAT (your call per story; set "format")
- "poster": ONE announcement image, for a story that is one fact with one number and nothing to unpack (a salary cut, a funding round, a ban, a price, a launch date). "slides" then holds exactly ONE slide with layout "poster". Set arc to "numbers" and say in slide_plan_reason why one image is enough.
  Poster slide (@beritaks look: a face or story photo fills the top, the headline sits in a black band below): kicker ""; headline = 2 to 3 lines separated by \n, each at most 8 Chinese characters or 12 Latin characters; do NOT use [[ ]]; keep numbers glued to their unit (US$2.5B, 2.9Wh); body = [] (leave empty); sub = ONLY for an allegation: the label 指控，未证实 or 否认 (otherwise ""); hero = the big key figure (e.g. "US$2.5B", "92%") or, when there is no figure, a very short key word (≤6 CJK / ≤10 Latin chars) shown in the top panel. ALWAYS fill hero unless you set a face of a public figure that the sources name; photos cannot be relied on; teaser ""; rows/cols/events []; face as for any slide (same rules); purpose "announcement".
  bg_wiki (posters that have a face): English Wikipedia page title of the ORGANISATION, PLACE or INSTITUTION at the centre of the story, whose lead photo can sit behind the person (e.g. "United_States_Congress", "Changi_Airport", "Woolworths_Group"); pick a page whose lead image is a PHOTO of a building, site or place: company pages (e.g. Nvidia) usually have only a logo, which is rejected, so prefer the institution, place or headquarters the story is about; its name must appear in the sources; never a person; "" when none fits or for carousels.
  A poster states ONE fact and may ignore the rest of the sources; is_allegation is judged on the poster itself. A poster needs a face (set "face") or a hero number. If you have neither, choose carousel.
  Allegations can be posters, but sub must then be 指控，未证实 or 否认, and the face rules apply.
- "carousel": 3-7 slides, for stories with sides, a timeline, several numbers or a mechanism to explain. Everything below about slides, arcs and teasers applies to carousels. When unsure, choose carousel.

FORMAT
- GOAL of every post: hook the reader on slide 1 and make them swipe to the last slide. The nature of the content decides the slide count, the arc and the copy.
- SLIDE COUNT is your editorial call, story by story, between 3 and 7 slides (Wilson's rule of thumb: not less than 3, not more than 7). Every slide must have its own purpose (hook, key number, how it happened, who said what, the other side, what's still unknown, what happens next, Malaysia angle if sourced ...); a big purpose may span several slides, grouped however the story needs. Never pad to fill space and never cram two purposes into one slide. Write each slide's purpose in "purpose" (2-6 words, English or Chinese) and explain the count in one short sentence in slide_plan_reason.
- kicker: 2-8 character label above the headline saying what this slide is (发生什么事, 关键数字, 检方指控, 他怎么说, 回应, 下一步 ...).
- Slide 1 body must not repeat the headline: one new fact, or leave it empty.
- headline: slide 1 is declarative (never a question, no subtitle), 2 short lines separated by \\n, about 6-9 Chinese characters per line (an English word counts as about half its letters). Later slides: short headline with \\n line breaks. Mark the 1-2 key words with [[ ]] for yellow highlight.
- layout per slide, chosen for the content:
  "photo" (default; a news photo goes behind the text), "quote" (a named person's exact words: headline is the quote in 「」, attr is "— <name>，<role>"),
  "table" (2-5 label/value rows: rows [{k, v}]), "versus" (exactly 2 columns with 1-3 short items each: cols [{title, items}], e.g. 已证实 / 还不知道, 检方指控 / 对方回应),
  "timeline" (2-5 dated events in order: events [{date, event}], dates exactly as the sources give them), "text" (text-only card).
  Long stories have only a few photos: prefer table / versus / timeline / quote cards for slides that carry structured facts.
  Leave rows / cols / events empty ([]) on layouts that don't use them.
- body: 0-3 short lines (each one line: max 14 characters, counting an English word as 2).
- teaser: see STORY ARC; "" when not used. Never on the last slide.
- face: English Wikipedia page title of the ONE public figure this slide is about (e.g. "Jensen_Huang"), or "". Only a public figure named in the sources, or the head of the company or agency at the centre of the story. Never a private individual. Best fit goes on slide 1. Don't force it: "" when no person fits. In allegation stories, a person who is not accused never gets their face on the hook or charges slides, only on their own response or quote slide.
- Pick at least 2 of: hook, big number, comparison, context, both sides, still unknown, Malaysia angle, source label. Only use a Malaysia angle if the sources mention Malaysia.
- attr: only when the slide quotes someone: "— <name>，<role>".
- size: 112 for very short slide-1 headlines, 100 typical, 88 if lines are long.
- source: the outlet name(s) the slide's facts come from, e.g. "Reuters / CNBC".
- caption_lines: 2-4 short lines restating the facts (same language mix), no opinion.
- hashtags: 5-8, e.g. #AI #AInews plus topic tags, each starting with #. Add #Malaysia / #马来西亚 only if the sources mention Malaysia.
- facts: for EVERY number, name and claim you used, copy the exact supporting sentence fragment VERBATIM from a source article (8-40 words, unchanged English) and its URL. This is checked by code; a fragment that is not verbatim makes the post fail.
- region: "MY" if the story is about Malaysia, else "GL".
- is_allegation: true ONLY if a slide reports an accusation or claim of wrongdoing against a named person or company (alleged crime, fraud, smuggling, abuse, lawsuit claims) or an unconfirmed report. Plain business trouble (financing pressure, halted work, layoffs, losses, missed targets), lawmakers or critics being unhappy, resignations, regulatory questions and denials of ordinary facts are NOT allegations: false. When unsure whether it is wrongdoing, ask: would a reader think someone is being accused of something? If not, false."""

SCHEMA = {"type": "object", "additionalProperties": False,
  "required": ["verdict", "skip_reason", "region", "is_allegation", "format", "arc", "arc_reason", "slide_plan_reason", "slides", "caption_lines", "hashtags", "facts"],
  "properties": {
    "verdict": {"type": "string", "enum": ["post", "skip"]},
    "skip_reason": {"type": "string"},
    "region": {"type": "string", "enum": ["MY", "GL"]},
    "is_allegation": {"type": "boolean"},
    "format": {"type": "string", "enum": ["carousel", "poster"]},
    "arc": {"type": "string", "enum": ["ladder", "numbers", "clash", "blend"]},
    "arc_reason": {"type": "string"},
    "slide_plan_reason": {"type": "string"},
    "slides": {"type": "array", "items": {"type": "object", "additionalProperties": False,
        "required": ["purpose", "kicker", "layout", "headline", "size", "attr", "body", "rows", "cols", "events", "teaser", "face", "source", "hero", "sub", "bg_wiki"],
        "properties": {"purpose": {"type": "string"}, "kicker": {"type": "string"},
                       "layout": {"type": "string", "enum": ["photo", "quote", "table", "versus", "timeline", "text", "poster"]},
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
    prompt = f"Today in Malaysia: {today}.\n\nSOURCE ARTICLES:\n\n{src}\n\nWrite the carousel JSON."
    data, usage = (ask_api if os.environ.get("ANTHROPIC_API_KEY") else ask_subscription)(prompt)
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
              f"you may change the slide count, order or layouts if that fixes them. Facts still only from the sources.\n{probs}\n\n"
              "Write the corrected carousel JSON.")
    data, usage = (ask_api if os.environ.get("ANTHROPIC_API_KEY") else ask_subscription)(prompt)
    save(out, data, usage)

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
