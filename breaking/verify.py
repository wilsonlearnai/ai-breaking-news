"""Fixed-rule fact gate. No AI. Exit 0 = safe to auto-post, exit 2 = hold for Wilson.

Checks
 1. verdict == post, 3-7 slides (count chosen by the writer), slide 1 has no question mark.
 2. Every 'verbatim' fact fragment really appears in the fetched article text.
 3. Every number on the slides / caption appears in the source text.
 4. Two independent outlets in the cluster (Wilson's 2-outlet rule).
 5. Allegation handling: if sources use allegation words, slides must carry 指控 / 否认 / 称 labels.
 6. Banned words (opinion / CTA / investment framing).
 7. Story arc: no teaser on the last slide; table/versus/timeline cards have their data; faces are named in the
    sources, and in allegation stories appear only on a quote / response slide.
usage: python breaking/verify.py <outdir> <cluster.json>
"""
import os, json, re, sys, pathlib

BANNED = ["关注我们", "记得关注", "点赞", "分享给", "留言", "你怎么看", "你觉得", "我认为", "我们认为", "建议你", "建议大家",
          "买入", "卖出", "股价将", "值得投资", "目标价", "必看", "follow", "link in bio"]
ALLEGE_EN = r"\ballege|\baccus|\bclaims? that\b|\blawsuit\b|\bsued\b|\bsues\b|\bunconfirmed\b|\breportedly\b|\bdenie[sd]\b"
LABELS = ["指控", "未证实", "否认", "称", "据报", "据悉", "起诉"]

def norm(s): return re.sub(r"\s+", " ", re.sub(r"[“”\"'‘’]", "'", s)).strip().lower()

def numbers(s):
    s = re.sub(r"\[\[|\]\]", "", s)
    out = []
    for m in re.finditer(r"\d[\d,]*(?:\.\d+)?", s):
        n = m.group().replace(",", "")
        if s[m.end():m.end()+2].lstrip()[:1] == "月" and n.isdigit() and 1 <= int(n) <= 12:
            out.append(f"M{int(n)}")  # "11月" / "11 月" = November: checked as a month name, not a digit
            continue
        unit = {"万": 1e4, "亿": 1e8}.get(s[m.end():m.end() + 1])
        if unit:  # Chinese units: "2.632亿" = 263.2 million, "106万" = 1.06 million; the source writes it in millions / billions
            v = float(n) * unit
            alts = {f"{v / d:.6f}".rstrip("0").rstrip(".") for d in (1e3, 1e6, 1e9)} | {f"{v:.0f}", n}
            out.append("U" + "|".join(sorted(alts)))
            continue
        if len(n) == 1 and n in "123456789" and not re.match(r"[%BMK亿万]", s[m.end():m.end()+1] or " "):
            continue  # single digits like "1 个" are too noisy to check reliably
        out.append(n)
    return out

def main():
    out, cl = pathlib.Path(sys.argv[1]), json.loads(pathlib.Path(sys.argv[2]).read_text("utf-8"))
    d = json.loads((out / "draft.json").read_text("utf-8"))
    arts = json.loads((out / "sources.json").read_text("utf-8"))
    full = [a for a in arts if not a["text"].startswith("(headline only)")]
    src = norm(" ".join(a["title"] + " " + a["text"] for a in arts))
    src_nc = src.replace(",", "")
    problems = []
    if d["verdict"] != "post": problems.append(f"writer skipped: {d['skip_reason']}")
    if os.environ.get("FORCE_FORMAT", "poster") == "poster" and d.get("format") != "poster":
        problems.append("carousels are not allowed: single posters only")
    if d.get("format") == "poster":  # single announcement poster: exactly one slide
        if len(d["slides"]) != 1 or d["slides"][0].get("layout") != "poster":
            problems.append("poster format needs exactly 1 slide with layout poster")
        else:
            ps = d["slides"][0]; hl = [l for l in re.sub(r"\[\[|\]\]", "", ps["headline"]).split("\n") if l.strip()]
            if not 2 <= len(hl) <= 3: problems.append("poster headline must be 2-3 lines")
            if ps.get("body"): problems.append("poster has no body lines (use sub for allegation labels only)")
            if d.get("is_allegation") and not re.search(r"指控|未证实|否认", ps.get("sub", "")): problems.append("allegation poster needs the 指控/未证实 label in sub")
            if ps.get("teaser"): problems.append("poster has no teaser")
    elif not 3 <= len(d["slides"]) <= 7:  # carousel: the writer decides the count; Wilson's range is 3 to 7
        problems.append(f"{len(d['slides'])} slides")
    for ln in d["caption_lines"]:  # no untranslated English sentences in the Chinese caption (short terms/names are fine)
        m = re.search(r"(?:[A-Za-z][A-Za-z\-']*[ ,]+){5,}[A-Za-z]+", ln)
        if m: problems.append(f"caption has an untranslated English phrase: {m.group(0)[:50]!r} (translate it into Chinese)"); break
    if d["slides"] and re.search(r"[?？]", d["slides"][0]["headline"]): problems.append("slide 1 headline is a question")
    if not cl.get("fast_lane") and sum(1 for s in cl["sources"] if s.get("rel", 1) >= 0.4) < 2:
        problems.append("fewer than 2 outlets clearly match the story")
    if cl.get("fast_lane") and len(full) < 1:
        problems.append("fast lane: the trusted source's own text could not be read")
    # 2. verbatim facts
    if not d["facts"]: problems.append("no facts listed")
    for f in d["facts"]:
        v = norm(f["verbatim"]).strip(" .")
        if len(v) < 15 or v not in src: problems.append(f"fact not found verbatim: {f['verbatim'][:80]}")
    # 3. numbers
    def slide_text(s):  # every word the reader sees on the slide, including table / versus / timeline cards
        parts = [s.get("kicker", ""), s["headline"], s.get("attr", ""), " ".join(s.get("body", [])), s.get("teaser", ""), s.get("hero", ""), s.get("sub", "")]
        parts += [r["k"] + " " + r["v"] for r in s.get("rows", [])]
        parts += [c["title"] + " " + " ".join(c["items"]) for c in s.get("cols", [])]
        parts += [e["date"] + " " + e["event"] for e in s.get("events", [])]
        return " ".join(parts)
    text = " ".join(slide_text(s) for s in d["slides"]) + " " + " ".join(d["caption_lines"])
    # story-arc / layout rules
    if d["slides"] and d["slides"][-1].get("teaser"): problems.append("last slide has a teaser (nothing answers it)")
    for i, s in enumerate(d["slides"], 1):
        lay = s.get("layout", "photo")
        if lay == "versus" and len(s.get("cols", [])) != 2: problems.append(f"slide {i}: versus card needs exactly 2 columns")
        if lay == "table" and not s.get("rows"): problems.append(f"slide {i}: table card has no rows")
        if lay == "timeline" and not s.get("events"): problems.append(f"slide {i}: timeline card has no events")
        if s.get("face"):
            surname = s["face"].replace("_", " ").split()[-1].lower()
            if surname not in src: problems.append(f"slide {i}: face {s['face']} is not named in the sources")
            if d["is_allegation"] and not (lay == "quote" or s.get("attr") or re.search(r"回应|声明|否认|表示", s.get("kicker", ""))):
                problems.append(f"slide {i}: allegation story, face only allowed on a quote / response slide")
    MONTHS = "january february march april may june july august september october november december".split()
    for n in numbers(re.sub(r"\d{1,2}月\d{1,2}日", "", text)):  # the caption's dateline date is today's date, not a sourced number
        if n.startswith("M"):
            name = MONTHS[int(n[1:]) - 1]
            if name not in src and name[:3] + " " not in src and name[:3] + "." not in src:
                problems.append(f"month {name} not in sources")
            continue
        if n.startswith("U"):  # unit-converted number: any of its source spellings is enough
            if not any(a and a in src_nc for a in n[1:].split("|")):
                problems.append(f"number {n[1:].split('|')[-1]} (with 万/亿) not in sources")
            continue
        if n not in src_nc and n.rstrip("0").rstrip(".") not in src_nc:
            problems.append(f"number {n} not in sources")
    # 5. allegations
    # a single poster states ONE fact: allegation language elsewhere in the sources does not force a label on it (the Writer judges is_allegation on the poster itself)
    alleging = d["is_allegation"] or (d.get("format") != "poster" and re.search(ALLEGE_EN, " ".join(a["text"] for a in full), re.I))
    if alleging and not any(l in text for l in LABELS):
        problems.append("sources contain allegation language but slides carry no 指控/否认/称 label")
    if d["is_allegation"] and (cl.get("fast_lane") or (len(full) < 2 and cl["outlets"] < 3)):
        problems.append("allegation story with fewer than 2 readable outlets")
    # 6. banned
    low = re.sub(r"「[^」]*」", " ", text).lower()  # words inside a quoted statement are the speaker's, not our call to action
    problems += [f"banned phrase: {b}" for b in BANNED if re.search(re.escape(b.lower()) + ("(?!值|总值)" if b == "目标价" else ""), low)]
    (out / "verify.json").write_text(json.dumps({"ok": not problems, "problems": problems}, ensure_ascii=False, indent=1), "utf-8")
    print("OK" if not problems else "HOLD:\n- " + "\n- ".join(problems))
    sys.exit(0 if not problems else 2)

if __name__ == "__main__": main()
