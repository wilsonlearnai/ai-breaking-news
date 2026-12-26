"""Deterministic headline checks (no AI call). lint() returns (hard, soft) lists.
hard = triggers ONE rewrite attempt; soft = advisory only (never holds a post)."""
import re
BANNED = ["重磅","震惊","颠覆","史上最","炸裂","疯了","革命性","你知道吗","揭秘","真相","背后","意味着","或将","可能改变","将如何","为何","为什么","告急"]
WEAK = ["进行","作出","做出","予以","发生","涉及","相关"]
CJK = r"[\u4e00-\u9fff，。：「」！]"
def lint(h):
    h = h.replace("[[", "").replace("]]", "")
    hard, soft = [], []
    lines = h.split("\n")
    if not 2 <= len(lines) <= 3: hard.append(f"{len(lines)} lines (want 2-3)")
    for l in lines:
        c = len(re.findall(CJK, l)); a = len(re.sub(CJK + r"|\s", "", l))
        if c == 0:
            if len(l.strip()) > 12: hard.append(f"line over 12 Latin chars: {l!r}")
        elif c + a * 0.6 > 8.5: hard.append(f"line over 8 Chinese chars: {l!r}")
    for w in BANNED:
        if w in h: hard.append(f"banned/analysis word {w}")
    if "?" in h or "？" in h: hard.append("question")
    if ":" in h or "：" in h: hard.append("colon hook: write a verb sentence")
    for w in WEAK:
        if w in h: soft.append(f"weak verb {w}")
    return hard, soft
