"""Fixed-rule fact gate. No AI. Exit 0 = safe to auto-post, exit 2 = hold for Wilson.

Checks
 1. verdict == post, 2-10 slides (count chosen by the writer), slide 1 has no question mark.
 2. Every 'verbatim' fact fragment really appears in the fetched article text.
 3. Every number on the slides / caption appears in the source text.
 4. Two independent outlets in the cluster (Wilson's 2-outlet rule).
 5. Allegation handling: if sources use allegation words, slides must carry 指控 / 否认 / 称 labels.
 6. Banned words (opinion / CTA / investment framing).
usage: python breaking/verify.py <outdir> <cluster.json>
"""
import json, re, sys, pathlib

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
        if s[m.end():m.end()+1] == "月" and n.isdigit() and 1 <= int(n) <= 12:
            out.append(f"M{int(n)}")  # "11月" = November: checked as a month name, not a digit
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
    if not 2 <= len(d["slides"]) <= 10:  # writer decides the count; 2 = smallest IG carousel, 10 = Telegram album limit
        problems.append(f"{len(d['slides'])} slides")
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
    text = " ".join(s["headline"] + " " + s["attr"] + " " + " ".join(s["body"]) + " " + s["teaser"] for s in d["slides"]) + " " + " ".join(d["caption_lines"])
    MONTHS = "january february march april may june july august september october november december".split()
    for n in numbers(text):
        if n.startswith("M"):
            name = MONTHS[int(n[1:]) - 1]
            if name not in src and name[:3] + " " not in src and name[:3] + "." not in src:
                problems.append(f"month {name} not in sources")
            continue
        if n not in src_nc and n.rstrip("0").rstrip(".") not in src_nc:
            problems.append(f"number {n} not in sources")
    # 5. allegations
    alleging = d["is_allegation"] or re.search(ALLEGE_EN, " ".join(a["text"] for a in full), re.I)
    if alleging and not any(l in text for l in LABELS):
        problems.append("sources contain allegation language but slides carry no 指控/否认/称 label")
    if d["is_allegation"] and (cl.get("fast_lane") or (len(full) < 2 and cl["outlets"] < 3)):
        problems.append("allegation story with fewer than 2 readable outlets")
    # 6. banned
    low = text.lower()
    problems += [f"banned phrase: {b}" for b in BANNED if re.search(re.escape(b.lower()) + ("(?!值|总值)" if b == "目标价" else ""), low)]
    (out / "verify.json").write_text(json.dumps({"ok": not problems, "problems": problems}, ensure_ascii=False, indent=1), "utf-8")
    print("OK" if not problems else "HOLD:\n- " + "\n- ".join(problems))
    sys.exit(0 if not problems else 2)

if __name__ == "__main__": main()
