#!/usr/bin/env python3
"""Render a news carousel (4:5, 1080x1350) from a slide-data dict.

Templates: cover, fact, sides, stat. The AI returns text only; this fills the
templates and Chrome renders each slide to PNG. Usage: python3 build.py [post.json]
"""
import json, subprocess, sys, html, pathlib, os, math

W, H = 1080, 1350
BASE = pathlib.Path(__file__).parent
OUT = pathlib.Path(os.environ.get("OUT", BASE / "out"))
OUT.mkdir(exist_ok=True)

CSS = """
*{box-sizing:border-box;margin:0;padding:0}
html,body{width:%dpx;height:%dpx;background:#0b1220;overflow:hidden}
body{font-family:'Noto Sans CJK SC','Noto Sans CJK JP','Microsoft YaHei','PingFang SC',sans-serif;color:#fff;position:relative}
.bg{position:absolute;inset:0;background:
  radial-gradient(900px 700px at 85%% 12%%,rgba(255,201,60,.10),transparent 60%%),
  radial-gradient(800px 800px at 0%% 100%%,rgba(70,110,255,.14),transparent 60%%),#0b1220}
.grid{position:absolute;inset:0;opacity:.07;background-image:
  linear-gradient(#fff 1px,transparent 1px),linear-gradient(90deg,#fff 1px,transparent 1px);
  background-size:54px 54px}
.top{z-index:9;position:absolute;left:80px;right:80px;top:72px;display:flex;justify-content:space-between;align-items:center}
.tag{background:#e5252a;color:#fff;font-weight:900;font-size:30px;padding:10px 22px;letter-spacing:1px}
.kick{text-shadow:0 2px 12px rgba(0,0,0,.8);font-size:30px;font-weight:500;color:#9aa6bd;letter-spacing:1px}
.pg{text-shadow:0 2px 8px #000,0 0 16px rgba(0,0,0,.9);font-size:30px;font-weight:700;color:#e6ebf5}
.src{position:absolute;left:80px;right:80px;bottom:84px;font-size:27px;color:#7d889e;font-weight:500}
.bar{position:absolute;left:0;bottom:0;height:10px;background:#ffc93c}
.bar0{position:absolute;left:0;right:0;bottom:0;height:10px;background:#1c2740}
.y{color:#ffc93c}
.note{color:#8b95a7;font-size:34px;font-weight:500}
.h{font-weight:900;line-height:1.28;letter-spacing:1px}
"""%(W,H)

def esc(s): return html.escape(s, quote=False)
def rich(s):
    """[[x]] -> yellow accent, \\n -> <br>"""
    s = esc(s).replace("\n", "<br>")
    return s.replace("[[", '<span class="y">').replace("]]", "</span>")

def frame(inner, i, n, src=None, top_left=None, top_right=None):
    tl = top_left or f'<div class="pg">{i}/{n}</div>'
    tr = top_right or ""
    source = f'<div class="src">{esc(src)}</div>' if src else ""
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>{CSS}</style></head>
<body><div class="bg"></div><div class="grid"></div>
<div class="top">{tl}{tr}</div>
{inner}{source}
<div class="bar0"></div><div class="bar" style="width:{int(W*i/n)}px"></div></body></html>"""

def cover(s, i, n, meta):
    inner = f"""<div style="position:absolute;left:80px;right:80px;top:480px">
<div class="h" style="font-size:112px;line-height:1.25">{rich(s['headline'])}</div></div>
<svg style="position:absolute;right:70px;top:150px;opacity:.22" width="230" height="230" viewBox="0 0 100 100" fill="none" stroke="#ffc93c" stroke-width="2.5">
<rect x="26" y="26" width="48" height="48" rx="4"/><rect x="38" y="38" width="24" height="24"/>
<path d="M36 26V10M50 26V10M64 26V10M36 90V74M50 90V74M64 90V74M26 36H10M26 50H10M26 64H10M90 36H74M90 50H74M90 64H74"/></svg>"""
    return frame(inner, i, n,
                 top_left=f'<div class="tag">{esc(meta["date"])}</div>',
                 top_right=f'<div class="kick">{esc(meta["kicker"])}</div>')

def fact(s, i, n, meta):
    note = f'<div class="note" style="margin-top:34px">{esc(s["note"])}</div>' if s.get("note") else ""
    sub = f'<div style="font-size:48px;font-weight:500;line-height:1.5;margin-top:44px;color:#e6ebf5">{rich(s["sub"])}</div>' if s.get("sub") else ""
    if s.get("big"):
        head = (f'<div style="display:flex;align-items:baseline;gap:28px">'
                f'<div class="y h" style="font-size:380px;line-height:1">{esc(s["big"])}</div>'
                f'<div class="h" style="font-size:96px">{rich(s["headline"])}</div></div>')
    else:
        head = f'<div class="h" style="font-size:96px">{rich(s["headline"])}</div>'
    inner = f"""<div style="position:absolute;left:80px;right:80px;top:300px">{head}{sub}{note}</div>"""
    return frame(inner, i, n, src=s.get("source"))

def sides(s, i, n, meta):
    rows = ""
    for name, verdict in s["rows"]:
        rows += f"""<div style="display:flex;align-items:center;gap:34px;border-top:2px solid #26324d;padding:44px 0">
<div class="y h" style="font-size:78px;width:250px">{esc(name)}</div>
<div class="h" style="font-size:64px;line-height:1.3">{esc(verdict)}</div></div>"""
    inner = f"""<div style="position:absolute;left:80px;right:80px;top:290px">
<div class="h" style="font-size:96px;margin-bottom:64px">{rich(s['headline'])}</div>{rows}</div>"""
    return frame(inner, i, n, src=s.get("source"))

def stat(s, i, n, meta):
    inner = f"""<div style="position:absolute;left:80px;right:80px;top:290px">
<div class="h" style="font-size:84px">{rich(s["headline"])}</div>
<div style="margin-top:80px;border-left:10px solid #ffc93c;padding:10px 0 10px 40px">
<div class="y h" style="font-size:210px;line-height:1">{esc(s['stat'])}</div>
<div style="font-size:48px;font-weight:500;line-height:1.5;margin-top:18px;color:#e6ebf5">{rich(s['stat_label'])}</div></div></div>"""
    return frame(inner, i, n, src=s.get("source"))

def art_svg(a):
    """Generated artwork for the upper half (stands in for a photo). 920x470 canvas."""
    k = a["kind"]; Y = "#ffc93c"; B = "#59a8ff"; W = "#dfe6f5"; o = []
    if k == "chip":
        for y in (150, 190, 235, 280, 320):
            o.append(f'<path d="M40 {y}H350M570 {y}H880" stroke="{B}" stroke-opacity=".45" stroke-width="3" fill="none"/>')
            o.append(f'<circle cx="40" cy="{y}" r="8" fill="{B}" fill-opacity=".7"/><circle cx="880" cy="{y}" r="8" fill="{B}" fill-opacity=".7"/>')
        o.append(f'<rect x="350" y="125" width="220" height="220" rx="18" fill="rgba(255,201,60,.07)" stroke="{Y}" stroke-width="6"/>')
        o.append(f'<rect x="405" y="180" width="110" height="110" rx="8" fill="none" stroke="{Y}" stroke-width="4"/>')
        o.append(f'<text x="460" y="258" text-anchor="middle" font-size="58" font-weight="900" fill="{Y}">AI</text>')
    elif k == "rack":
        for r in range(3):
            x = 70 + r * 290
            o.append(f'<rect x="{x}" y="30" width="240" height="410" rx="10" fill="rgba(255,255,255,.04)" stroke="{W}" stroke-opacity=".5" stroke-width="3"/>')
            for i in range(8):
                y = 48 + i * 46
                o.append(f'<rect x="{x+16}" y="{y}" width="208" height="34" rx="5" fill="rgba(255,255,255,.07)"/>')
                c = Y if (i + r) % 3 == 0 else (B if (i + r) % 3 == 1 else W)
                o.append(f'<circle cx="{x+36}" cy="{y+17}" r="6" fill="{c}"/><rect x="{x+60}" y="{y+13}" width="{90+((i*37+r*53)%70)}" height="8" rx="4" fill="{c}" fill-opacity=".35"/>')
    elif k == "cloud":
        o.append(f'<g transform="translate(316 64) scale(12)"><path d="M19.35 10.04A7.49 7.49 0 0 0 12 4C9.11 4 6.6 5.64 5.35 8.04A5.994 5.994 0 0 0 0 14c0 3.31 2.69 6 6 6h13c2.76 0 5-2.24 5-5 0-2.64-2.05-4.78-4.65-4.96z" fill="rgba(255,201,60,.09)" stroke="{Y}" stroke-width=".42"/></g>')
        for (x, y) in ((70, 120), (110, 300), (150, 410), (850, 120), (810, 300), (770, 410)):
            tx = 330 if x < 460 else 590
            o.append(f'<path d="M{x} {y}L{tx} 250" stroke="{B}" stroke-opacity=".4" stroke-width="3"/><circle cx="{x}" cy="{y}" r="13" fill="{B}"/>')
    elif k == "shield":
        o.append(f'<g transform="translate(256 24) scale(17)"><path d="M12 1L3 5v6c0 5.55 3.84 10.74 9 12 5.16-1.26 9-6.45 9-12V5l-9-4z" fill="rgba(255,201,60,.08)" stroke="{Y}" stroke-width=".35"/></g>')
        o.append(f'<text x="460" y="290" text-anchor="middle" font-size="170" font-weight="900" fill="{Y}">!</text>')
    elif k == "donut":
        v = a["value"]; circ = 2 * math.pi * 150
        o.append(f'<circle cx="460" cy="225" r="150" fill="none" stroke="#26324d" stroke-width="50"/>')
        o.append(f'<circle cx="460" cy="225" r="150" fill="none" stroke="{Y}" stroke-width="50" stroke-dasharray="{circ*v/100:.1f} {circ:.1f}" transform="rotate(-90 460 225)"/>')
        o.append(f'<text x="460" y="262" text-anchor="middle" font-size="92" font-weight="900" fill="#fff">{v}%</text>')
        if a.get("label"): o.append(f'<text x="460" y="440" text-anchor="middle" font-size="36" font-weight="500" fill="{W}">{esc(a["label"])}</text>')
    elif k == "ladder":
        y = lambda v: 440 - (v - 65) / 50 * 410
        lo, hi = a["band"]
        o.append(f'<rect x="40" y="{y(hi):.0f}" width="840" height="{y(lo)-y(hi):.0f}" fill="{B}" fill-opacity=".22"/>')
        o.append(f'<text x="52" y="{y(lo)-12:.0f}" font-size="32" fill="{B}" font-weight="700">range {lo}–{hi}</text>')
        for name, val, col in a["lines"]:
            txt = f"{val:.2f}" if val != int(val) else str(int(val))
            o.append(f'<path d="M40 {y(val):.0f}H880" stroke="{col}" stroke-width="5"/><circle cx="880" cy="{y(val):.0f}" r="11" fill="{col}"/>')
            o.append(f'<text x="860" y="{y(val)-16:.0f}" text-anchor="end" font-size="36" font-weight="900" fill="{col}">{esc(name)} US${txt}</text>')
    elif k == "bars":
        o.append(f'<text x="40" y="110" font-size="38" fill="{W}" font-weight="500">年收入</text><rect x="40" y="130" width="21" height="70" fill="{B}"/><text x="82" y="184" font-size="44" font-weight="900" fill="{B}">1</text>')
        o.append(f'<text x="40" y="285" font-size="38" fill="{W}" font-weight="500">估值</text><rect x="40" y="305" width="840" height="70" fill="{Y}"/><text x="860" y="355" text-anchor="end" font-size="48" font-weight="900" fill="#0b1220">40</text>')
    elif k == "network":
        pts = [(460 + math.cos(math.radians(60 * i - 90)) * 300, 235 + math.sin(math.radians(60 * i - 90)) * 170) for i in range(6)]
        for i, (x, yy) in enumerate(pts):
            o.append(f'<path d="M460 235L{x:.0f} {yy:.0f}" stroke="{B}" stroke-opacity=".45" stroke-width="3"/>')
            nx, ny = pts[(i + 1) % 6]; o.append(f'<path d="M{x:.0f} {yy:.0f}L{nx:.0f} {ny:.0f}" stroke="{B}" stroke-opacity=".2" stroke-width="2"/>')
            o.append(f'<circle cx="{x:.0f}" cy="{yy:.0f}" r="15" fill="{B}"/>')
        o.append(f'<circle cx="460" cy="235" r="38" fill="rgba(255,201,60,.12)" stroke="{Y}" stroke-width="6"/>')
    elif k == "glyph":
        lines = a["lines"]; size = a.get("size", 190); y0 = 235 - (len(lines) - 1) * size * 0.5 + size * 0.34
        for i, t in enumerate(lines):
            o.append(f'<text x="460" y="{y0 + i*size*1.05:.0f}" text-anchor="middle" font-size="{size}" font-weight="900" fill="{Y if i == 0 else "#fff"}">{esc(t)}</text>')
    return ('<svg style="position:absolute;left:80px;top:170px" width="920" height="470" viewBox="0 0 920 470" '
            'font-family="Noto Sans CJK SC, Microsoft YaHei, sans-serif">' + "".join(o) + "</svg>")

def news(s, i, n, meta):
    """Photo-led slide, modelled on the reference accounts: full-bleed photo,
    dark gradient, bottom-left stack = headline / attribution / body / blue teaser."""
    photo = s.get("photo")
    if photo and (BASE / photo).exists():
        bg = f'<div style="position:absolute;inset:0;background:url(\'{(BASE / photo).resolve().as_uri()}\') center/cover no-repeat"></div>'
    else:  # stand-in until a licensed photo is supplied
        bg = ('<div style="position:absolute;inset:0;background:'
              'linear-gradient(135deg,#1b2b4a 0%,#0e1830 45%,#2a2140 100%)"></div>'
              '<div style="position:absolute;inset:0;opacity:.18;background:repeating-linear-gradient(115deg,'
              'transparent 0 90px,rgba(255,255,255,.5) 90px 92px)"></div>')
    shade = ('<div style="position:absolute;inset:0;background:linear-gradient(to bottom,'
             'rgba(5,8,16,.62) 0%,rgba(5,8,16,.40) 22%,rgba(5,8,16,.45) 38%,rgba(5,8,16,.88) 66%,rgba(5,8,16,.96) 100%)"></div>')
    attr = f'<div style="font-size:32px;font-weight:700;color:#ffc93c;margin-top:26px">{esc(s["attr"])}</div>' if s.get("attr") else ""
    body = "".join(f'<div style="font-size:46px;font-weight:500;line-height:1.5;color:#f1f4fa">{rich(l)}</div>' for l in s.get("body", []))
    body = f'<div style="margin-top:26px">{body}</div>' if body else ""
    tease = f'<div style="font-size:46px;font-weight:700;line-height:1.5;color:#59a8ff;margin-top:14px">{esc(s["teaser"])}</div>' if s.get("teaser") else ""
    credit = f'<div style="position:absolute;right:80px;bottom:30px;font-size:20px;color:#9aa6bd;text-shadow:0 1px 6px #000">{esc(s["credit"])}</div>' if s.get("credit") else ""
    srcdiv = f'<div style="position:absolute;left:80px;bottom:30px;font-size:20px;color:#9aa6bd;text-shadow:0 1px 6px #000">来源：{esc(s["source"])}</div>' if s.get("source") else ""
    hsize = s.get("size", 100)
    has_photo = bool(photo and (BASE / photo).exists())
    art = art_svg(s["art"]) if (s.get("art") and not has_photo) else ""
    inner = f"""{bg}{shade}{art}
<div style="position:absolute;left:80px;right:80px;bottom:120px">
<div class="h" style="font-size:{hsize}px">{rich(s['headline'])}</div>{attr}{body}{tease}</div>{credit}{srcdiv}"""
    if i == 1:
        return frame(inner, i, n, top_left=f'<div class="tag">{esc(meta["date"])}</div>',
                     top_right=f'<div class="kick">{esc(meta["kicker"])}</div>')
    return frame(inner, i, n, src=None)

T = {"cover": cover, "fact": fact, "sides": sides, "stat": stat, "news": news}

import shutil
def chrome():
    for c in ("google-chrome","chrome","chromium","chrome.exe",
              r"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
              r"C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
              r"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
              r"C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe"):
        if shutil.which(c) or pathlib.Path(c).exists():
            return shutil.which(c) or c
    raise SystemExit("No Chrome/Edge found")

def render(post):
    OUT.mkdir(parents=True, exist_ok=True)
    n = len(post["slides"])
    for i, s in enumerate(post["slides"], 1):
        page = OUT / f"slide{i}.html"
        page.write_text(T[s["type"]](s, i, n, post["meta"]), encoding="utf-8")
        png = OUT / f"slide{i}.png"
        subprocess.run([chrome(), "--headless=new", "--no-sandbox", "--disable-gpu",
                        "--hide-scrollbars", f"--window-size={W},{H}",
                        f"--screenshot={png.resolve()}", page.resolve().as_uri()],
                       check=True, capture_output=True, timeout=90)
        print("rendered", png)

if __name__ == "__main__":
    post = json.load(open(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).with_name("post1.json"), encoding="utf-8"))
    render(post)
