"""Newsworthiness judge: one cheap batched model call per check, only for NEW candidate stories
that already passed the code filter. The model returns small JSON per story; fixed rules in
`approve()` make the decision. If the judge fails, callers fall back to the code-only rules.
Model: Claude Haiku via the subscription CLI (or API key if ANTHROPIC_API_KEY is set)."""
import os, json, shutil, subprocess, tempfile, pathlib

MODEL = "claude-sonnet-5-5"
TYPES = ["launch", "deal", "policy", "legal", "funding", "research", "people", "security", "analysis", "market", "pr"]
BAD_TYPES = {"analysis", "pr"}   # "market" (pure-fact share-price news) is allowed when it is big: see approve()

SYSTEM = """You screen AI/tech news for an Instagram account that posts BREAKING AI news to a Malaysian audience (Mandarin-speaking, follows AI, tech, chips, data centres, big tech companies).
For each candidate story (headline + short summaries) decide:
- breaking: true only if it reports a concrete NEW event in the last day that is BIG NEWS people care about: it affects many people, money, jobs, safety, privacy or everyday tech (a major launch, deal, ruling, investigation, filing, funding round, resignation, ban, outage, cyber attack or data breach, big layoffs or hiring, a big company's earnings or share-price move, a regulation or lawsuit, a major research result). false for opinion, explainers, features, profiles, reviews, "how X uses Y", customer stories, recaps, previews, marketing, minor product updates, and for events that happened more than ~2 days ago even if outlets are still writing about them (recaps, follow-ups, anniversaries, "last month", an older date).
- type: one of launch, deal, policy, legal, funding, research, people, security, analysis, market, pr. Use "pr" for company marketing / customer stories / events, "market" for share-price, earnings or analyst moves, "analysis" for opinion/features/explainers.
- audience_fit 1-5: how many people would care and share it. 5 = headline news for a wide audience (big model or device launch, big-tech deal, outage or cyber attack hitting many people, landmark ruling, mass layoffs, major company or market shock) or a significant Malaysia story; 4 = clearly important to people who follow tech or money; 3 = solid industry news; 2 = niche; 1 = barely relevant.
- tech_angle: true only if the story is about AI or technology: AI, software, chips, devices, internet platforms, telecoms, tech companies, robots, space tech, and cyber attacks, hacks or data breaches (a data breach is tech news). false for pure business, politics, airline/retail/transport operations, sport, entertainment, health or crime with no technology angle. The account covers AI and tech only.
- reason: max 15 words.
Judge only from the text given. Do not invent facts."""

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdicts"],
          "properties": {"verdicts": {"type": "array", "items": {
              "type": "object", "additionalProperties": False,
              "required": ["id", "breaking", "type", "audience_fit", "tech_angle", "reason"],
              "properties": {"id": {"type": "integer"}, "breaking": {"type": "boolean"},
                             "type": {"type": "string", "enum": TYPES},
                             "audience_fit": {"type": "integer"}, "tech_angle": {"type": "boolean"}, "reason": {"type": "string"}}}}}}

def approve(c, v, topup=False):
    """Fixed rule on top of the judge: multi-outlet stories need fit>=3, single-outlet need fit>=4.
    Daily top-up (fewer than 2 posts by the evening): multi-outlet stories need fit>=2; still must be breaking and not a bad type."""
    if not v or v["type"] in BAD_TYPES: return False
    if not v["breaking"]:
        # Daily top-up only: the judge's "breaking" test is strict (new event, big news). To reach the 2-a-day minimum accept a
        # fresh multi-outlet tech story the judge rated fit>=4 even if it did not call it breaking. TOPUP_RELAX_BREAKING=off reverts.
        if not (topup and os.environ.get("TOPUP_RELAX_BREAKING", "on") != "off" and c["outlets"] >= 2 and v["audience_fit"] >= 4 and v.get("tech_angle") is not False): return False
    if v.get("tech_angle") is False: return False  # AI and tech news only (Wilson, 12 Dec); old cached verdicts without the field pass
    if v["type"] == "market": return v["audience_fit"] >= 4 and c["outlets"] >= 2  # only big market news, never a single report
    if topup and c["outlets"] >= 2: return v["audience_fit"] >= 2
    return v["audience_fit"] >= (3 if c["outlets"] >= 2 else 4)

def _payload(cands):
    rows = []
    for n, c in enumerate(cands):
        rows.append({"id": n, "headline": c["headline"], "outlets": [s["outlet"] for s in c["sources"]],
                     "age_hours": c["age_h"], "malaysia": c["my"],
                     "summaries": [s["summary"][:220] for s in c["sources"][:2] if s.get("summary")]})
    return "Candidates:\n" + json.dumps(rows, ensure_ascii=False)

def _ask(prompt):
    if os.environ.get("ANTHROPIC_API_KEY"):
        import anthropic
        r = anthropic.Anthropic().messages.create(
            model=MODEL, max_tokens=4000, system=SYSTEM,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": prompt}])
        if r.stop_reason == "refusal": raise RuntimeError("judge declined")
        return json.loads(next(b.text for b in r.content if b.type == "text"))
    exe = shutil.which("claude") or shutil.which("claude.cmd") or shutil.which("claude.exe")
    if not exe: raise RuntimeError("no claude CLI")
    with tempfile.TemporaryDirectory() as tmp:
        sp = pathlib.Path(tmp) / "system.txt"; sp.write_text(SYSTEM, "utf-8")
        r = subprocess.run([exe, "-p", "--output-format", "json", "--model", MODEL, "--max-turns", "3",
                            "--tools", "", "--system-prompt-file", str(sp), "--json-schema", json.dumps(SCHEMA)],
                           input=prompt, capture_output=True, text=True, encoding="utf-8", cwd=tmp, timeout=300)
    if r.returncode: raise RuntimeError("judge CLI failed: " + (r.stderr or r.stdout)[-300:])
    out = json.loads(r.stdout).get("structured_output")
    if not isinstance(out, dict): raise RuntimeError("judge returned no structured output")
    return out

def judge(cands, cache, similar, prepare=None):
    """Fill c["judge"] for each candidate. `cache` maps story key -> verdict (reused for the same story
    on later checks, so each story is judged once). Returns number of model calls made (0 or 1)."""
    todo = []
    for c in cands:
        hit = next((v for k, v in cache.items() if k == c["key"] or similar(k, c["key"])), None)
        # re-judge a story that has grown by 2+ outlets since its verdict (it may have become big news)
        if hit and c["outlets"] < hit.get("outlets", 1) + 2: c["judge"] = hit
        else: todo.append(c)
    if not todo: return 0
    todo = todo[:15]
    if prepare: prepare()
    out = _ask(_payload(todo))
    for v in out["verdicts"]:
        if 0 <= v["id"] < len(todo):
            c = todo[v["id"]]
            c["judge"] = {k: v[k] for k in ("breaking", "type", "audience_fit", "reason")}
            c["judge"]["outlets"] = c["outlets"]
            for k in [k for k in cache if k == c["key"] or similar(k, c["key"])]: del cache[k]
            cache[c["key"]] = c["judge"]
    return 1
