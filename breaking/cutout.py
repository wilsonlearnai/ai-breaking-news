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

def mask_of(im):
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
    return {"top": float((a[:t] > 128).any(axis=0).mean()) > 0.05, "left": float((a[:, :t] > 128).any(axis=1).mean()) > 0.05,
            "right": float((a[:, -t:] > 128).any(axis=1).mean()) > 0.05}

def top_clipped(im):
    """True when the subject's head/top is cut off by the photo's top edge (hair sliced flat): such a photo must not be cut out."""
    try:
        im = im.convert("RGB"); im.thumbnail((900, 900))
        return _touch(np.asarray(mask_of(im)))["top"]
    except Exception:
        return False

def cut(im, dest):
    """RGBA cut-out of the main subject, or None. Edges: firm alpha, 1px erode (kills the light halo), soft 2px feather;
    sides where the subject runs into the photo border fade out over ~12% of the width so no hard vertical chop shows."""
    try:
        im = im.convert("RGB"); im.thumbnail((1600, 1600))
        m = mask_of(im)
        a = np.asarray(m)
        cover = float((a > 128).mean())
        if not 0.12 <= cover <= 0.92:  # nothing found, or the whole frame: not a usable cut-out
            print(f"cutout skipped (subject covers {cover:.0%})", file=sys.stderr); return None
        t = _touch(a)
        if t["top"]:
            print("cutout skipped (subject touches the top edge: head clipped)", file=sys.stderr); return None
        m = m.point(lambda v: 0 if v < 70 else 255 if v > 140 else int((v - 70) / 70 * 255))  # firm alpha
        m = m.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(2.0))  # erode the halo, then feather
        arr = np.asarray(m, dtype=np.float32)
        h, w = arr.shape; ramp = max(8, int(0.12 * w))
        r = np.linspace(0.0, 1.0, ramp, dtype=np.float32)
        if t["left"]: arr[:, :ramp] *= r[None, :]
        if t["right"]: arr[:, -ramp:] *= r[::-1][None, :]
        m = Image.fromarray(arr.clip(0, 255).astype(np.uint8))
        rgba = im.copy(); rgba.putalpha(m)
        box = m.point(lambda v: 255 if v > 40 else 0).getbbox()
        if box: rgba = rgba.crop(box)
        rgba.save(dest)
        return str(dest)
    except Exception as e:
        print("cutout failed:", str(e)[:150], file=sys.stderr); return None
