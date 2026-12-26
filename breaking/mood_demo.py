"""Preview only: same person, different moods -> docs/previews/<name>/<person>-<mood>.jpg + sheet.jpg. Usage: mood_demo.py <request.json> <outdir>
Request: {"people": ["Donald_Trump", ...], "moods": ["angry", "happy", ...]}"""
import sys, json, pathlib, os
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import assemble as a, cutout
from PIL import Image
req = json.load(open(sys.argv[1])); out = pathlib.Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
WORD = {"happy": "smiling", "angry": "angry", "shocked": "shocked surprised", "worried": "worried concerned", "serious": "serious stern"}
tiles, log = [], []
for person in req["people"]:
    name = person.replace("_", " ")
    base = a.face_photo(person, out, name)
    if base: tiles.append((f"{name} / Wikipedia (current)", Image.open(base["path"])))
    for m in req["moods"]:
        r = a.web_photo(f"{name} {WORD[m]}", out, who_ok=True, reject=lambda im: a.n_faces(im) != 1 or a.recently_used(im) or not cutout.usable(im))
        log.append({"person": name, "mood": m, "found": bool(r), "src": r and r.get("_src"), "credit": r and r.get("credit")})
        if r: tiles.append((f"{name} / {m}", Image.open(r["path"])))
from PIL import ImageDraw
W = 360; H = 450; cols = 4; rows = (len(tiles) + cols - 1) // cols
sheet = Image.new("RGB", (W * cols, (H + 24) * rows), "white"); d = ImageDraw.Draw(sheet)
for i, (t, im) in enumerate(tiles):
    im = im.convert("RGB"); im.thumbnail((W, H)); x, y = (i % cols) * W, (i // cols) * (H + 24)
    sheet.paste(im, (x, y + 24)); d.text((x + 4, y + 6), t, fill="black")
sheet.save(out / "sheet.jpg", quality=85)
(out / "log.json").write_text(json.dumps(log, indent=1, ensure_ascii=False))
print(json.dumps(log, ensure_ascii=False))
