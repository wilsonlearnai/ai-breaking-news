#!/usr/bin/env python3
"""Render a news carousel (4:5, 1080x1350) from a post.json. No AI here.

Look (v2, 11 Dec 2026): black + muted gold, serif CJK, face on top fading to
black, text in the lower part, quiet frame (kicker with bar, date + brand top
right, handle + page count bottom). Layouts:
  photo   - photo top, kicker / headline / body / optional attribution
  quote   - text-only card, big quote with attribution
  table   - label | value rows (photo band on top if a photo is given)
  versus  - two columns, e.g. 已证实 / 还不知道 or 他说过 / 他在做
  timeline- date | event rows
  text    - text-only card (fallback when there is no photo)
Text is auto-fitted in the page (real font metrics) so lines never wrap.
Usage: OUT=outdir python3 build.py post.json
"""
import json, subprocess, sys, html, pathlib, os, re, shutil

W, H = 1080, 1350
BASE = pathlib.Path(__file__).parent
GOLD = "var(--acc)"
SERIF = "'Noto Serif CJK SC','Source Han Serif SC','Noto Serif SC','Songti SC','STSong','SimSun',serif"
LATIN_I = "'Noto Serif','DejaVu Serif',Georgia,serif"
SANS = "'Noto Sans CJK SC','Microsoft YaHei','PingFang SC','Noto Sans SC',sans-serif"
THEME = os.environ.get("THEME", "brand")
BG = "11,18,32" if THEME == "brand" else "10,10,10"  # brand = @news_beyondai look (posts 1-13); gold = black-gold serif
BRAND_CSS = f"""
:root{{--acc:#ffc93c}}
body{{font-family:{SANS}}}
.glow{{background:radial-gradient(900px 700px at 85% 12%,rgba(255,201,60,.10),transparent 60%),
  radial-gradient(800px 800px at 0% 100%,rgba(70,110,255,.14),transparent 60%),#0b1220}}
.lines{{opacity:.07;background-image:linear-gradient(#fff 1px,transparent 1px),linear-gradient(90deg,#fff 1px,transparent 1px);
  background-size:54px 54px}}
.topscrim{{height:260px;background:linear-gradient(to bottom,rgba(5,8,16,.7),transparent)}}
.tag{{position:absolute;left:80px;top:72px;background:#e5252a;color:#fff;font-weight:900;font-size:30px;padding:10px 22px;letter-spacing:1px}}
.kickr{{position:absolute;right:80px;top:80px;font-size:30px;font-weight:500;color:#c3cbdb;letter-spacing:1px;text-shadow:0 2px 12px rgba(0,0,0,.8)}}
.pg{{position:absolute;left:80px;top:80px;font-size:30px;font-weight:700;color:#e6ebf5;text-shadow:0 2px 8px #000}}
.stack{{left:80px;right:80px;bottom:120px}}
.kick{{border-left:6px solid var(--acc);color:var(--acc);font-weight:700;font-size:32px;letter-spacing:1px}}
.h{{letter-spacing:1px;line-height:1.28}}
.b{{font-size:44px;line-height:1.5;color:#f1f4fa}}
.attr{{font-size:32px;font-weight:700}}
.cred{{bottom:30px;left:80px;right:80px;font-size:20px;color:#9aa6bd;text-shadow:0 1px 6px #000}}
.bar0{{position:absolute;left:0;right:0;bottom:0;height:10px;background:#1c2740}}
.bar{{position:absolute;left:0;bottom:0;height:10px;background:#ffc93c}}
.row{{border-top:2px solid #26324d}} .rule{{height:2px;background:#26324d}}
.row .v{{font-size:42px;font-weight:700}} .row .k{{font-size:34px;width:auto;min-width:150px;max-width:300px}}
.col{{border-top:2px solid #26324d}} .col .i{{font-size:36px;font-weight:500}} .col .t{{font-size:34px}}
.div i{{background:var(--acc)!important;height:3px;width:120px}} .div b{{display:none}}
.nophoto .row{{padding:34px 0}} .nophoto .row .v{{font-size:50px}} .nophoto .row .k{{font-size:38px}}
.nophoto .col .i{{font-size:42px}} .nophoto .col .t{{font-size:40px}} .nophoto .b{{font-size:48px}}
.nophoto .attr{{font-size:44px}}
.qm{{font-family:Georgia,serif;font-size:420px;line-height:1;height:230px;color:var(--acc);text-align:center;margin-bottom:30px}}
.nophoto .div{{margin:72px 0}} .nophoto .h{{margin-top:34px}}
"""

CSS = f"""
*{{box-sizing:border-box;margin:0;padding:0}}
:root{{--acc:#d4b06a}}
html,body{{width:{W}px;height:{H}px;background:#0a0a0a;overflow:hidden}}
body{{font-family:{SERIF};color:#fff;position:relative;-webkit-font-smoothing:antialiased}}
.ph{{position:absolute;left:0;right:0;top:0;background-repeat:no-repeat}}
.fade{{position:absolute;left:0;right:0;top:0}}
.glow{{position:absolute;inset:0;background:radial-gradient(900px 620px at 50% 0%,rgba(212,176,106,.13),transparent 70%),
  radial-gradient(700px 500px at 100% 100%,rgba(212,176,106,.06),transparent 70%),#0a0a0a}}
.lines{{position:absolute;inset:0;opacity:.05;background:repeating-linear-gradient(90deg,#fff 0 1px,transparent 1px 36px)}}
.topscrim{{position:absolute;left:0;right:0;top:0;height:330px;
  background:linear-gradient(to bottom,rgba(10,10,10,.88),rgba(10,10,10,.6) 45%,transparent)}}
.brand{{position:absolute;right:64px;top:58px;text-align:right}}
.brand .k{{font-size:26px;color:#e8e8e8;letter-spacing:3px;padding-bottom:12px;border-bottom:1px solid rgba(255,255,255,.55);
  text-shadow:0 1px 8px rgba(0,0,0,.9)}}
.brand .d{{font-family:{LATIN_I};font-style:italic;font-size:32px;color:#f2f2f2;margin-top:10px;letter-spacing:1px;
  text-shadow:0 1px 8px rgba(0,0,0,.9)}}
.stack{{position:absolute;left:84px;right:84px;bottom:176px}}
.kick{{display:inline-block;border-left:4px solid #e8e8e8;padding-left:18px;font-size:30px;color:#dcdcdc;letter-spacing:2px;line-height:1.1}}
.h{{font-weight:900;line-height:1.32;letter-spacing:1px;margin-top:26px}}
.h .l,.b .l{{white-space:nowrap;display:block}}
.g{{color:{GOLD}}}
.nophoto .stack{{top:200px;bottom:150px;display:flex;flex-direction:column;justify-content:center;align-items:flex-start}}
.nophoto .stack>*{{align-self:stretch}} .nophoto .stack>.kick{{align-self:flex-start}}
.tz{{font-size:44px;font-weight:800;color:#59a8ff;margin-top:26px;line-height:1.4}}
.b{{font-size:38px;line-height:1.62;color:#d6d6d6;margin-top:28px;font-weight:500}}
.attr{{font-size:30px;color:{GOLD};margin-top:22px;font-weight:600}}
.foot{{position:absolute;left:84px;right:84px;bottom:58px;display:flex;justify-content:space-between;align-items:baseline;
  font-family:{LATIN_I};font-style:italic;font-size:26px;color:#8f8f8f}}
.cred{{position:absolute;left:84px;right:84px;bottom:104px;font-size:20px;color:#6f6f6f;display:flex;justify-content:space-between}}
.rule{{height:1px;background:#3a3a3a}}
.row{{display:flex;align-items:baseline;gap:36px;padding:24px 0;border-top:1px solid #2e2e2e}}
.row .k{{width:300px;flex:none;color:{GOLD};font-size:34px;font-weight:700}}
.row .v{{flex:1;min-width:0;font-size:38px;color:#f0f0f0;white-space:nowrap}}
.row .v .l,.col .i .l{{display:block;white-space:nowrap}}
.cols{{display:flex;gap:56px;margin-top:40px}}
.col{{flex:1;min-width:0;border-top:1px solid #4a4a4a;padding-top:26px}}
.col .t{{font-size:32px;font-weight:700;margin-bottom:18px}}
.col .i{{font-size:34px;line-height:1.5;color:#e6e6e6;padding:10px 0;white-space:nowrap}}
.div{{display:flex;align-items:center;gap:18px;justify-content:center;margin:34px 0}}
.div i{{display:block;height:1px;width:180px;background:linear-gradient(90deg,transparent,{GOLD})}}
.div i+b+i{{background:linear-gradient(90deg,{GOLD},transparent)}}
.div b{{width:12px;height:12px;transform:rotate(45deg);border:1.5px solid {GOLD}}}
"""

# shrink every .fit box until its widest line fits; then keep the stack below the photo's face zone
FIT_JS = """<script>
document.fonts.ready.then(()=>{});
for (const el of document.querySelectorAll('.fit')) {
  let fs = parseFloat(getComputedStyle(el).fontSize), min = +el.dataset.min || 30;
  const over = () => [...el.querySelectorAll('.l')].concat([el]).some(x => x.scrollWidth > el.clientWidth + 1);
  while (over() && fs > min) { fs -= 2; el.style.fontSize = fs + 'px'; }
  if (over()) {  // still too wide at the minimum size: let lines wrap, balanced, instead of being cut off
    const ls = [...el.querySelectorAll('.l')];
    for (const l of ls) { l.style.whiteSpace = 'normal'; l.style.textWrap = 'balance'; l.style.wordBreak = 'keep-all'; }
    el.style.whiteSpace = 'normal';  // keep-all: CJK wraps only at punctuation/spaces, so words like 智能 stay whole
    if (over()) for (const l of ls) l.style.wordBreak = 'normal';  // a phrase longer than the line: allow any break
  }
}
const st = document.querySelector('.stack'), lim = +(document.body.dataset.top || 0);
if (st && lim) { let guard = 40;
  while (st.getBoundingClientRect().top < lim && guard--) {
    for (const el of st.querySelectorAll('.fit')) el.style.fontSize = (parseFloat(getComputedStyle(el).fontSize) * 0.96) + 'px';
  } }
if (st && document.body.classList.contains('nophoto')) {  // text card: shrink until the centred stack fits its box
  const spill = () => { const b = st.getBoundingClientRect(), k = [...st.children];
    return k.length && (k[0].getBoundingClientRect().top < b.top - 1 || k[k.length-1].getBoundingClientRect().bottom > b.bottom + 1); };
  let guard = 40;
  while (spill() && guard--) {
    for (const el of st.querySelectorAll('.fit,.row .k,.col .t')) el.style.fontSize = (parseFloat(getComputedStyle(el).fontSize) * 0.95) + 'px';
    for (const r of st.querySelectorAll('.row')) r.style.padding = (parseFloat(getComputedStyle(r).paddingTop) * 0.9) + 'px 0';
  } }
</script>"""

def font_faces():
    """Optional: FONT_DIR holding NotoSerifCJKsc-Regular.otf / -Bold.otf / -Black.otf (for machines without the font)."""
    d = os.environ.get("FONT_DIR")
    if not d: return ""
    out = ""
    for w, name in ((400, "Regular"), (500, "Medium"), (700, "Bold"), (900, "Black")):
        f = pathlib.Path(d) / f"NotoSerifCJKsc-{name}.otf"
        if f.exists():
            out += f"@font-face{{font-family:'Noto Serif CJK SC';font-weight:{w};src:url('{f.resolve().as_uri()}')}}"
    return out

def esc(s): return html.escape(str(s), quote=False)

def tidy(s):
    """Typographic clean-up for mixed CJK/Latin text: no spaces inside or around CJK quotes/punctuation."""
    s = re.sub(r"[ \t]*([“「『（])[ \t]*", lambda m: m.group(1), s)
    s = re.sub(r"[ \t]*([”」』）])[ \t]*", lambda m: m.group(1), s)
    s = re.sub(r"[ \t]*([，。、；：！？])[ \t]*", r"\1", s)
    return s.strip()

def emw(t):
    """Rough width in em: CJK 1, Latin 0.55, markup ignored."""
    t = t.replace("[[", "").replace("]]", "")
    return sum(1.0 if ord(c) > 0x2E80 else 0.55 for c in t)

def rich(s, split=False):
    """[[x]] -> gold; each \\n line becomes its own no-wrap line; a line opening with a full-width
    bracket is pulled left half an em so the text edge stays straight."""
    out = []
    lines = []
    for line in tidy(s).split("\n"):  # long lines: break after CJK punctuation, never inside a word
        while split and emw(line) > 15 and re.search(r"[，、；：。]", line[:-1]):
            cuts = [m.end() for m in re.finditer(r"[，、；：。]", line[:-1])]
            c = min(cuts, key=lambda k: abs(emw(line[:k]) - emw(line) / 2))
            lines.append(line[:c]); line = line[c:]
        lines.append(line)
    for k in range(len(lines) - 1):  # keep [[gold]] spans balanced when a cut falls inside one
        if lines[k].count("[[") > lines[k].count("]]"):
            lines[k] += "]]"; lines[k + 1] = "[[" + lines[k + 1]
    for line in lines:
        t = esc(line).replace("[[", '<span class="g">').replace("]]", "</span>")
        hang = ' style="margin-left:-.5em"' if re.match(r"[「“『（]", line) else ""
        out.append(f'<span class="l"{hang}>{t}</span>')
    return "".join(out)

def photo_bg(s, height, fade_from):
    p = s.get("photo")
    if not p or not (BASE / p).exists() and not pathlib.Path(p).exists(): return ""
    path = (BASE / p) if (BASE / p).exists() else pathlib.Path(p)
    zoom, x, y = s.get("crop", [100, 50, 30])  # zoom %, focus x %, focus y %  (y as "-140px" = lift a full-size photo)
    url = path.resolve().as_uri()
    if s.get("fit") == "contain":  # screenshot / product graphic: whole image on a blurred fill, text never cropped
        return (f'<div style="position:absolute;left:0;right:0;top:0;height:{height}px;overflow:hidden">'
                f'<div class="ph" style="inset:-60px;height:auto;background:url(\'{url}\') center/cover;filter:blur(40px) brightness(.45)"></div>'
                f'<div class="ph" style="top:{150 if height > 700 else 110}px;left:60px;right:60px;height:{min(fade_from, height - 200)}px;'
                f'background:url(\'{url}\') center top/contain no-repeat"></div></div>'
                f'<div class="fade" style="height:{height+2}px;background:linear-gradient(to bottom,rgba({BG},0) 0px,'
                f'rgba({BG},0) {fade_from}px,rgb({BG}) {height}px)"></div>')
    if isinstance(y, str):
        img = f'background-image:url(\'{url}\');background-size:{zoom}% auto;background-position:{x}% {y}'
    else:
        img = (f'background-image:url(\'{url}\');background-size:cover;background-position:{x}% {y}%;'
               f'transform:scale({zoom/100});transform-origin:{x}% {y}%')
    return (f'<div style="position:absolute;left:0;right:0;top:0;height:{height}px;overflow:hidden">'
            f'<div class="ph" style="height:{height}px;{img}"></div></div>'
            f'<div class="fade" style="height:{height+2}px;background:linear-gradient(to bottom,rgba({BG},0) 0px,'
            f'rgba({BG},0) {fade_from}px,rgba({BG},.72) {fade_from + (height-fade_from)*0.55:.0f}px,rgb({BG}) {height}px)"></div>')

def frame(inner, i, n, meta, s, top_limit=0, bg=None):
    src = f'来源：{esc(s["source"])}' if s.get("source") else ""
    cred = esc(s["credit"]) if s.get("credit") and s.get("photo") else ""  # no photo on the card (text layout drops it) = no photo credit
    if THEME == "brand":
        top = (f'<div class="tag">{esc(meta["date"])}</div><div class="kickr">{esc(meta["kicker"])}</div>' if i == 1
               else f'<div class="pg">{i}/{n}</div>')
        return f"""<!doctype html><html><head><meta charset="utf-8"><style>{font_faces()}{CSS}{BRAND_CSS}</style></head>
<body data-top="{top_limit}" class="{'' if 'class="ph"' in (bg or '') else 'nophoto'}">{bg or '<div class="glow"></div>'}
<div class="topscrim"></div>{top}
{inner}
<div class="cred"><span>{src}</span><span>{cred}</span></div>
{'' if n == 1 else f'<div class="bar0"></div><div class="bar" style="width:{int(W*i/n)}px"></div>'}
{FIT_JS}</body></html>"""
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>{font_faces()}{CSS}</style></head>
<body data-top="{top_limit}" class="{'' if 'class="ph"' in (bg or '') else 'nophoto'}">{bg or '<div class="glow"></div>'}
<div class="topscrim"></div>
<div class="brand"><div class="k">{esc(meta['kicker'])}</div><div class="d">{esc(meta['date'].title())}</div></div>
{inner}
<div class="cred"><span>{src}</span><span>{cred}</span></div>
<div class="foot"><span>{esc(meta.get('handle', ''))}</span><span>{i:02d} / {n:02d}</span></div>
{FIT_JS}</body></html>"""

def attr_html(a):
    """Name on line 1, role on line 2 (writer separates them with a newline); never wrap mid-word."""
    ls = [esc(tidy(x)) for x in str(a).split("\n") if x.strip()]
    return "".join(f'<span style="display:block;white-space:nowrap{";font-size:.8em;font-weight:500;opacity:.9" if k else ""}">{l}</span>' for k, l in enumerate(ls))

def head_block(s, size, extra=""):
    kick = f'<div class="kick">{esc(s["kicker"])}</div>' if s.get("kicker") else ""
    hd = f'<div class="h fit" data-min="56" style="font-size:{size}px">{rich(s["headline"], True)}</div>' if s.get("headline") else ""
    attr = f'<div class="attr">{attr_html(s["attr"])}</div>' if s.get("attr") else ""
    body = "".join(f'<span class="l">{rich(b)}</span>' for b in s.get("body", []))
    body = f'<div class="b fit" data-min="28">{body}</div>' if body else ""
    tease = f'<div class="tz fit" data-min="30"><span class="l">{rich(s["teaser"])}</span></div>' if s.get("teaser") else ""
    return kick + hd + attr + body + extra + tease

def photo(s, i, n, meta):
    cover = i == 1
    has = bool(s.get("photo"))
    if has:
        full = cover or THEME == "brand"
        bg = '<div class="glow"></div>' + photo_bg(s, 1350 if full else 900, 620 if full else 380)
        if full:  # extra bottom darkening so the headline sits on near-black
            bg += '<div class="fade" style="top:auto;bottom:0;height:700px;background:linear-gradient(to bottom,transparent,rgba(10,10,10,.92) 55%,#0a0a0a)"></div>'
    else:
        bg = '<div class="glow"></div><div class="lines"></div>'
    size = s.get("size", (104 if cover else 96) if THEME == "brand" else (92 if cover else 80))
    inner = f'<div class="stack">{head_block(s, size)}</div>'
    return frame(inner, i, n, meta, s, top_limit=(700 if has else 0), bg=bg)

def poster_caps(t):
    """Latin words to caps for the poster headline, but never a token touching a digit (2.9Wh, US$2.5B, 8K stay as written)."""
    return re.sub(r"(?<![\d.$A-Za-z])[A-Za-z]+(?![\d.A-Za-z])", lambda m: m.group(0).upper(), t)

# objects/places sit fully ABOVE the black band: bottom edge CUT_BOTTOM px above the band, top edge >= CUT_TOP px from the photo top
# (the image box is capped to H-CUT_BOTTOM-CUT_TOP tall, so its bounding box can never reach the band; only a person's lower body fades into it)
CUT_BOTTOM, CUT_TOP = 120, 130

def poster(s, i, n, meta):
    """Single announcement poster (one slide), news-wire style: face-first full-bleed photo with a warm orange glow,
    fading into a solid black band with a big bold white caps headline, red date tag, small own logo, small credits.
    No photo: warm glow panel with an optional big hero number (s["hero"]) instead of a picture."""
    H = 930  # photo height; the black band starts under it
    p = s.get("photo")
    bgp = s.get("bg")  # issue image (real sourced photo/document/logo) layered BEHIND the person; person feathered into it
    cut = s.get("cutout")
    if p and bgp and cut and pathlib.Path(cut).exists() and pathlib.Path(bgp).exists():  # real overlay: subject cut out and big in front, related image dimmed behind it
        bz, bx, by = s.get("bg_crop", [100, 50, 50])
        pic = (f'<div style="position:absolute;left:0;right:0;top:0;height:{H}px;overflow:hidden;background:#000">'
               f'<div style="position:absolute;inset:0;background:url(\'{pathlib.Path(bgp).resolve().as_uri()}\') {bx}% {by}%/cover;'
               f'transform:scale({bz/100});transform-origin:{bx}% {by}%;filter:saturate(.6) brightness(.5) contrast(1.0) blur(2px)"></div>'
               + (f'<img src="{pathlib.Path(cut).resolve().as_uri()}" style="position:absolute;left:50%;bottom:{CUT_BOTTOM}px;transform:translateX(-50%);'
                  f'max-width:960px;max-height:{H-CUT_BOTTOM-CUT_TOP}px;filter:drop-shadow(0 12px 44px rgba(0,0,0,.65))"></div>' if s.get("cutout_kind") in ("object", "place") else
                  (f'<img src="{pathlib.Path(cut).resolve().as_uri()}" style="position:absolute;left:{s["cut_geo"][1]}px;top:{s["cut_geo"][2]}px;height:{s["cut_geo"][0]}px;max-width:none;filter:drop-shadow(0 12px 44px rgba(0,0,0,.65));-webkit-mask-image:linear-gradient(to bottom,#000 0,#000 72%,rgba(0,0,0,0) 99%);mask-image:linear-gradient(to bottom,#000 0,#000 72%,rgba(0,0,0,0) 99%)"></div>' if s.get("cut_geo") else
                  f'<img src="{pathlib.Path(cut).resolve().as_uri()}" style="position:absolute;left:50%;bottom:-10px;transform:translateX(-50%);'
                  f'max-width:1020px;max-height:{H-70}px;filter:drop-shadow(0 12px 44px rgba(0,0,0,.65));-webkit-mask-image:linear-gradient(to bottom,#000 0,#000 72%,rgba(0,0,0,0) 99%);mask-image:linear-gradient(to bottom,#000 0,#000 72%,rgba(0,0,0,0) 99%)"></div>')))
        glow = ('<div style="position:absolute;left:0;right:0;top:0;height:%dpx;mix-blend-mode:multiply;'
                'background:linear-gradient(to bottom,#f08a2e 0%%,rgba(240,138,46,.35) 38%%,rgba(240,138,46,0) 78%%)"></div>' % H)
    elif p and bgp and (BASE / bgp).exists() or p and bgp and pathlib.Path(bgp).exists():
        bpath = (BASE / bgp) if (BASE / bgp).exists() else pathlib.Path(bgp)
        bz, bx, by = s.get("bg_crop", [100, 50, 50])
        ppath = (BASE / p) if (BASE / p).exists() else pathlib.Path(p)
        pz, px, py = s.get("crop", [100, 50, 30])
        mask = "linear-gradient(to bottom,rgba(0,0,0,0) 0,#000 16%),linear-gradient(to right,rgba(0,0,0,0) 0,#000 12%,#000 88%,rgba(0,0,0,0) 100%)"; mcomp = "source-in"
        pic = (f'<div style="position:absolute;left:0;right:0;top:0;height:{H}px;overflow:hidden;background:#000">'
               f'<div style="position:absolute;inset:0;background:url(\'{bpath.resolve().as_uri()}\') {bx}% {by}%/cover;'
               f'transform:scale({bz/100});transform-origin:{bx}% {by}%;filter:saturate(.55) brightness(.42) contrast(1.0) blur(3px)"></div></div>'
               f'<div style="position:absolute;left:20px;right:20px;top:90px;height:{H-90}px;'
               f'background:url(\'{ppath.resolve().as_uri()}\') {px}% {py}%/cover;transform:scale({pz/100});transform-origin:{px}% {py}%;'
               f'-webkit-mask-image:{mask};mask-image:{mask};-webkit-mask-composite:source-in;mask-composite:intersect"></div>')
        glow = ('<div style="position:absolute;left:0;right:0;top:0;height:%dpx;mix-blend-mode:multiply;'
                'background:linear-gradient(to bottom,#f08a2e 0%%,rgba(240,138,46,.5) 38%%,rgba(240,138,46,0) 78%%)"></div>' % H)
    elif p:
        pic = photo_bg(s, H, H)
        glow = ('<div style="position:absolute;left:0;right:0;top:0;height:%dpx;mix-blend-mode:multiply;'
                'background:linear-gradient(to bottom,#f08a2e 0%%,rgba(240,138,46,.55) 38%%,rgba(240,138,46,0) 78%%)"></div>' % H)
    else:
        hero = f'<div class="hero fit" data-min="90">{rich(s["hero"])}</div>' if s.get("hero") else '<div class="mark">AI<br>快讯</div>'
        pic = (f'<div style="position:absolute;left:0;right:0;top:0;height:{H}px;overflow:hidden;'
               'background:radial-gradient(900px 760px at 50% 0%,#d27a22 0%,#6a3511 48%,#150a03 100%)"></div>'
               f'<div class="herowrap">{hero}</div>')
        glow = ""
    fh = 110 if s.get("cutout_kind") in ("object", "place") and cut else 330  # shallow fade under an object/place so it stays clear
    fade = f'<div style="position:absolute;left:0;right:0;top:{H-fh}px;height:{fh+10}px;background:linear-gradient(to bottom,rgba(0,0,0,0),#000 92%)"></div>'
    head = poster_caps(s["headline"])
    sub = f'<div class="psub">{esc(tidy(s["sub"]))}</div>' if s.get("sub") else ""
    cred = " ".join(x for x in (f'来源：{esc(s["source"])}' if s.get("source") else "", esc(s["credit"]) if p and s.get("credit") else "", esc(s["bg_credit"]) if bgp and s.get("bg_credit") else "") if x)
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>{font_faces()}{CSS}{BRAND_CSS}
html,body{{background:#000}}
.band{{position:absolute;left:0;right:0;top:{H}px;bottom:0;background:#000}}
.ph2{{position:absolute;left:46px;right:46px;top:{H+34}px;bottom:86px;display:flex;flex-direction:column;justify-content:center;align-items:center;text-align:center}}
.ph2 .h{{font-weight:900;font-size:100px;line-height:1.08;letter-spacing:.5px;color:#fff;margin:0;width:100%}}
.ph2 .h .l{{display:block;white-space:nowrap}} .ph2 .h .g{{color:#fff}}
.psub{{font-size:32px;font-weight:600;color:#cfd6e4;margin-top:16px;line-height:1.3}}
.dt{{position:absolute;left:40px;top:{H-62}px;background:#0115d6;color:#fff;font-style:italic;font-weight:800;font-size:27px;padding:6px 18px;letter-spacing:.5px}}
.bn{{position:absolute;right:34px;top:38px;width:310px;filter:drop-shadow(0 3px 14px rgba(0,0,0,.5))}}
.lg{{position:absolute;right:42px;top:44px;text-align:center;color:#111;background:#ffc93c;padding:8px 16px 6px;border-radius:6px;box-shadow:0 2px 14px rgba(0,0,0,.45)}}
.lg b{{display:block;font-size:40px;font-weight:900;line-height:1.05;letter-spacing:1px}} .lg i{{display:block;font-style:normal;font-size:19px;font-weight:700;letter-spacing:2px;border-top:2px solid #111;margin-top:4px;padding-top:3px}}
.pcred{{position:absolute;left:46px;right:46px;bottom:26px;text-align:center;font-size:20px;color:#8d96a8}}
.herowrap{{position:absolute;left:60px;right:60px;top:240px;height:560px;display:flex;align-items:center;justify-content:center}}
.hero{{max-width:100%;min-width:0;font-weight:900;font-size:300px;color:#fff;line-height:1;white-space:nowrap;text-shadow:0 6px 40px rgba(0,0,0,.45)}}
.mark{{font-weight:900;font-size:230px;line-height:.95;color:rgba(255,255,255,.14);text-align:center;letter-spacing:6px}}
</style></head><body data-top="0">
{pic}{glow}{fade}<div class="band"></div>
<img class="bn" src="{(BASE / "assets" / "breaking-news-badge.png").resolve().as_uri()}" alt="BREAKING NEWS">
<div class="dt">{esc(meta["date"])}</div>
<div class="ph2"><div class="h fit" data-min="50"{' style="font-size:88px"' if sub else ""}>{rich(head, True)}</div>{sub}</div>
<div class="pcred">{cred}</div>
{FIT_JS}</body></html>"""

def qsize(t):
    """Text-only quote card: the shorter the quote, the bigger the type, so the card fills the frame."""
    n = len(re.sub(r"\[\[|\]\]|\s", "", t))
    return 176 if n <= 12 else 150 if n <= 20 else 126 if n <= 32 else 108

def quote(s, i, n, meta):
    bg = '<div class="glow"></div><div class="lines"></div>'
    if s.get("photo"): bg = '<div class="glow"></div>' + photo_bg(s, 640, 200)
    kick = f'<div style="text-align:center"><div class="kick" style="border:none;padding:0;color:{GOLD}">{esc(s.get("kicker",""))}</div></div>' if s.get("kicker") else ""
    big = not s.get("photo")  # no photo band: a big quote mark + bigger type fill the frame
    if big and THEME == "brand": kick = '<div class="qm">“</div>' + kick
    hd = (f'<div class="h fit" data-min="54" style="font-size:{s.get("size", qsize(s["headline"]) if big else 86)}px;text-align:center">{rich(s["headline"], True)}</div>')
    div = '<div class="div"><i></i><b></b><i></i></div>'
    attr = f'<div class="attr" style="text-align:center;margin-top:0">{attr_html(s["attr"])}</div>' if s.get("attr") else ""
    body = "".join(f'<span class="l">{rich(b)}</span>' for b in s.get("body", []))
    body = f'<div class="b fit" data-min="28" style="text-align:center;margin-top:40px">{body}</div>' if body else ""
    top = 640 if s.get("photo") else 0
    inner = (f'<div style="position:absolute;left:84px;right:84px;top:{top}px;bottom:150px;display:flex;'
             f'flex-direction:column;justify-content:center">{kick}{hd}{div}{attr}{body}'
             + (f'<div class="tz fit" data-min="30" style="text-align:center"><span class="l">{rich(s["teaser"])}</span></div>' if s.get("teaser") else "")
             + '</div>')
    return frame(inner, i, n, meta, s, bg=bg)

def table(s, i, n, meta):
    rows = "".join(f'<div class="row"><div class="k">{esc(tidy(k))}</div><div class="v fit" data-min="26">{rich(v)}</div></div>'
                   for k, v in s["rows"])
    rows = f'<div style="margin-top:40px">{rows}<div class="rule"></div></div>'
    has = bool(s.get("photo"))
    bg = ('<div class="glow"></div>' + photo_bg(s, 760, 300)) if has else '<div class="glow"></div><div class="lines"></div>'
    inner = f'<div class="stack">{head_block(s, s.get("size", 80 if has else 96), rows)}</div>'
    return frame(inner, i, n, meta, s, top_limit=(430 if has else 0), bg=bg)

def versus(s, i, n, meta):
    (lt, li), (rt, ri) = s["cols"]
    col = lambda t, items, c: (f'<div class="col"><div class="t" style="color:{c}">{esc(t)}</div>'
                               + "".join(f'<div class="i fit" data-min="24">{rich(x)}</div>' for x in items) + "</div>")
    cols = f'<div class="cols">{col(lt, li, GOLD)}{col(rt, ri, "#a9a9a9")}</div>'
    has = bool(s.get("photo"))
    bg = ('<div class="glow"></div>' + photo_bg(s, 760, 300)) if has else '<div class="glow"></div><div class="lines"></div>'
    inner = f'<div class="stack">{head_block(s, s.get("size", 80 if has else 96), cols)}</div>'
    return frame(inner, i, n, meta, s, top_limit=(430 if has else 0), bg=bg)

def timeline(s, i, n, meta):
    s = dict(s, rows=s["events"])
    return table(s, i, n, meta)

def text(s, i, n, meta):
    return photo(dict(s, photo=None), i, n, meta)

T = {"poster": poster, "photo": photo, "quote": quote, "table": table, "versus": versus, "timeline": timeline, "text": text,
     "news": photo}  # "news" = v1 name

def chrome():
    for c in ("google-chrome", "chrome", "chromium", "chrome.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if shutil.which(c) or pathlib.Path(c).exists():
            return shutil.which(c) or c
    raise SystemExit("No Chrome/Edge found")

def render(post, out):
    out.mkdir(parents=True, exist_ok=True)
    n = len(post["slides"])
    for i, s in enumerate(post["slides"], 1):
        page = out / f"slide{i}.html"
        page.write_text(T[s.get("layout") or s.get("type", "photo")](s, i, n, post["meta"]), encoding="utf-8")
        png = out / f"slide{i}.png"
        subprocess.run([chrome(), "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                        "--allow-file-access-from-files", "--virtual-time-budget=3000",
                        f"--window-size={W},{H}", f"--screenshot={png.resolve()}", page.resolve().as_uri()],
                       check=True, capture_output=True, timeout=90)
        print("rendered", png)

if __name__ == "__main__":
    post = json.load(open(sys.argv[1], encoding="utf-8"))
    render(post, pathlib.Path(os.environ.get("OUT", BASE / "out")))
