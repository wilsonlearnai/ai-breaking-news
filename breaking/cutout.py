"""Cut the main subject (person, plane, passport, building...) out of its photo for the overlay poster.
ISNet general-use (ONNX, via onnxruntime) - the same model rembg uses, run directly so the runner only installs onnxruntime.
cut(im, dest) -> dest (RGBA PNG cropped to the subject) or None when the model is missing or the mask looks wrong. Never raises."""
import os, sys, pathlib, urllib.request
import numpy as np
from PIL import Image, ImageFilter

URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx"
MODEL = pathlib.Path(os.environ.get("CUTOUT_MODEL", pathlib.Path.home() / ".cache" / "isnet-general-use.onnx"))
_sess = None

def session():
    global _sess
    if _sess is None:
        import onnxruntime as ort
        if not MODEL.exists():
            MODEL.parent.mkdir(parents=True, exist_ok=True)
            urllib.request.urlretrieve(URL, MODEL)
        _sess = ort.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])
    return _sess

import threading
_LOCK = threading.Lock()

def mask_of(im):
    if os.environ.get("NO_CUTOUT"): raise RuntimeError("cut-out disabled after a crash")
    with _LOCK: return _mask_of(im)

def _mask_of(im):
    s = session()
    x = np.asarray(im.convert("RGB").resize((1024, 1024), Image.LANCZOS), dtype=np.float32)
    x = x / max(float(x.max()), 1e-6)
    x = (x - np.array([0.485, 0.456, 0.406], dtype=np.float32)) / np.array([1.0, 1.0, 1.0], dtype=np.float32)
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    y = s.run(None, {s.get_inputs()[0].name: x})[0][0, 0]
    y = (y - y.min()) / max(float(y.max() - y.min()), 1e-6)
    return Image.fromarray((y * 255).astype(np.uint8)).resize(im.size, Image.LANCZOS)

def _touch(a):
    """Which photo borders the subject runs into (alpha>128 over a real stretch of that border)."""
    h, w = a.shape; t = max(2, int(0.015 * min(h, w)))
    return {"top": float((a[:t] > 128).any(axis=0).mean()) > 0.04, "left": float((a[:, :t] > 128).any(axis=1).mean()) > 0.04,
            "right": float((a[:, -t:] > 128).any(axis=1).mean()) > 0.04,
            "bottom": float((a[-t:] > 128).any(axis=0).mean()) > 0.04}

def _single_big(a, big):
    """One dominant, centred subject: the largest blob holds >=85% of the mask (no scattered clip-art); for objects it must also be large."""
    if big is None: return True  # places: a complex of parts is fine
    import cv2
    b = (a > 128).astype(np.uint8)
    n, lab, st, cen = cv2.connectedComponentsWithStats(b, connectivity=8)
    if n < 2: return False
    areas = st[1:, cv2.CC_STAT_AREA]; i = int(areas.argmax())
    if areas[i] / max(int(areas.sum()), 1) < 0.85: return False
    if big:
        h, w = a.shape; cx = cen[i + 1][0] / w
        if areas[i] / (h * w) < 0.28 or not 0.3 <= cx <= 0.7: return False
    return True

def usable(im, big=False):
    """A photo can be cut out cleanly only if the subject is whole at the top and both sides (the bottom may run off: it fades into the headline band).
    Wilson, 12 Dec: never fade or clip the subject; pick another photo instead."""
    try:
        im = im.convert("RGB"); im.thumbnail((900, 900))
        a = np.asarray(mask_of(im)); cover = float((a > 128).mean())
        return 0.12 <= cover <= 0.92 and not any(v for k, v in _touch(a).items() if big is not False or k != "bottom") and _single_big(a, big)
    except Exception:
        return False

top_clipped = lambda im: not usable(im)  # kept for older callers

def cut(im, dest, big=False):
    """RGBA cut-out of the main subject, or None when the subject is not whole in the photo (top/side clipped) or the mask is unusable.
    Edges: firm alpha, 1px erode (kills the light halo), soft 2px feather. No fading of the subject anywhere."""
    try:
        im = im.convert("RGB"); im.thumbnail((1600, 1600))
        m = mask_of(im)
        a = np.asarray(m)
        cover = float((a > 128).mean())
        if not 0.12 <= cover <= 0.92:
            print(f"cutout skipped (subject covers {cover:.0%})", file=sys.stderr); return None
        t = {k: v for k, v in _touch(a).items() if big is not False or k != "bottom"}  # objects/places must be whole at the bottom too
        if any(t.values()):
            print("cutout skipped (subject runs into the photo border:", [k for k, v in t.items() if v], ")", file=sys.stderr); return None
        if not _single_big(a, big):
            print('cutout skipped (not one big clear subject)', file=sys.stderr); return None
        m = m.point(lambda v: 0 if v < 70 else 255 if v > 140 else int((v - 70) / 70 * 255))
        m = m.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(2.0))
        rgba = im.copy(); rgba.putalpha(m)
        box = m.point(lambda v: 255 if v > 40 else 0).getbbox()
        if box: rgba = rgba.crop(box)
        rgba.save(dest)
        return str(dest)
    except Exception as e:
        print("cutout failed:", str(e)[:150], file=sys.stderr); return None


# poster geometry shared with build.py (H=930; objects/places end CUT_BOTTOM above the band, start >= CUT_TOP from the top)
H, CUT_BOTTOM, CUT_TOP, MAXW = 930, 120, 130, 960

def placed_box(path):
    """(left, top, right, bottom) in poster px of an object/place cut-out as build.py lays it out (object-fit contain inside the safe zone)."""
    w, h = Image.open(path).size
    sc = min(MAXW / w, (H - CUT_BOTTOM - CUT_TOP) / h, 1e9)
    sc = min(sc, (H - CUT_BOTTOM - CUT_TOP) / h)
    pw, ph = w * sc, h * sc
    bottom = H - CUT_BOTTOM
    return ((1080 - pw) / 2, bottom - ph, (1080 + pw) / 2, bottom)

def overlaps_band(path, kind):
    """True when the subject would run into the black headline band. A person's lower body may fade into it; objects/places never."""
    if kind == "person": return False
    return placed_box(path)[3] > H - CUT_BOTTOM + 1 or placed_box(path)[1] < CUT_TOP - 1
